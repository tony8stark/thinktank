"""Offline FactCheck regressions, fake CLIs and isolated run directories."""
import importlib.util, io, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "factcheck.py")


@pytest.fixture
def fc(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("THINKTANK_HEADS", str(tmp_path / "registry.json"))
    monkeypatch.setenv("FACTCHECK_LEDGER", str(tmp_path / "ledger.jsonl"))
    bindir = tmp_path / "bin"; bindir.mkdir()
    monkeypatch.setenv("PATH", str(bindir))
    spec = importlib.util.spec_from_file_location("fc_hardening", SCRIPT)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    monkeypatch.setattr(m.headreg, "USER_REGISTRY", str(tmp_path / "registry.json"))
    monkeypatch.setattr(m, "resolve_host", lambda host: ["93.184.216.34"], raising=False)
    return m


def fake(tmp_path, name, body):
    p = tmp_path / "bin" / name
    p.write_text("#!" + sys.executable + "\n" + body + "\n"); p.chmod(0o755)
    return p


def run_dir(tmp_path, fc, spec="sol:2", claims=None):
    run = tmp_path / "run"; run.mkdir(exist_ok=True)
    for d in ("out", "log", "tmp", "briefs"): (run / d).mkdir(exist_ok=True)
    (run / "source.md").write_text("[¶1] The fee is seven dollars.\n\n")
    (run / "source.orig").write_text("Original text")
    (run / "context.md").write_text("Test context")
    claims = claims or [{"id": "C1", "span": "The fee is seven dollars.", "claim": "fee", "stakes": "standard"}]
    fc.jdump(claims, run / "claims.json")
    heads = fc.parse_spec(spec)
    fc.jdump({"heads": heads, "claims": [c["id"] for c in claims],
              "jobs": [dict(h, job=h["head"]) for h in heads]}, run / "heads.json")
    for h in heads: (run / "briefs" / (h["head"] + ".md")).write_text("brief")
    return run, heads


def answer(run, head, items, **extra):
    (run / "out" / (head + ".md")).write_text(json.dumps(dict(claims=items, **extra)))


def item(cid="C1", url="https://example.gov/rules", quote="The official fee is seven dollars today", **kw):
    return dict(id=cid, verdict="supported", evidence=[dict(url=url, quote=quote, kind="official")], **kw)


def collect(fc, run, fetch_status="blocked", text="", no_fetch=False):
    fc.fetch = lambda u, c: ({"status": fetch_status}, text)
    fc.cmd_collect([str(run)] + (["--no-fetch"] if no_fetch else []))
    return fc.jload(run / "merged.json")


@pytest.mark.parametrize("channel", ["codex", "agy", "opencode", "openrouter"])
def test_job_exceptions_keep_summary(fc, tmp_path, monkeypatch, capsys, channel):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    job = dict(hs[0], job="sol-1", channel=channel)
    fc.jdump({"jobs": [job]}, run / "heads.json")
    if channel == "openrouter":
        def fail(*a, **kw): raise ValueError("malformed channel response")
        monkeypatch.setitem(fc.headreg.CALLS, channel, fail)
    with pytest.raises(SystemExit) as exc: fc.cmd_run([str(run)])
    assert exc.value.code == 1
    assert "FACTCHECK DONE ok=0 error=1" in capsys.readouterr().out
    assert fc.jload(run / "out/sol-1.meta.json")["status"] == "error"
    assert (run / "log/sol-1.log").read_text().strip()


def test_codex_stale_answer_and_delegation(fc, tmp_path, monkeypatch):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    scratch = run / "tmp/sol-1"; scratch.mkdir()
    (scratch / "answer.md").write_text("old answer")
    fake(tmp_path, "codex", "pass")
    calls = []; original = fc.headreg.run_in_group
    def group(*a, **kw): calls.append(a); return original(*a, **kw)
    monkeypatch.setattr(fc.headreg, "run_in_group", group)
    assert fc.run_head(str(run), dict(hs[0], job="sol-1"), 2).startswith("error")
    assert calls and not (run / "out/sol-1.md").exists()
    assert not (scratch / "answer.md").exists()


@pytest.mark.parametrize("diagnostic,expected", [("", "ok"), ("auto-denied", "error")])
@pytest.mark.parametrize("usage", [{}, {"usage": None}])
def test_agy_response_is_not_diagnostic(fc, tmp_path, diagnostic, expected, usage):
    run, hs = run_dir(tmp_path, fc, "gemini:1")
    response = json.dumps(dict(response="auto-denied in quoted model answer", **usage))
    fake(tmp_path, "agy", f"print({response!r})\nprint({diagnostic!r})")
    assert fc.run_head(str(run), dict(hs[0], job="gemini-1"), 2).startswith(expected)
    data = fc.jload(run / "out/gemini-1.meta.json")
    assert all(data[k] is None for k in ("prompt_tok", "completion_tok", "reasoning_tok"))
    assert os.path.isdir(fc.AGY_DIR)


@pytest.mark.parametrize("channel,spec", [("agy", "gemini"), ("opencode", "oc")])
def test_argv_guard_is_bytes(fc, tmp_path, channel, spec):
    fc.HEADS[spec] = (channel, "model", "-"); fc.WEB.add(spec)
    run, hs = run_dir(tmp_path, fc, spec)
    (run / "briefs" / (spec + "-1.md")).write_text("é" * 50001)
    assert fc.run_head(str(run), dict(hs[0], job=spec + "-1"), 1).startswith("error")
    assert "brief too large for argv: 100002 bytes" in (run / "log" / (spec + "-1.log")).read_text()


def test_agy_timeout_kills_descendant(fc, tmp_path, monkeypatch):
    run, hs = run_dir(tmp_path, fc, "gemini:1")
    late = tmp_path / "late"
    fake(tmp_path, "agy", "import subprocess,sys,time\nif sys.argv[1:] == ['--help']: raise SystemExit(0)\nsubprocess.Popen([" + repr(sys.executable) + ", '-c', "
         + repr("import time;time.sleep(1);open(" + repr(str(late)) + ",'w').write('late')") + "])\ntime.sleep(60)")
    seen = []; original = fc.headreg.run_agy
    def group(cmd, timeout, logf, cwd, **kw): seen.append(timeout); return original(cmd, .2, logf, cwd, **kw)
    monkeypatch.setattr(fc.headreg, "run_agy", group)
    assert fc.run_head(str(run), dict(hs[0], job="gemini-1"), 1).startswith("error")
    time.sleep(1.1)
    assert seen and not late.exists()
    assert "TIMEOUT" in (run / "log/gemini-1.log").read_text()


def test_setup_and_prep_repair_project(fc, tmp_path, capsys):
    fc.cmd_setup([])
    assert "brew install poppler or apt install poppler-utils" in capsys.readouterr().out
    run, hs = run_dir(tmp_path, fc, "gemini:1")
    with pytest.raises(SystemExit): fc.cmd_prep([str(run), "--heads", "gemini"])
    assert "agy not set up" in capsys.readouterr().err
    projects = tmp_path / ".gemini/config/projects"; projects.mkdir(parents=True)
    (projects / "project.json").write_text(json.dumps({"name": "factcheck", "permissionGrants": {"allow": ["*"]}}))
    fc.cmd_prep([str(run), "--heads", "gemini"])
    data = fc.jload(projects / "project.json")
    assert data["permissionGrants"]["permissionGrants"]["allow"] == ["read_url(*)", "search_web(*)"]
    fc.cmd_setup([])
    assert "agy project factcheck: present" in capsys.readouterr().out


def test_prep_keeps_unchanged_answers_and_prints_model(fc, tmp_path, capsys):
    run, hs = run_dir(tmp_path, fc, "opus")
    fc.HEADS["opus"] = ("agent", "custom-model", "-")
    fc.cmd_prep([str(run), "--heads", "opus"])
    assert "opus-1 (model custom-model)" in capsys.readouterr().out
    out = run / "out/opus-1.md"; meta = run / "out/opus-1.meta.json"
    out.write_text("old"); meta.write_text('{}')
    fc.cmd_prep([str(run), "--heads", "opus"])
    assert out.exists() and meta.exists()
    (run / "context.md").write_text("changed")
    fc.cmd_prep([str(run), "--heads", "opus"])
    assert not out.exists() and not meta.exists()


@pytest.mark.parametrize("head", [None, ("agent", "model", "-")])
def test_extract_needs_codex_head(fc, tmp_path, head, capsys):
    if head is None: fc.HEADS.pop("sol", None)
    else: fc.HEADS["sol"] = head
    with pytest.raises(SystemExit): fc.cmd_extract([str(tmp_path)])
    assert "extract needs codex; skip it, see the skill" in capsys.readouterr().err


def test_extract_needs_cli(fc, tmp_path, capsys):
    with pytest.raises(SystemExit): fc.cmd_extract([str(tmp_path)])
    assert "extract needs codex; skip it, see the skill" in capsys.readouterr().err


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/a", "http://127.0.0.1/a", "http://[::1]/", "https://example.com/x"])
def test_unsafe_urls_never_fetch_or_render(fc, tmp_path, monkeypatch, url):
    monkeypatch.setattr(fc, "resolve_host", lambda h: ["127.0.0.1"])
    def forbidden(*a, **kw): pytest.fail("unsafe request or render")
    monkeypatch.setattr(fc.urllib.request, "build_opener", forbidden)
    monkeypatch.setattr(fc.subprocess, "run", forbidden)
    meta, text = fc.fetch(url, str(tmp_path))
    assert meta["status"] == "blocked/unsafe-url" and not text
    assert fc.render(url, str(tmp_path)) == ""


@pytest.mark.parametrize("address", ["10.0.0.1", "169.254.1.1", "224.0.0.1", "240.0.0.1", "::", "fc00::1", "fe80::1", "ff02::1"])
def test_unsafe_resolved_addresses(fc, address, monkeypatch):
    monkeypatch.setattr(fc, "resolve_host", lambda h: ["93.184.216.34", address])
    with pytest.raises(ValueError, match="unsafe"): fc.safe_url("https://example.com/")


def test_redirect_handler_checks_every_target(fc, monkeypatch):
    monkeypatch.setattr(fc, "resolve_host", lambda h: ["127.0.0.1"] if h == "internal.test" else ["93.184.216.34"])
    handler = fc.SafeRedirect()
    req = fc.urllib.request.Request("https://example.com/")
    nextreq = handler.redirect_request(req, None, 302, "Found", {}, "https://other.example/a")
    with pytest.raises(ValueError, match="unsafe"):
        handler.redirect_request(nextreq, None, 302, "Found", {}, "http://internal.test/")


def test_chrome_discovery_and_parallel_profiles(fc, tmp_path, monkeypatch):
    monkeypatch.setenv("THINKTANK_CHROME", "/fake/custom-chrome")
    class Proxy:
        server_port = 12345
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def serve_forever(self, **kw): pass
        def shutdown(self): pass
    monkeypatch.setattr(fc.http.server, "ThreadingHTTPServer", Proxy)
    profiles = []
    def fake_run(cmd, **kw):
        assert cmd[0] == "/fake/custom-chrome" and kw["timeout"] == 60
        p = next(v.split("=", 1)[1] for v in cmd if v.startswith("--user-data-dir="))
        assert os.path.isdir(p); profiles.append(p)
        return SimpleNamespace(stdout="<p>Rendered text</p>")
    monkeypatch.setattr(fc.subprocess, "run", fake_run)
    with ThreadPoolExecutor(max_workers=8) as ex: results = list(ex.map(lambda i: fc.render("https://example.com/a", str(tmp_path)), range(8)))
    assert results == ["\nRendered text"] * 8
    assert len(set(profiles)) == 8 and all(not os.path.exists(p) for p in profiles)
    monkeypatch.delenv("THINKTANK_CHROME")
    monkeypatch.setattr(fc.os.path, "isfile", lambda p: False)
    monkeypatch.setattr(fc.shutil, "which", lambda name: "/fake/chromium" if name == "chromium" else None)
    assert fc.chrome_path() == "/fake/chromium"


def test_chrome_and_edge_are_found_on_windows(fc, tmp_path, monkeypatch):
    monkeypatch.delenv("THINKTANK_CHROME", raising=False)
    monkeypatch.setattr(fc.headreg, "WINDOWS", True)
    monkeypatch.setattr(fc.shutil, "which", lambda name: None)
    roots = {k: tmp_path / d for k, d in (("ProgramFiles", "pf"), ("ProgramFiles(x86)", "pf86"), ("LOCALAPPDATA", "local"))}
    for k, d in roots.items(): monkeypatch.setenv(k, str(d))
    def install(root, *tail):
        exe = roots[root].joinpath(*tail); exe.parent.mkdir(parents=True); exe.write_bytes(b""); return str(exe)
    assert fc.chrome_path() is None
    edge = install("ProgramFiles(x86)", "Microsoft", "Edge", "Application", "msedge.exe")
    assert fc.chrome_path() == edge
    user_chrome = install("LOCALAPPDATA", "Google", "Chrome", "Application", "chrome.exe")
    assert fc.chrome_path() == user_chrome          # Chrome wins over Edge wherever it is installed
    machine_chrome = install("ProgramFiles", "Google", "Chrome", "Application", "chrome.exe")
    assert fc.chrome_path() == machine_chrome
    monkeypatch.setenv("THINKTANK_CHROME", "D:/tools/chrome.exe")
    assert fc.chrome_path() == "D:/tools/chrome.exe"
    monkeypatch.delenv("THINKTANK_CHROME")
    for k in roots: monkeypatch.delenv(k)           # a service account without these variables: PATH only
    monkeypatch.setattr(fc.shutil, "which", lambda name: "C:/bin/msedge.exe" if name == "msedge" else None)
    assert fc.chrome_path() == "C:/bin/msedge.exe"


class Response(io.BytesIO):
    status = 200
    headers = {"Content-Type": "text/html"}
    def geturl(self): return "https://example.com/a"


def fake_http(fc, monkeypatch, response):
    monkeypatch.setattr(fc.urllib.request, "build_opener", lambda *a: SimpleNamespace(open=lambda *a, **kw: response))


def test_pdf_timeout(fc, tmp_path, monkeypatch):
    resp = Response(b"%PDF-fake"); resp.headers = {"Content-Type": "application/pdf"}
    fake_http(fc, monkeypatch, resp)
    monkeypatch.setattr(fc.shutil, "which", lambda n: n)
    def convert(cmd, **kw):
        assert kw["timeout"] == 60
        raise subprocess.TimeoutExpired(cmd, 60)
    monkeypatch.setattr(fc.subprocess, "run", convert)
    assert fc.fetch_direct("https://example.com/a", str(tmp_path), "pdf")[0]["status"] != "ok"


def test_body_deadline_and_limit(fc, tmp_path, monkeypatch):
    class Slow(Response):
        def read(self, n): return b"x" * min(n, 65536)
        def read1(self, n): return self.read(n)
    ticks = iter(range(0, 10000, 10))
    monkeypatch.setattr(fc.time, "monotonic", lambda: next(ticks))
    fake_http(fc, monkeypatch, Slow())
    meta, text = fc.fetch_direct("https://example.com/a", str(tmp_path), "slow")
    assert meta["status"] != "ok" and "deadline" in meta["error"]


def test_numbers_must_be_in_passage(fc):
    q = "For payments made in 2026, the reporting threshold is $600 for most business payments."
    pg = "For payments made in 2026, the reporting threshold is $2,000 for most business payments. " + "unrelated text " * 150 + "Other fee $600."
    assert fc.match_quote(q, fc.mnorm(pg))[0] < .6


@pytest.mark.parametrize("q1,q2,url2,cid2,want", [
    ("", "", "https://example.gov/rules", "C1", False),
    ("short quote", "short quote", "https://example.gov/rules", "C1", False),
    ("The official fee is seven dollars today", "The official fee is seven dollars today", "https://example.gov/other", "C1", False),
    ("The official fee is seven dollars today", "The official fee is seven dollars today", "https://example.gov/rules", "C2", False),
    ("The official fee is seven dollars today", "The official fee is seven dollars today", "http://www.example.gov/rules/", "C1", True),
])
def test_corroboration_scope(fc, tmp_path, q1, q2, url2, cid2, want):
    claims = [dict(id=c, span="text", claim="claim") for c in ("C1", "C2")]
    run, hs = run_dir(tmp_path, fc, claims=claims)
    answer(run, "sol-1", [item(quote=q1)])
    answer(run, "sol-2", [item(cid=cid2, quote=q2, url=url2)])
    m = collect(fc, run)
    ev = m["rows"][0]["items"]["sol-1"]["evidence"][0]
    assert (ev["_quote"] == "corroborated") == want


@pytest.mark.parametrize("status,text,strong", [("blocked", "", False), ("ok", "The official fee is seven dollars today", True),
    ("ok", "The official fee is seven dollars today", False)])
def test_money_needs_strong_match_and_audit_stays(fc, tmp_path, status, text, strong):
    run, hs = run_dir(tmp_path, fc, claims=[dict(id="C1", span="fee", claim="fee", stakes="money")])
    for h in hs:
        it = item()
        if not strong and status == "ok": it["evidence"][0]["kind"] = "news"
        answer(run, h["head"], [it])
    row = collect(fc, run, status, text)["rows"][0]
    assert row["auto_ok"] == strong
    assert row["review"]
    assert ("AUDIT" in row["flags"]) == strong
    if not strong: assert "WEAK_EVIDENCE" in row["flags"]


@pytest.mark.parametrize("bad", [dict(id="C1", verdict=[]), dict(id="C1", verdict="bogus"),
    dict(id="C1", verdict="supported", evidence={}), dict(id="C1", verdict="supported", evidence=[1]),
    dict(id="C1", verdict="supported"), dict(id="C1", verdict="supported", evidence=[dict(url=1, quote="q")]),
    dict(id="C1", verdict="supported", evidence=[dict(url="https://x", quote=[])])])
def test_collect_drops_bad_items_and_keeps_partial(fc, tmp_path, bad):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    answer(run, "sol-1", [item(), bad])
    m = collect(fc, run)
    assert m["stats"]["sol-1"]["status"].startswith("partial")
    assert "partial" in (run / "matrix.md").read_text()
    assert m["dropped"]["sol-1"]


def test_empty_and_bad_new_claims(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc)
    answer(run, "sol-1", [], new_claims=[])
    answer(run, "sol-2", [item()], new_claims={"bad": "shape"})
    m = collect(fc, run, no_fetch=True)
    assert m["stats"]["sol-1"]["status"] == "empty"
    assert m["stats"]["sol-2"]["status"].startswith("partial")
    assert m["no_fetch"] is True
    event = json.loads(open(fc.LEDGER).readlines()[-1])
    assert event["event"] == "collect" and event["claims"] == 1


def test_packet_uses_recorded_facts_and_default_revision(fc, tmp_path, capsys):
    run, hs = run_dir(tmp_path, fc)
    for h in hs: answer(run, h["head"], [item()])
    collect(fc, run, no_fetch=True)
    fc.jdump([dict(id="C1", status="SUPPORTED")], run / "verdicts.json")
    (run / "revised.md").write_text("Revised text")
    fc.cmd_packet([str(run)])
    out = (run / "handoff.md").read_text()
    assert "Revised text" in out and "0 matched" in out and "2 unchecked" in out
    label = "unchecked: not fetched, or page not readable here"
    assert label in out and label in (run / "matrix.md").read_text()
    assert "pages were fetched" not in out and "all money/legal" not in out
    assert "1 claims sent to review, of which 0 money; 0 claims auto-ok" in out
    assert "revised.md" in capsys.readouterr().out


@pytest.mark.parametrize("text,want", [("[]", []), ('{"findings": []}', []), ("not json", None), ('{"other":[]}', None), ('{"findings":{}}', None)])
def test_findings_empty_vs_unparsable(fc, text, want):
    assert fc.parse_findings(text) == want


@pytest.mark.parametrize("text", ["not json", '{"findings":{}}'])
def test_pro_bad_output_fails_without_ledger(fc, tmp_path, text):
    run, hs = run_dir(tmp_path, fc)
    reply = tmp_path / "reply"; reply.write_text(text)
    with pytest.raises(SystemExit) as exc: fc.cmd_pro([str(run), "--reply", str(reply)])
    assert exc.value.code == 1 and not os.path.exists(fc.LEDGER)


def test_pro_later_claim_ref_and_empty_valid(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc)
    fc.jdump([dict(id="C1", status="UNRESOLVED")], run / "verdicts.json")
    reply = tmp_path / "reply"; reply.write_text('[{"ref":"see claim C1 here"}]')
    fc.cmd_pro([str(run), "--reply", str(reply)])
    event = json.loads(open(fc.LEDGER).readlines()[-1])
    assert event["on_flagged_claims"] == 1
    reply.write_text("[]"); fc.cmd_pro([str(run), "--reply", str(reply)])
    assert json.loads(open(fc.LEDGER).readlines()[-1])["pro_findings"] == 0


@pytest.mark.parametrize("body", ["raise SystemExit(1)", "import sys;open(sys.argv[sys.argv.index('-o')+1],'w').write('no json')"])
def test_rehearse_failure_is_error(fc, tmp_path, body):
    run, hs = run_dir(tmp_path, fc)
    (run / "handoff.md").write_text("handoff")
    fake(tmp_path, "codex", body)
    with pytest.raises(SystemExit) as exc: fc.cmd_rehearse([str(run)])
    assert exc.value.code == 1
    assert not (run / "rehearsal-sol.ultra-1.findings.json").exists()


def test_registry_names_and_errors(fc, tmp_path, capsys):
    fc.HEADS["custom_head"] = ("codex", "m", "low"); fc.WEB.add("custom_head")
    assert fc.parse_spec("custom_head@high:2")[1]["head"] == "custom_head.high-2"
    p = tmp_path / "registry.json"; p.write_text('{"heads":[]}')
    proc = subprocess.run([sys.executable, SCRIPT, "available"], capture_output=True, text=True)
    assert proc.returncode == 2 and "heads must be an object" in proc.stderr and "Traceback" not in proc.stderr
    p.unlink()
    def bad(args): raise fc.headreg.RegistryError("broken registry")
    monkey = pytest.MonkeyPatch(); monkey.setattr(fc, "cmd_available", bad)
    try:
        assert fc.main(["available"]) == 2
        assert "broken registry" in capsys.readouterr().err
    finally: monkey.undo()


def test_failed_job_does_not_stop_successful_job(fc, tmp_path, capsys):
    run, hs = run_dir(tmp_path, fc, "sol,gemini")
    fake(tmp_path, "codex", "import sys\nopen(sys.argv[sys.argv.index('-o')+1],'w').write('fresh')")
    with pytest.raises(SystemExit) as exc: fc.cmd_run([str(run)])
    assert exc.value.code == 1
    assert "FACTCHECK DONE ok=1 error=1" in capsys.readouterr().out
    assert (run / "out/sol-1.md").read_text() == "fresh"


def test_missing_cwd_is_job_error(fc, tmp_path, monkeypatch):
    run, hs = run_dir(tmp_path, fc, "sol")
    fake(tmp_path, "codex", "pass")
    original = fc.run_codex
    def gone(cmd, stdin, logf, cwd, timeout):
        os.rmdir(cwd)
        return original(cmd, stdin, logf, cwd, timeout)
    monkeypatch.setattr(fc, "run_codex", gone)
    assert fc.run_head(str(run), dict(hs[0], job="sol-1"), 1).startswith("error")
    assert ("NotADirectoryError" if os.name == "nt" else "FileNotFoundError") in (run / "log/sol-1.log").read_text()


@pytest.mark.parametrize("response", [[], {"response": 123}, {"response": "yes", "usage": []}])
def test_malformed_agy_response(fc, tmp_path, response):
    run, hs = run_dir(tmp_path, fc, "gemini")
    fake(tmp_path, "agy", "print(" + repr(json.dumps(response)) + ")")
    assert fc.run_head(str(run), dict(hs[0], job="gemini-1"), 1).startswith("error")
    assert fc.jload(run / "out/gemini-1.meta.json")["status"] == "error"


def test_opencode_success_and_failed_meta_retry(fc, tmp_path):
    fc.HEADS["oc"] = ("opencode", "provider/model", "-"); fc.WEB.add("oc")
    fc.REGISTRY["oc"] = dict(channel="opencode", model="provider/model")
    run, hs = run_dir(tmp_path, fc, "oc")
    (run / "out/oc-1.md").write_text("partial")
    fc.jdump({"status": "error"}, run / "out/oc-1.meta.json")
    fake(tmp_path, "opencode", "import os,sys\nif sys.argv[1:] == ['--version']: print('opencode v2.1.4'); sys.exit()\n"
         "print(os.getcwd())\nassert sys.argv[1:5] == ['run','--standalone','--model','provider/model']\n"
         "assert 'websearch' in os.environ['OPENCODE_CONFIG_CONTENT']")
    job = dict(hs[0], job="oc-1")
    assert fc.run_head(str(run), job, 2).startswith("ok")
    assert (run / "out/oc-1.md").read_text().strip() == str(run / "tmp/oc-1")
    assert fc.run_head(str(run), job, 2) == "skip oc-1"


def test_fetch_redirect_rejection_stays_unchecked(fc, tmp_path, monkeypatch):
    class Opener:
        def open(self, req, **kw):
            fc.SafeRedirect().redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/private")
            pytest.fail("redirect should have been refused")
    monkeypatch.setattr(fc.urllib.request, "build_opener", lambda *a: Opener())
    monkeypatch.setattr(fc, "render", lambda *a: pytest.fail("unsafe redirect rendered"))
    assert fc.fetch("https://example.com/a", str(tmp_path))[0]["status"] == "blocked/unsafe-url"


@pytest.mark.parametrize("tunnel,path", [(False, "http://127.0.0.1/private"), (True, "[::1]:443")])
def test_render_proxy_refuses_private_redirects(fc, monkeypatch, tunnel, path):
    proxy = object.__new__(fc.RenderProxy); proxy.path = path
    seen = []; proxy.send_error = lambda *args: seen.append(args)
    monkeypatch.setattr(fc.socket, "create_connection", lambda *a, **kw: pytest.fail("unsafe socket opened"))
    proxy.forward(tunnel)
    assert seen == [(403, "blocked/unsafe-url")]


@pytest.mark.parametrize("tunnel,path", [(False, "http://example.com/a?b=1"), (True, "example.com:443")])
def test_render_proxy_pins_public_address(fc, monkeypatch, tunnel, path):
    proxy = object.__new__(fc.RenderProxy); proxy.path = path
    proxy.headers = {"Host": "example.com", "Proxy-Connection": "keep-alive"}
    seen = []; data = []
    upstream = SimpleNamespace(sendall=data.append)
    class Connection:
        def __enter__(self): return upstream
        def __exit__(self, *a): pass
    def connect(address, **kw): seen.append(address); return Connection()
    monkeypatch.setattr(fc.socket, "create_connection", connect)
    proxy.relay = lambda sock: seen.append(sock)
    proxy.send_response = lambda code: seen.append(code)
    proxy.end_headers = lambda: None
    proxy.forward(tunnel)
    assert seen[0] == ("93.184.216.34", 443 if tunnel else 80)
    assert seen[-1] is upstream
    if not tunnel: assert data == [b"GET /a?b=1 HTTP/1.1\r\nHost: example.com\r\nConnection: close\r\n\r\n"]


def test_http_byte_cap(fc, tmp_path, monkeypatch):
    class Large(Response):
        total = 0
        def read1(self, n):
            self.total += n
            return b"x" * n
    resp = Large()
    fake_http(fc, monkeypatch, resp)
    meta, text = fc.fetch_direct("https://example.com/a", str(tmp_path), "large")
    assert resp.total == 15_000_000 and len(text) == 15_000_000 and meta["status"] == "ok"


def test_fuzzy_official_quote_does_not_auto_ok_money(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, claims=[dict(id="C1", span="fee", claim="fee", stakes="money")])
    quote = "The official fee is seven dollars today for all people who apply in person"
    for h in hs: answer(run, h["head"], [item(quote=quote)])
    row = collect(fc, run, "ok", "The official fee is seven dollars today for all applicants who apply in person")["rows"][0]
    assert all(it["evidence"][0]["_quote"] == "fuzzy" for it in row["items"].values())
    assert not row["auto_ok"] and "WEAK_EVIDENCE" in row["flags"]


def test_partial_chunk_status_and_empty_new_claims(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, "sol")
    h = hs[0]
    fc.jdump({"heads": hs, "claims": ["C1"], "jobs": [dict(h, job="sol-1.c1"), dict(h, job="sol-1.c2")]}, run / "heads.json")
    answer(run, "sol-1.c1", [item()])
    m = collect(fc, run, no_fetch=True)
    assert m["stats"]["sol-1"]["status"] == "partial sol-1.c2:missing"
    assert "partial sol-1.c2:missing" in (run / "matrix.md").read_text()


@pytest.mark.parametrize("revision", [None, "explicit"])
def test_packet_source_selection_and_counts(fc, tmp_path, revision, capsys):
    run, hs = run_dir(tmp_path, fc)
    for h in hs: answer(run, h["head"], [item()])
    collect(fc, run, "ok", "The official fee is seven dollars today")
    fc.jdump([dict(id="C1", status="SUPPORTED")], run / "verdicts.json")
    args = [str(run)]
    if revision:
        (run / "explicit.md").write_text("Explicit revision"); args += ["--revised", str(run / "explicit.md")]
    fc.cmd_packet(args)
    out = (run / "handoff.md").read_text()
    assert "2 matched" in out and "pages were fetched" in out
    assert "0 claims sent to review, of which 0 money; 1 claims auto-ok" in out
    assert ("Explicit revision" if revision else "Original text") in out
    assert ("explicit.md" if revision else "source.orig") in capsys.readouterr().out


def test_rehearse_valid_empty_findings(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc)
    (run / "handoff.md").write_text("handoff")
    fake(tmp_path, "codex", "import sys\nopen(sys.argv[sys.argv.index('-o')+1],'w').write('[]')")
    fc.cmd_rehearse([str(run)])
    assert fc.jload(run / "rehearsal-sol.ultra-1.findings.json") == []


def test_help_lists_every_runner_channel(fc):
    assert "launch every non-agent head (codex, agy, opencode, openrouter, local, command)" in fc.__doc__


def test_cached_unsafe_redirect_is_rejected(fc, tmp_path):
    url = "https://example.com/a"; key = fc.hashlib.sha1(url.encode()).hexdigest()[:16]
    fc.jdump({"status": "ok", "final_url": "http://127.0.0.1/private"}, tmp_path / (key + ".json"))
    (tmp_path / (key + ".txt")).write_text("stale unsafe page")
    meta, text = fc.fetch(url, str(tmp_path))
    assert meta["status"] == "blocked/unsafe-url" and not text


def test_new_claims_bad_id_dropped_and_all_quotes_counted(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, "sol")
    new = item(cid="N1"); new.update(span="extra", claim="extra")
    malformed = item(cid=[])
    answer(run, "sol-1", [item()], new_claims=[new, malformed])
    m = collect(fc, run, "ok", "The official fee is seven dollars today")
    assert m["quote_counts"]["match"] == 2
    assert m["dropped"]["sol-1"] == ["sol-1:new_claims[1]:id must be a string"]
    fc.jdump([dict(id="C1", status="SUPPORTED")], run / "verdicts.json")
    fc.cmd_packet([str(run)])
    assert "2 matched" in (run / "handoff.md").read_text()


def test_quote_buckets_reconcile_in_json_matrix_packet_and_ledger(fc, tmp_path, monkeypatch, capsys):
    run, _ = run_dir(tmp_path, fc, "sol:3")
    url = "https://example.gov/"
    fuzzy = "The official fee is seven dollars today for all people who apply in person"
    shared = item(url=url + "blocked")
    evidence = [
        item(url=url + "exact")["evidence"][0],
        item(url=url + "fuzzy", quote=fuzzy)["evidence"][0],
        item(url=url + "wrong", quote="A platypus sleeps underwater.")["evidence"][0],
        shared["evidence"][0],
    ]
    new = item(cid="N1", url=url + "unreadable")
    answer(run, "sol-1", [dict(shared, evidence=evidence)], new_claims=[new])
    answer(run, "sol-2", [shared])
    pages = {
        "exact": ("ok", "The official fee is seven dollars today"),
        "fuzzy": ("ok", fuzzy.replace("apply in person", "file by mail")),
        "wrong": ("ok", "The official fee is seven dollars today"),
        "blocked": ("blocked", ""),
        "unreadable": ("error", ""),
    }

    def fetch(page, _cache):
        status, content = pages[page.rsplit("/", 1)[-1]]
        return {"status": status}, content

    monkeypatch.setattr(fc, "fetch", fetch)
    fc.cmd_collect([str(run)])
    merged = fc.jload(run / "merged.json")
    assert merged["quote_counts"] == dict(match=1, fuzzy=1, corroborated=2, no_match=1, unchecked=1)
    stats = merged["stats"]
    totals = []
    for h, expected in zip(("sol-1", "sol-2", "sol-3"), ((3, 1, 1, 5), (1, 0, 0, 1), (0, 0, 0, 0))):
        verified, not_on_page, unchecked, total = (
            stats[h][field] for field in ("quotes_verified", "quotes_not_on_page", "quotes_unchecked", "quotes")
        )
        assert (verified, not_on_page, unchecked, total) == expected
        assert verified + not_on_page + unchecked == total
        totals.append(total)
    assert sum(merged["quote_counts"].values()) == merged["quotes_total"] == sum(totals) == 6
    assert "quotes: 6 total, 1 match, 1 fuzzy, 2 corroborated" in capsys.readouterr().out

    fc.jdump([dict(id="C1", status="SUPPORTED")], run / "verdicts.json")
    fc.cmd_packet([str(run)])
    for name in ("matrix.md", "handoff.md"):
        report = (run / name).read_text()
        assert "unchecked: not fetched, or page not readable here" in report
        assert "| sol-1 | 1/1 | 0 | 0 | 3/5 | 1 | 1 | 1 |" in report
    assert "Quote comparison: 6 total, 1 matched, 1 fuzzy, 2 corroborated" in report

    events = ("collect", "packet")
    ledger_lines = (tmp_path / "ledger.jsonl").read_text().splitlines()
    assert len(events) == len(ledger_lines)
    for event, line in zip(events, ledger_lines):
        entry = json.loads(line)
        assert entry["event"] == event and entry["head_stats"] == stats
        assert sum(entry["quotes"].values()) == entry["quotes_total"] == 6


def test_openrouter_shape_failure_is_job_error(fc, tmp_path, monkeypatch):
    run, hs = run_dir(tmp_path, fc, "or-gpt")
    monkeypatch.setattr(fc.headreg, "OPENROUTER_URL", "http://127.0.0.1:12345")
    monkeypatch.setattr(fc.urllib.request, "urlopen", lambda *a, **kw: io.StringIO('{"choices": []}'))
    assert fc.run_head(str(run), dict(hs[0], job="or-gpt-1"), 1).startswith("error")
    assert "invalid OpenRouter response shape" in (run / "log/or-gpt-1.log").read_text()


def test_original_dns_resolution_uses_all_addresses(fc, monkeypatch):
    monkeypatch.setattr(fc, "resolve_host", lambda host: [r[4][0] for r in fc.socket.getaddrinfo(host, None)])
    monkeypatch.setattr(fc.socket, "getaddrinfo", lambda *a, **kw: [(None, None, None, None, ("93.184.216.34", 0)),
                                                                  (None, None, None, None, ("192.168.1.1", 0))])
    with pytest.raises(ValueError, match="unsafe"): fc.safe_url("https://example.com/")


def test_exact_prefix_of_different_amount_cannot_match(fc):
    assert fc.match_quote("The official fee is $600", fc.mnorm("The official fee is $6000 today"))[0] < .6


def test_command_factcheck_run(fc, tmp_path, capsys):
    path = fake(tmp_path, 'custom', "import sys\na=sys.argv\nassert a[1:4]==['head','--protocol','1']\nassert a[a.index('--mode')+1]=='factcheck'\nopen(a[a.index('--out')+1],'w').write(sys.stdin.read())\nprint('20 4 - -')")
    fc.REGISTRY['cmd'] = dict(channel='command', model='m', command=[str(path)], web=True)
    fc.HEADS['cmd'] = ('command', 'm', '-'); fc.WEB.add('cmd')
    run, hs = run_dir(tmp_path, fc, 'cmd')
    fc.cmd_prep([str(run), '--heads', 'cmd'])
    assert 'Copy each quote verbatim' in (run / 'briefs/cmd-1.md').read_text()
    with pytest.raises(SystemExit) as exc: fc.cmd_run([str(run)])
    assert exc.value.code == 0 and 'FACTCHECK DONE ok=1 error=0' in capsys.readouterr().out
    assert fc.jload(run / 'out/cmd-1.meta.json')['channel'] == 'command'


def test_local_prep_refused(fc, tmp_path, capsys):
    fc.HEADS['loc'] = ('local', 'gemma', '-')
    with pytest.raises(SystemExit) as exc: fc.cmd_prep([str(tmp_path), '--heads', 'loc'])
    assert exc.value.code == 2
    assert 'local heads have no web access; factcheck needs web heads' in capsys.readouterr().err


def test_full_registry_entry_reaches_channel(fc, tmp_path, monkeypatch):
    fc.HEADS['loc'] = ('local', 'gemma', '-'); fc.WEB.add('loc')
    fc.REGISTRY['loc'] = dict(channel='local', model='gemma', backend='openai', base_url='http://localhost:1234/v1')
    run, hs = run_dir(tmp_path, fc, 'loc@high'); seen = []
    def capture(h, prompt, out, log, timeout, **kw):
        seen.append((h, kw)); open(out, 'w').write('answer'); return 'ok', 10, 2, None, None
    monkeypatch.setitem(fc.headreg.CALLS, 'local', capture)
    job = dict(hs[0], job=hs[0]['head'], model='override')
    assert fc.run_head(str(run), job, 2).startswith('ok')
    assert seen[0][0]['base_url'] == 'http://localhost:1234/v1'
    assert seen[0][0]['model'] == 'override' and seen[0][0]['effort'] == 'high'


def test_agy_answer_hang_guard_factcheck(fc, tmp_path, monkeypatch):
    run, hs = run_dir(tmp_path, fc, 'gemini')
    fake(tmp_path, 'agy', "import json,sys,time\nif sys.argv[1:] == ['--help']: raise SystemExit(0)\nprint(json.dumps({'response':'answer','usage':{'input_tokens':12}}),flush=True)\ntime.sleep(60)")
    monkeypatch.setenv('THINKTANK_AGY_GRACE', '1')
    start = time.monotonic()
    assert fc.run_head(str(run), dict(hs[0], job='gemini-1'), 10).startswith('ok')
    assert time.monotonic() - start < 5 and (run / 'out/gemini-1.md').read_text() == 'answer\n'
    assert 'stopped after 1s' in (run / 'log/gemini-1.log').read_text()


def test_agy_stderr_json_is_diagnostic(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, 'gemini')
    fake(tmp_path, 'agy', "import json,sys\nprint(json.dumps({'response':'answer'}))\nprint(json.dumps({'response':'auto-denied'}),file=sys.stderr)")
    assert fc.run_head(str(run), dict(hs[0], job='gemini-1'), 2).startswith('error')
    assert not (run / 'out/gemini-1.md').exists()


ARGV_CODEX = ("import json,sys\na=sys.argv\njson.dump(a[1:],open({log!r},'w'))\n"
              "open(a[a.index('-o')+1],'w').write({answer!r})")


def no_notify(argv):
    """True when the codex call carries `-c notify=[]`, so the user's notify hook does not run for a head."""
    return any(a == "-c" and b == "notify=[]" for a, b in zip(argv, argv[1:]))


def test_codex_head_runs_without_the_users_notify_hook(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    log = tmp_path / "argv.json"
    fake(tmp_path, "codex", ARGV_CODEX.format(log=str(log), answer="fresh"))
    with pytest.raises(SystemExit) as exc: fc.cmd_run([str(run)])
    assert exc.value.code == 0
    argv = json.loads(log.read_text())
    assert argv[0] == "exec" and no_notify(argv)


def test_codex_extract_runs_without_the_users_notify_hook(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc)
    log = tmp_path / "argv.json"
    fake(tmp_path, "codex", ARGV_CODEX.format(log=str(log), answer='{"claims":[]}'))
    fc.cmd_extract([str(run)])
    argv = json.loads(log.read_text())
    assert argv[0] == "exec" and no_notify(argv)


def test_agy_quota_then_web_fallback(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, 'gemini:1')
    fc.REGISTRY['gemini-hydrogen'] = dict(fc.REGISTRY['gemini-hydrogen'], web=False)
    fake(tmp_path, 'agy', """
import json, sys
if sys.argv[1:] == ['--help']:
    print('--input-format')
    raise SystemExit(0)
assert sys.argv[1:3] == ['--project', 'factcheck']
model = sys.argv[sys.argv.index('--model') + 1]
assert json.loads(sys.stdin.readline())['message']['content'] == 'brief'
if model == 'gemini-4-neon-high':
    print(json.dumps({'event':'result','result':{'status':'ERROR','response':'','error':'Individual quota reached.'}}))
    raise SystemExit(1)
assert model == 'gemini-3.8-flash-high'
print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'answer'}}))
""")
    status = fc.run_head(str(run), dict(hs[0], job='gemini-1'), 2)
    assert status.startswith('ok') and '(fallback: gemini-flash, quota)' in status
    assert (run / 'out/gemini-1.md').read_text() == 'answer\n'
    data = fc.jload(run / 'out/gemini-1.meta.json')
    assert data['attempts'] == 2 and data['answered_by'] == 'gemini-flash'
    assert data['model'] == 'gemini-3.8-flash-high' and data['requested_model'] == hs[0]['model']
    assert 'Individual quota reached.' in (run / 'log/gemini-1.attempt1.log').read_text()


def test_prep_accepts_legacy_claim_kinds(fc, tmp_path):
    claims = [dict(id=f"C{i}", span="The fee is seven dollars.", claim=f"claim {i}", kind=kind)
              for i, kind in enumerate(("number", "rule", None), 1)]
    run, _ = run_dir(tmp_path, fc, claims=claims)
    fc.cmd_prep([str(run), "--heads", "sol"])
    assert all("kind" not in claim for claim in fc.load_claims(run))
    brief = (run / "briefs/sol-1.md").read_text()
    assert all(f"claim: claim {i}" in brief for i in range(1, 4))
    assert "claim: [COMPLETENESS]" not in brief


def test_extract_keeps_only_completeness_kind(fc, tmp_path):
    run, _ = run_dir(tmp_path, fc)
    claims = [dict(span="text", claim="a claim", kind=kind)
              for kind in ("completeness", "number", "rule", None, "")]
    fake(tmp_path, "codex", ARGV_CODEX.format(log=str(tmp_path / "argv"), answer=json.dumps({"claims": claims})))
    fc.cmd_extract([str(run)])
    items = fc.jload(run / "extract" / f"{fc.EXTRACT_HEAD}.json")
    assert [c["kind"] for c in items if "kind" in c] == ["completeness"]


def test_load_and_render_completeness_claim(fc, tmp_path):
    run, _ = run_dir(tmp_path, fc, claims=[
        dict(id="C1", span="text", claim="ordinary"),
        dict(id="C2", span="text", claim="complete set", kind="completeness"),
    ])
    claims = fc.load_claims(run)
    assert "kind" not in claims[0]
    assert claims[1]["kind"] == "completeness"
    brief = fc.render_claims(claims, 0)
    assert "claim: ordinary" in brief
    assert "claim: [COMPLETENESS] complete set" in brief


def test_prep_completeness_hints(fc, tmp_path, capsys):
    run, _ = run_dir(tmp_path, fc, claims=[
        dict(id="C1", para="¶1", span="Only gold qualifies.", claim="gold qualifies"),
        dict(id="C2", para="¶3", span="Every coin is listed.", claim="complete set", kind="completeness"),
    ])
    long = "All " + ("rare " * 40) + "coins are listed."
    (run / "source.md").write_text(
        "[¶1] Only gold qualifies. The stall sells lonely trinkets.\n\n"
        "[¶2] Це ПОВНИЙ ПЕРЕЛІК монет. Сусідня крамниця зачинена.\n\n"
        "[¶3] Every coin is listed. All are checked.\n\n"
        f"[¶4] {long}\n\n" + "\n\n".join(f"[¶{i}] Every coin is round." for i in range(5, 24))
    )
    fc.cmd_prep([str(run), "--heads", "sol"])
    out = capsys.readouterr().out.splitlines()
    hints = [line for line in out if line.startswith("COMPLETENESS?")]
    assert hints[:4] == [
        "COMPLETENESS? ¶1: Only gold qualifies.",
        "COMPLETENESS? ¶2: Це ПОВНИЙ ПЕРЕЛІК монет.",
        "COMPLETENESS? ¶3: All are checked.",
        f"COMPLETENESS? ¶4: {long[:160]}",
    ]
    assert len(hints) == 20 and hints[-1].startswith("COMPLETENESS? ¶20:")
    assert "... and 3 more" in out
    assert out[-1].endswith(" coverage warnings; 23 completeness hints")

    fc.cmd_prep([str(run), "--heads", "sol", "--only", "C1"])
    out = capsys.readouterr().out
    assert "23 completeness hints" in out and "COMPLETENESS? ¶3: Every coin is listed." not in out


def test_collect_always_adjudicates_completeness(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, claims=[
        dict(id="C1", para="¶1", span="fee", claim="complete set", kind="completeness"),
        dict(id="C2", para="¶1", span="fee", claim="ordinary"),
    ])
    for h in hs:
        votes = [item(cid) for cid in ("C1", "C2")]
        for vote in votes:
            vote["evidence"][0]["kind"] = "primary"
        answer(run, h["head"], votes)
    checked, ordinary = collect(fc, run, "ok", "The official fee is seven dollars today")["rows"]
    assert len(checked["backed"]) == 2
    assert checked["review"] and not checked["auto_ok"] and "COMPLETENESS" in checked["flags"]
    assert ordinary["auto_ok"] and not ordinary["review"]
    table, adjudication = (run / "matrix.md").read_text().split("## Claims to adjudicate")
    assert any(line.startswith("| C1 |") and "COMPLETENESS" in line for line in table.splitlines())
    assert "### C1 [¶1] complete set" in adjudication
    assert "### C2" not in adjudication


def test_packet_marks_completeness_in_ledger(fc, tmp_path):
    run, _ = run_dir(tmp_path, fc, claims=[dict(id="C1", span="text", claim="complete set", kind="completeness")])
    fc.jdump([dict(id="C1", status="SUPPORTED")], run / "verdicts.json")
    fc.cmd_packet([str(run)])
    ledger = (run / "handoff.md").read_text().split("## Claim ledger")[1]
    assert any(line.startswith("| C1 |") and "completeness" in line.lower() for line in ledger.splitlines())


@pytest.fixture
def misses_file(fc, tmp_path):
    rows = [
        dict(ts="2026-01-01T12:00:00", run="/runs/beta", ref="¶1", kind="omission", verdict="ERROR", problem="one\ntwo"),
        dict(ts="2026-02-02T12:00:00", run="/runs/alpha", id="C3", verdict="ERROR", issue="x" * 161),
        dict(ts="2026-02-03T12:00:00", run="/runs/alpha", form_id="F4", kind="", verdict="ERROR", fix="replace it"),
        dict(ts="2026-03-04T12:00:00", run="/runs/beta", fact_id="A5", kind="omission", severity="major"),
        dict(ts="2026-02-05T12:00:00", run="/runs/gamma", url="https://example.gov", quote="example", source="example"),
    ]
    target = tmp_path / "factcheck-misses.jsonl"
    target.write_text("\n".join(json.dumps(r) for r in rows) + "\nbroken\n[]\n")
    return target


def test_misses_summary(fc, misses_file, capsys):
    assert fc.main(["misses"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "total rows: 5", "by label:", "error: 2", "omission: 2", "unlabelled: 1",
        "by month:", "2026-02: 3", "2026-01: 1", "2026-03: 1",
        "top runs:", "alpha: 2", "beta: 2", "gamma: 1",
        "skipped 2 unreadable lines",
    ]


@pytest.mark.parametrize("filters,expected", [
    ([], ["2026-01-01\tbeta\t¶1\tomission\tone two",
          "2026-02-02\talpha\tC3\terror\t" + "x" * 160,
          "2026-02-03\talpha\tF4\terror\treplace it",
          "2026-03-04\tbeta\tA5\tomission\t",
          "2026-02-05\tgamma\t-\tunlabelled\t"]),
    (["--kind", "error"], ["C3", "F4"]),
    (["--run", "/runs/bet"], ["¶1", "A5"]),
    (["--since", "2026-02-02"], ["C3", "F4", "A5", "-"]),
    (["--kind", "omission", "--run", "beta", "--since", "2026-02-01"], ["A5"]),
])
def test_misses_list(fc, misses_file, capsys, filters, expected):
    assert fc.main(["misses", "--list", *filters]) == 0
    *lines, skipped = capsys.readouterr().out.splitlines()
    assert skipped == "skipped 2 unreadable lines"
    assert (lines if not filters else [line.split("\t")[2] for line in lines]) == expected


def test_misses_top_five_runs(fc, misses_file, capsys):
    with misses_file.open("a") as out:
        for name in ("zeta", "epsilon", "delta"):
            out.write(json.dumps(dict(ts="2026-01-01", run="/runs/" + name)) + "\n")
    fc.main(["misses"])
    runs = capsys.readouterr().out.split("top runs:\n")[1].splitlines()
    assert runs == ["alpha: 2", "beta: 2", "delta: 1", "epsilon: 1", "gamma: 1", "skipped 2 unreadable lines"]


def test_misses_missing_file(fc, capsys):
    assert fc.main(["misses"]) == 0
    assert capsys.readouterr().out == "no misses recorded\n"


def test_misses_uses_claude_config_dir(fc, tmp_path, monkeypatch):
    cfg = tmp_path / "custom"
    state = cfg / "thinktank"
    state.mkdir(parents=True)
    (state / "factcheck-misses.jsonl").write_text('{"ts":"2026-01-01","run":"/runs/custom","id":"C1"}\n')
    monkeypatch.delenv("FACTCHECK_LEDGER")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    proc = subprocess.run([sys.executable, SCRIPT, "misses", "--list"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert proc.stdout == "2026-01-01\tcustom\tC1\tunlabelled\t\n"


def test_completeness_hint_is_sentence_scoped(fc, capsys):
    source = "[¶1] Only gold qualifies. Only brass is decorative. Every coin is checked."
    claims = [
        dict(para="¶1", span="ONLY   GOLD", kind="completeness"),
        dict(para="¶1", span="Notes: every coin is checked.", kind="completeness"),
    ]
    assert fc.completeness_report(source, claims) == 1
    assert capsys.readouterr().out == "COMPLETENESS? ¶1: Only brass is decorative.\n"


@pytest.mark.parametrize("marker", ["усіх", "єдині", "жодного", "повного переліку"])
def test_ukrainian_completeness_stems(fc, capsys, marker):
    sentence = f"Йдеться про {marker}."
    assert fc.completeness_report(f"[¶1] {sentence}", []) == 1
    assert capsys.readouterr().out == f"COMPLETENESS? ¶1: {sentence}\n"


@pytest.mark.parametrize("mode,expected", [
    ([], [r"odd\ud800: 1", "beta: 1"]),
    (["--list"], [r"2026-01-01" + "\tbeta\tC1\t" + r"odd\ud800" + "\t" + r"bad\ud800"]),
])
def test_misses_handles_surrogates_and_trailing_slash(fc, tmp_path, mode, expected):
    (tmp_path / "factcheck-misses.jsonl").write_text(
        json.dumps(dict(ts="2026-01-01", run="/runs/beta/", id="C1", kind="odd\ud800", problem="bad\ud800")) + "\n")
    proc = subprocess.run([sys.executable, SCRIPT, "misses", *mode], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert all(line in proc.stdout.splitlines() for line in expected)


@pytest.mark.parametrize("with_fallback", [False, True])
def test_factcheck_last_failure_keeps_log_and_is_not_classified(fc, tmp_path, monkeypatch, with_fallback):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    fc.REGISTRY["sol"] = dict(fc.REGISTRY["sol"], fallback=["fallback"] if with_fallback else [])
    fc.REGISTRY["fallback"] = dict(channel="codex", model="fallback-model", web=True)
    fake(tmp_path, "codex", """
import sys
print('ERROR: quota: ' + sys.argv[sys.argv.index('-m') + 1])
raise SystemExit(1)
""")
    classified = []
    classify = fc.headreg.failure_class
    def record(log, channel=None):
        with open(log) as f:
            classified.append((channel, f.readline().strip()))
        return classify(log, channel)
    monkeypatch.setattr(fc.headreg, "failure_class", record)
    job = dict(hs[0], job="sol-1")
    assert fc.run_head(str(run), job, 2).startswith("error")
    assert classified == ([("codex", f"ERROR: quota: {job['model']}")] if with_fallback else [])
    logs = run / "log"
    last_model = "fallback-model" if with_fallback else job["model"]
    assert f"quota: {last_model}" in (logs / "sol-1.log").read_text()
    assert sorted(p.name for p in logs.glob("sol-1.attempt*.log")) == (["sol-1.attempt1.log"] if with_fallback else [])
    data = fc.jload(run / "out/sol-1.meta.json")
    assert "answered_by" not in data
    if with_fallback:
        assert (data["requested_head"], data["requested_model"], data["fallback_reason"], data["attempts"]) == (
            "sol", job["model"], "quota", 2)


def test_factcheck_cleans_attempt_logs_only_on_rerun(fc, tmp_path):
    run, hs = run_dir(tmp_path, fc, "sol:1")
    job = dict(hs[0], job="sol-1")
    fake(tmp_path, "codex", ARGV_CODEX.format(log=str(tmp_path / "argv"), answer="answer"))
    assert fc.run_head(str(run), job, 2).startswith("ok")
    stale = run / "log/sol-1.attempt3.log"
    stale.write_text("old attempt")
    assert fc.run_head(str(run), job, 2).startswith("skip")
    assert stale.is_file()
    (run / "out/sol-1.md").unlink()
    assert fc.run_head(str(run), job, 2).startswith("ok")
    assert not stale.exists()


def test_factcheck_non_agy_brief_normalizes_newlines(fc, tmp_path):
    path = fake(tmp_path, "normalized", """
import sys
from pathlib import Path
Path(sys.argv[sys.argv.index('--out') + 1]).write_bytes(sys.stdin.buffer.read())
""")
    fc.REGISTRY["normalized"] = dict(channel="command", model="m", web=True, command=[str(path)])
    fc.HEADS["normalized"] = ("command", "m", "-")
    fc.WEB.add("normalized")
    run, hs = run_dir(tmp_path, fc, "normalized:1")
    (run / "briefs/normalized-1.md").write_bytes(b"a\r\nb\rc")
    assert fc.run_head(str(run), dict(hs[0], job="normalized-1"), 2).startswith("ok")
    assert (run / "out/normalized-1.md").read_bytes() == b"a\nb\nc"
