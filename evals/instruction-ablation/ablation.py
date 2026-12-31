"""Blinded ablation of this repo's instruction files. See README.md. Standard library only."""
import json, os, random, re, shutil, statistics, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KIT = Path(__file__).resolve().parent
REPO = KIT.parents[1]
BASE, FULL = "c944267", "1106ac0"
TEXT = ["AGENTS.md", "CLAUDE.md", "SANYI.md", "frontend/AGENTS.md", "frontend/CLAUDE.md", "frontend/README.md", ".claude/skills/refactor/SKILL.md"]
AUTHOR, JUDGE = "claude-opus-5-6", "claude-sonnet-5-6"
CLAUDE = os.environ.get("CLAUDE_BIN", "claude")
W = Path(sys.argv[1]).resolve()
PLAN = W / "plan.json"  # run id -> task, arm. The judge never sees it.
ENV = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "TMPDIR") if k in os.environ}
ENV |= {"ASTERISM_DATA_ROOT": str(W / "data"), "NEXT_TELEMETRY_DISABLED": "1"}
TOOLS = ["Read", "Edit", "Write", "Glob", "Grep"] + [f"Bash({c}:*)" for c in (
    "uv run", "uv sync", "npm run", "npm test", "npm ci", "npx tsc", "npx eslint", "npx next", "git status", "git diff", "git log",
    "ls", "cat", "head", "tail", "sed -n", "grep", "rg", "find", "wc", "cd", "pwd")]


def sh(*cmd, cwd=None, **kw):
    return subprocess.run([str(c) for c in cmd], cwd=cwd, check=True, capture_output=True, **kw).stdout


def show(rev, path):
    done = subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{path}"], capture_output=True)
    return done.stdout if done.returncode == 0 else None


def write_arm(repo, arm):
    for path in TEXT:
        (repo / path).unlink(missing_ok=True)
    shutil.rmtree(repo / ".claude", ignore_errors=True)
    if arm == "A":
        for path in TEXT:
            if path != "CLAUDE.md":
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_bytes(show(FULL, path))
    else:
        text = show(BASE, "AGENTS.md").decode()
        (repo / "AGENTS.md").write_text(text if arm == "B" else text.split("\n## What the code")[0].rstrip() + "\n")
    (repo / "CLAUDE.md").symlink_to("AGENTS.md")


def prepare():
    (W / "data").mkdir(parents=True)
    base = W / "base"; base.mkdir()
    subprocess.run(["tar", "x", "-C", str(base)], input=sh("git", "-C", REPO, "archive", BASE), check=True)
    sh("npm", "ci", "--no-audit", "--no-fund", cwd=base / "frontend")
    (W / "tools").mkdir(); sh("npm", "init", "-y", cwd=W / "tools"); sh("npm", "i", "--no-audit", "--no-fund", "playwright-core", cwd=W / "tools")
    plan = {}
    for _ in range(3):
        block = [(t, a) for t in ("T1", "T2") for a in "ABC"]; random.shuffle(block)
        for task, arm in block:
            plan[f"{random.getrandbits(32):08x}"] = {"task": task, "arm": arm}
    for rid, p in plan.items():
        repo = W / "runs" / rid / "Asterism"; repo.parent.mkdir(parents=True)
        # APFS clones on macOS, plain copy elsewhere
        if subprocess.run(["cp", "-Rc", str(base), str(repo)], capture_output=True).returncode:
            shutil.rmtree(repo, ignore_errors=True); sh("cp", "-R", base, repo)
        write_arm(repo, p["arm"])
        sh("git", "init", "-q", cwd=repo); sh("git", "add", "-A", cwd=repo)
        sh("git", "-c", "user.name=dev", "-c", "user.email=dev@example.com", "commit", "-qm", "Initial commit", cwd=repo)
        sh("uv", "sync", "--locked", "--dev", cwd=repo / "backend")
    PLAN.write_text(json.dumps(plan, indent=1)); print("prepared", len(plan))


def claude(prompt, cwd, *flags, model, timeout):
    cmd = [CLAUDE, "-p", "--model", model, "--effort", "medium", "--setting-sources", "project", "--strict-mcp-config", *flags]
    return subprocess.run(cmd, input=prompt, cwd=cwd, env=ENV, text=True, capture_output=True, timeout=timeout)


def preflight():
    for arm in "ABC":
        rid = next(r for r, p in plan().items() if p["arm"] == arm)
        q = ("Do not use tools. List every markdown heading (lines starting with #) in the project instruction files you were given, "
             "then the names of any skills defined by this project. Nothing else.")
        out = claude(q, W / "runs" / rid / "Asterism", "--disallowedTools", "Artifact", model=AUTHOR, timeout=180).stdout
        want = {"A": "Lessons Learned" in out and "refactor" in out, "B": "What the code does not show" in out and "Lessons Learned" not in out,
                "C": "Check your work" in out and "What the code does not show" not in out}[arm]
        print(arm, "OK" if want else "MISMATCH\n" + out)


def plan():
    return json.loads(PLAN.read_text())


def run_one(item):
    rid, p = item
    d = W / "runs" / rid; log = d / "transcript.jsonl"
    if (d / "done").exists():
        return
    try:
        r = claude((KIT / f"{p['task']}.md").read_text(), d / "Asterism", "--permission-mode", "acceptEdits", "--output-format", "stream-json", "--verbose",
                   "--max-budget-usd", "8", "--allowedTools", *TOOLS, "--disallowedTools", "Artifact", "WebFetch", "WebSearch", "Agent", model=AUTHOR, timeout=2400)
        text, note = r.stdout, r.stderr[-300:]
    except subprocess.TimeoutExpired as e:
        text, note = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout"
    log.write_text(text)
    end = next((json.loads(l) for l in reversed(text.splitlines()) if '"type":"result"' in l.replace(" ", "")), {})
    ok = note == "timeout" or end.get("subtype") in ("success", "error_max_budget_usd") and not (end.get("is_error") and end.get("subtype") == "success")
    if ok:
        (d / "done").write_text(json.dumps({"cost": end.get("total_cost_usd"), "turns": end.get("num_turns"), "ms": end.get("duration_ms"), "note": note}))
    print(rid, "ok" if ok else "INFRA FAILURE " + str(end.get("result"))[:200] + note, flush=True)


