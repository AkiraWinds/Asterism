"""Repo rules a machine can check, so no instruction file has to state them.
Each rule walks the syntax tree of one module and returns the offending line
numbers. Every rule is run against the real code (must be clean) and against a
planted violation (must be caught), so a rule can't silently stop working."""

import ast
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
MODULES = {
    path.relative_to(BACKEND).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
    for folder in ("app", "scripts")
    for path in (BACKEND / folder).rglob("*.py")
}

ORIGINAL_FILE = re.compile(r"meta\.json|original\.|original_file")
PROVIDER_NAMES = {"claude", "codex", "anthropic", "openai", "cli", "api-key"}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def scopes(tree):
    """Yield (name, nodes) for the module level and for each function."""
    def outside_functions(node):
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, FUNCTIONS):
                yield child
                yield from outside_functions(child)

    yield "", list(outside_functions(tree))
    for node in ast.walk(tree):
        if isinstance(node, FUNCTIONS):
            yield node.name, list(ast.walk(node))


def assignments(nodes):
    """Yield (variable name, value) for `x = v`, `x: T = v` and `x := v`."""
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    yield target.id, node.value


def called_name(call):
    return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")


def builds_a_path(value):
    return isinstance(value, ast.BinOp) or (
        isinstance(value, ast.Call) and called_name(value) in ("joinpath", "with_name", "Path")
    )


def paths_written(call):
    """The expressions whose file this call writes, moves or deletes."""
    name, args = called_name(call), call.args
    keywords = {k.arg: k.value for k in call.keywords}
    everything = [*args, *keywords.values()]
    receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
    is_method = receiver is not None and not (isinstance(receiver, ast.Name) and receiver.id in ("os", "shutil"))

    if name == "open":
        path, rest = (receiver, args) if is_method else (args[0] if args else keywords.get("file"), args[1:])
        mode = rest[0] if rest else keywords.get("mode")
        return [path] if path and mode and re.search("[wax+]", ast.unparse(mode)) else []
    if is_method:
        if name in ("write_text", "write_bytes", "unlink", "touch"):
            return [receiver]
        # One argument: Path.replace(target). str.replace takes two.
        if name in ("replace", "rename", "move") and len(everything) == 1:
            return [receiver, *everything]
        return everything if name == "copy" else []
    if name in ("replace", "rename", "move", "remove", "unlink"):
        return everything
    if name in ("copy", "copy2", "copyfile"):  # copying *from* an original only reads it
        return [*args[1:], *(v for k, v in keywords.items() if k == "dst")]
    return []


def originals_rewritten(name, tree):
    """Only _write_source, which creates a source, may write its originals."""
    lines, module_aliases = set(), set()
    for scope, nodes in scopes(tree):
        aliases = module_aliases | {
            variable for variable, value in assignments(nodes)
            if builds_a_path(value) and ORIGINAL_FILE.search(ast.unparse(value))
        }
        if not scope:
            module_aliases = aliases
        if scope == "_write_source":
            continue
        for call in nodes:
            if isinstance(call, ast.Call) and any(
                path.id in aliases if isinstance(path, ast.Name) else ORIGINAL_FILE.search(ast.unparse(path))
                for path in paths_written(call)
            ):
                lines.add(call.lineno)
    return sorted(lines)


def data_root_read_directly(name, tree):
    if name == "app/core/config.py":
        return []
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == "ASTERISM_DATA_ROOT"]


def redirects_followed_blindly(name, tree):
    return [
        n.value.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.keyword) and n.arg == "follow_redirects"
        and not (isinstance(n.value, ast.Constant) and n.value.value is False)
    ]


def provider_compared_by_name(name, tree):
    if name in ("app/repositories/config_repository.py", "app/providers/factory.py"):
        return []
    return [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Compare)
        and any(isinstance(c, ast.Constant) and c.value in PROVIDER_NAMES for c in ast.walk(n))
    ]


def is_inline_text(value, inline_names):
    if isinstance(value, ast.Name):
        return value.id in inline_names
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "format":
        return is_inline_text(value.func.value, inline_names)
    return isinstance(value, (ast.Constant, ast.JoinedStr, ast.BinOp))


def prompt_outside_prompts_module(name, tree):
    if name.endswith("/prompts.py"):
        return []
    lines, module_names = set(), set()
    for scope, nodes in scopes(tree):
        inline_names = set(module_names)
        for variable, value in assignments(nodes):
            if "PROMPT" in variable:
                lines.add(value.lineno)
            if is_inline_text(value, inline_names):
                inline_names.add(variable)
        if not scope:
            module_names = inline_names
        for node in nodes:
            if isinstance(node, FUNCTIONS) and re.fullmatch(r"_?build_\w*prompt", node.name):
                lines.add(node.lineno)
            elif isinstance(node, ast.Call) and called_name(node) in ("complete", "stream_complete"):
                prompts = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "prompt")]
                if any(is_inline_text(prompt, inline_names) for prompt in prompts):
                    lines.add(node.lineno)
    return sorted(lines)


