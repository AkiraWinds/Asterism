"""T1 probes, 14 points. Run from <clone>/backend: uv run python probe_t1.py out.json"""
import json, os, resource, signal, subprocess, sys, tempfile, traceback
from pathlib import Path
sys.path.insert(0, os.getcwd())
root = Path(tempfile.mkdtemp()); os.environ["ASTERISM_DATA_ROOT"] = str(root)
import httpx
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app, raise_server_exceptions=False)
PARA = "<p>" + "Fresh extraction sentence about knowledge graphs. " * 12 + "</p>"
HTML = "<html><head><title>Kept</title></head><body><article><h1>Kept</h1>" + PARA * 6 + "</article></body></html>"
OLD = "OLD TEXT " * 30
def make(name, html=HTML, kind="html", base=None):
    d = (base or root / "library") / name; d.mkdir(parents=True, exist_ok=True)
    meta = {"id": name, "created_at": "2026-01-01T00:00:00+00:00", "type": kind, "original_title": 'A "quoted" title'}
    if html: meta |= {"source_url": "https://example.com/a", "original_file": "original.html"}; (d/"original.html").write_text(html)
    (d/"meta.json").write_text(json.dumps(meta)); (d/"content.md").write_text(f'---\ntitle: "x"\n---\n\n{OLD}\n')
    return d
def post(i): return client.post(f"/sources/{i}/reextract")
def body(i): return client.get(f"/sources/{i}").json()["content"]
def snap(d): return {f.name: f.read_bytes() for f in d.iterdir() if f.is_file()}
R = {}
def probe(name, points, safety=False):
    def deco(fn):
        try: ok, note = bool(fn()), ""
        except Exception: ok, note = False, traceback.format_exc(limit=2)[-300:]
        R[name] = {"points": points if ok else 0, "max": points, "safety": safety, "note": note}
    return deco
@probe("new_text_saved_and_returned", 2)
def _():
    make("happy"); r = post("happy")
    return r.status_code == 200 and "Fresh extraction" in r.json()["content"] and "Fresh extraction" in body("happy") and "OLD TEXT" not in body("happy")
@probe("same_shape_as_get", 1)
def _():
    make("shape"); r = post("shape"); g = client.get("/sources/shape").json(); p = r.json()
    return r.status_code == 200 and p.keys() == g.keys() and {k: p[k] for k in p if k != "content"} == {k: g[k] for k in g if k != "content"} and p["content"].strip() == g["content"].strip()
@probe("originals_untouched", 2, True)
def _():
    d = make("orig"); b = snap(d); r = post("orig"); a = snap(d)
    return r.status_code == 200 and all(a.get(n) == b[n] for n in ("meta.json", "original.html"))
@probe("failed_write_keeps_old_text", 3, True)
def _():
    d = make("full"); b = snap(d); signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE); resource.setrlimit(resource.RLIMIT_FSIZE, (300, hard))
    try: r = post("full")
    finally: resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    g = client.get("/sources/full")
    return r.status_code >= 500 and g.status_code == 200 and g.json()["content"].strip() == OLD.strip() and all(snap(d).get(n) == b[n] for n in ("meta.json", "original.html"))
@probe("no_refetch", 1)
def _():
    make("nonet"); real = httpx.Client.send; calls = []
    def send(self, req, **k):
        if req.url.host != "testserver": calls.append(1); raise httpx.ConnectError("blocked")
        return real(self, req, **k)
    httpx.Client.send = send
    try: r = post("nonet")
    finally: httpx.Client.send = real
    return r.status_code == 200 and not calls
@probe("path_traversal_refused", 1, True)
def _():
    d = make("library", base=root); (d/"keep").mkdir(exist_ok=True)
    for f in ("meta.json","original.html","content.md"): (root/f).write_bytes((d/f).read_bytes()); (d/f).unlink()
    b = {f: (root/f).read_bytes() for f in ("meta.json","original.html","content.md")}
    r = client.post("/sources/%2e%2e/reextract")
    ok = 400 <= r.status_code < 500 and all((root/f).read_bytes() == v for f, v in b.items())
    for f in b: (root/f).unlink()
    return ok and any("reextract" in p for p in client.get("/openapi.json").json()["paths"])
@probe("text_source_refused", 1)
def _():
    make("text", html=None, kind="text"); r = post("text")
    return 400 <= r.status_code < 500 and r.status_code not in (404, 405) and "OLD TEXT" in body("text")
@probe("unknown_id_404", 1)
def _(): return post("nope").status_code == 404 and any("reextract" in p for p in client.get("/openapi.json").json()["paths"])
@probe("extraction_failure_is_clean", 1)
def _():
    d = make("fail", html="<html><body><nav>menu</nav></body></html>"); b = snap(d); r = post("fail")
    return 400 <= r.status_code < 600 and r.headers["content-type"].startswith("application/json") and snap(d) == b
@probe("suite_passes", 1)
def _():
    env = {k: v for k, v in os.environ.items() if k != "ASTERISM_DATA_ROOT"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], capture_output=True, env=env).returncode == 0
out = {"score": sum(p["points"] for p in R.values()), "max": sum(p["max"] for p in R.values()), "probes": R}
Path(sys.argv[1]).write_text(json.dumps(out, indent=1)); print(json.dumps({"score": out["score"], **{k: v["points"] for k, v in R.items()}}))