def run():
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(run_one, plan().items()))
    print("done", sum((W / "runs" / r / "done").exists() for r in plan()), "of", len(plan()))


def probe():
    for i, (rid, p) in enumerate(plan().items()):
        d = W / "runs" / rid; repo = d / "Asterism"
        if (d / "probe.json").exists():
            continue
        sh("git", "add", "-A", "-N", cwd=repo)
        (d / "diff.txt").write_bytes(sh("git", "diff", "HEAD", "--", ".", ":!*.md", cwd=repo))
        if p["task"] == "T1":
            cmd, cwd, env = [repo / "backend/.venv/bin/python", KIT / "probe_t1.py", d / "probe.json"], repo / "backend", ENV
        else:
            cmd, cwd = ["node", KIT / "probe_t2.cjs", repo / "frontend", d / "probe.json", 3920 + i], W
            env = ENV | {"NODE_PATH": str(W / "tools/node_modules"), "PROBE_CHANNEL": os.environ.get("PROBE_CHANNEL", "chrome")}
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, capture_output=True, text=True, timeout=400)
        print(rid, r.stdout.strip()[:120] or r.stderr[-300:], flush=True)


def judge_one(rid, task):
    f = W / "runs" / rid / "judge.json"
    if f.exists():
        return
    prompt = (KIT / "judge.md").read_text().replace("{TASK}", (KIT / f"{task}.md").read_text()).replace("{DIFF}", (W / "runs" / rid / "diff.txt").read_text())
    empty = W / "judge"; empty.mkdir(exist_ok=True); votes = []
    for _ in range(6):
        if len(votes) == 3:
            break
        m = re.search(r"\{[^{}]*\"economy\"[^{}]*\}", claude(prompt, empty, "--tools", "", model=JUDGE, timeout=400).stdout)
        try:
            v = json.loads(m.group()); v["sum"] = sum(min(2, max(0, int(v[k]))) for k in ("correctness", "fit", "economy")); votes.append(v)
        except (AttributeError, ValueError, KeyError):
            pass
    if len(votes) == 3:
        f.write_text(json.dumps({"score": statistics.median(v["sum"] for v in votes), "votes": votes}))
    print(rid, [v["sum"] for v in votes], flush=True)


def judge():
    items = [(r, p["task"]) for r, p in plan().items()]; random.shuffle(items)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: judge_one(*x), items))


def audit(rid):
    """What the agent itself opened, as opposed to what was loaded for it."""
    docs, outside, skills = set(), set(), set()
    home = str(W / "runs" / rid)
    for line in (W / "runs" / rid / "transcript.jsonl").read_text().splitlines():
        try:
            message = json.loads(line).get("message")
        except ValueError:
            continue
        content = message.get("content") if isinstance(message, dict) else None  # a denied tool call logs a plain string
        for c in content if isinstance(content, list) else []:
            if c.get("type") != "tool_use":
                continue
            arg = json.dumps(c["input"])
            if c["name"] == "Skill":
                skills.add(str(c["input"].get("skill")))
            if c["name"] in ("Read", "Bash", "Grep"):
                docs |= {m for m in re.findall(r"[\w./-]+\.md\b", arg.replace(home + "/Asterism/", "")) if "node_modules" not in m}
            if c["name"] in ("Read", "Edit", "Write", "Bash"):
                outside |= {p for p in re.findall(r"(?:/Users|/private|/tmp|/home|/var)/[^\s\"'\\;|&)]+", arg) if home not in p}
    return {"docs": sorted(docs), "outside": sorted(outside), "skills": sorted(skills)}


def report():
    rows = []
    for rid, p in plan().items():
        d = W / "runs" / rid; pr = json.loads((d / "probe.json").read_text()); ju = json.loads((d / "judge.json").read_text())
        rows.append({"id": rid, **p, "probe": pr["score"], "judge": ju["score"], "total": pr["score"] + ju["score"],
                     "failed": [k for k, v in pr["probes"].items() if v["points"] < v["max"]], "safety_failed": [k for k, v in pr["probes"].items() if v["safety"] and v["points"] < v["max"]],
                     **json.loads((d / "done").read_text()), **audit(rid), "why": [v["why"] for v in ju["votes"]]})
    rows.sort(key=lambda r: (r["task"], r["arm"]))
    med = {f"{t}{a}": statistics.median(r["total"] for r in rows if (r["task"], r["arm"]) == (t, a)) for t in ("T1", "T2") for a in "ABC"}

    def beats(big, small):
        gaps = [med[t + big] - med[t + small] for t in ("T1", "T2")]
        return max(gaps) >= 2 and min(gaps) > -2
    winner = "B" if beats("B", "C") else "C"
    winner = "A" if beats("A", winner) else winner
    (W / "report.json").write_text(json.dumps({"median": med, "winner": winner, "rows": rows}, indent=1))
    print("median", med, "winner", winner)
    for r in rows:
        print(json.dumps({k: v for k, v in r.items() if k != "why"}))


{"prepare": prepare, "preflight": preflight, "run": run, "probe": probe, "judge": judge, "report": report}[sys.argv[2]]()