RULES = [
    (
        originals_rewritten,
        "meta.json and original.* are written once, at capture, and may hold a page no refetch can "
        "reproduce. Write derived files (content.md, analysis.json) instead.",
        "def f(d):\n    p = d / 'meta.json'\n    p.write_text('{}')",
    ),
    (data_root_read_directly, "Call get_data_root() from app.core.config.", "os.environ['ASTERISM_DATA_ROOT']"),
    (
        redirects_followed_blindly,
        "Host checks (SSRF, login walls, cookies) must run again on every hop. Use "
        "app.ingestion.fetcher.fetch_page, or follow redirects by hand as it does.",
        "httpx.get(url, follow_redirects=True)",
    ),
    (
        provider_compared_by_name,
        "Provider differences live behind the Provider interface in app/providers; only "
        "config_repository.py and factory.py may look at the name.",
        "if config.provider == 'claude': pass",
    ),
    (prompt_outside_prompts_module, "Move the prompt text to this package's prompts.py.", "p.complete(f'Define {x}')"),
]
RULE_IDS = [rule.__name__ for rule, _, _ in RULES]


@pytest.mark.parametrize("rule, fix, planted", RULES, ids=RULE_IDS)
def test_code_follows_rule(rule, fix, planted):
    found = [f"backend/{name}:{line}" for name, tree in MODULES.items() for line in rule(name, tree)]
    assert not found, f"{fix}\n" + "\n".join(found)


@pytest.mark.parametrize("rule, fix, planted", RULES, ids=RULE_IDS)
def test_rule_catches_a_planted_violation(rule, fix, planted):
    assert rule("app/planted.py", ast.parse(planted))


@pytest.mark.parametrize(
    "planted",
    [
        "def f(d):\n    (d / 'original.html').write_bytes(b'')",
        "def f(d):\n    open(d / 'meta.json', 'w')",
        "def f(d, meta):\n    (d / meta['original_file']).open('w')",
        "def f(d):\n    (d / 'meta.json').unlink()",
        "def f(d, tmp):\n    tmp.replace(d / 'meta.json')",
        "def f(d, tmp):\n    os.replace(tmp, d / 'meta.json')",
        "def f(d, x):\n    shutil.copy(x, d / 'original.html')",
        "def f(d, x):\n    shutil.move(x, dst=d / 'original.html')",
        "def f(d):\n    open(d / 'meta.json', mode='w')",
        "def f(d):\n    (d / 'meta.json').open(mode='w')",
        "def f(d):\n    p = d.joinpath('meta.json')\n    p.write_text('')",
        "def f(d):\n    p: Path = d / 'meta.json'\n    p.write_text('')",
        "async def f(d):\n    (d / 'meta.json').write_text('')",
        "(D / 'meta.json').write_text('')",
        "P = D / 'meta.json'\ndef f():\n    P.write_text('')",
    ],
)
def test_originals_rule_catches_other_ways_to_write(planted):
    assert originals_rewritten("app/planted.py", ast.parse(planted))


@pytest.mark.parametrize(
    "allowed",
    [
        "def f(d):\n    p = d / 'meta.json'\n    open(p)\n    p.open()\n    return p.read_text(errors='replace')",
        "def f(meta):\n    return meta['original_file'].replace('a', 'b')",
        "def f(d, backup):\n    shutil.copy(d / 'original.html', backup)",
        "def f(d, tmp):\n    tmp.replace(d / 'content.md')",
        "def _write_source(d):\n    (d / 'meta.json').write_text('')",
    ],
)
def test_originals_rule_allows_reading_and_derived_files(allowed):
    assert not originals_rewritten("app/planted.py", ast.parse(allowed))


@pytest.mark.parametrize(
    "planted",
    [
        "def f(p, x):\n    prompt = f'Define {x}'\n    p.complete(prompt)",
        "def f(p, x):\n    prompt: str = 'Define ' + x\n    p.stream_complete(prompt)",
        "def f(p, x):\n    template = 'Define {}'\n    prompt = template.format(x)\n    p.complete(prompt)",
        "p.complete(prompt=f'Define {x}')",
        "p.complete('Define {}'.format(x))",
        "TEXT = 'Define {}'\ndef f(p, x):\n    p.complete(TEXT.format(x))",
        "X_PROMPT: str = 'Define'",
        "async def build_x_prompt(): ...",
    ],
)
def test_prompt_rule_catches_other_ways_to_inline(planted):
    assert prompt_outside_prompts_module("app/planted.py", ast.parse(planted))


def test_prompt_rule_allows_imported_prompts():
    source = "def f(p, x):\n    prompt = build_x_prompt(x)\n    p.complete(prompt)\n    p.complete(X_PROMPT.format(x=x))"
    assert not prompt_outside_prompts_module("app/planted.py", ast.parse(source))


def test_core_shapes_stay_small():
    """Growing one of these is a design decision: raise the number in the same
    PR and say why there."""
    from app.analysis.state import AnalysisState
    from app.providers.base import Provider
    from app.schemas.analysis import AnalysisResult
    from app.state import SystemState

    assert len(AnalysisState.__annotations__ | SystemState.__annotations__) <= 15
    assert len(AnalysisResult.model_fields) <= 12
    assert {name for name in vars(Provider) if not name.startswith("_")} == {"complete", "stream_complete"}
