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

WRITES = {"write_text", "write_bytes", "unlink", "rename", "replace", "touch", "open"}
ORIGINAL_FILE = re.compile(r"meta\.json|original\.|original_file")
PROVIDER_NAMES = {"claude", "codex", "anthropic", "openai", "cli", "api-key"}


def originals_rewritten(name, tree):
    """Only _write_source, which creates a source, may write its originals."""
    lines = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == "_write_source":
            continue
        aliases = {
            target.id
            for node in ast.walk(fn)
            if isinstance(node, ast.Assign) and ORIGINAL_FILE.search(ast.unparse(node.value))
            and isinstance(node.value, ast.BinOp)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute) and node.func.attr in WRITES:
                path = node.func.value
                mode = node.args[0] if node.func.attr == "open" and node.args else None
            elif isinstance(node.func, ast.Name) and node.func.id == "open" and node.args:
                path = node.args[0]
                mode = node.args[1] if len(node.args) > 1 else None
            else:
                continue
            if ast.unparse(node.func).endswith("open") and not re.search("[wax+]", ast.unparse(mode) if mode else ""):
                continue
            if (isinstance(path, ast.Name) and path.id in aliases) or ORIGINAL_FILE.search(ast.unparse(path)):
                lines.append(node.lineno)
    return lines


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


def prompt_outside_prompts_module(name, tree):
    if name.endswith("/prompts.py"):
        return []
    lines = []
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and re.fullmatch(r"_?build_\w*prompt", n.name):
            lines.append(n.lineno)
        elif isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and re.search("PROMPT", t.id) for t in n.targets
        ):
            lines.append(n.lineno)
        elif (
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("complete", "stream_complete") and n.args
            and isinstance(n.args[0], (ast.Constant, ast.JoinedStr, ast.BinOp))
        ):
            lines.append(n.lineno)
    return lines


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
    ],
)
def test_originals_rule_catches_other_ways_to_write(planted):
    assert originals_rewritten("app/planted.py", ast.parse(planted))


def test_originals_rule_allows_reading():
    source = "def f(d):\n    p = d / 'meta.json'\n    open(p)\n    p.open()\n    return p.read_text(errors='replace')"
    assert not originals_rewritten("app/planted.py", ast.parse(source))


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
