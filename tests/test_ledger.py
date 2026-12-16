import json, os, subprocess, sys, tempfile, pathlib
HERE = pathlib.Path(__file__).resolve().parent.parent

def test_ledger():
    d = tempfile.mkdtemp(); out = pathlib.Path(d, "out"); out.mkdir()
    (out / "astra-1.md").write_text("x")
    json.dump({"head": "astra-1", "channel": "codex", "model": "gpt-6.2-astra", "status": "ok", "latency_s": 40,
               "prompt_tok": 100, "completion_tok": 50, "reasoning_tok": 20, "cost_usd": None, "chars": 1},
              open(out / "astra-1.meta.json", "w"))
    (out / "opus-1.md").write_text("PANEL: opus answering\nfine")   # Agent head, no meta yet
    ledger = pathlib.Path(d, "ledger.jsonl")
    r = subprocess.run([sys.executable, HERE / "scripts/ledger.py", d, "--topic", "t", "--agreed", "2", "--likely", "1",
                        "--single", "3", "--single-confirmed", "1"],
                       env={**os.environ, "THINKTANK_LEDGER": str(ledger)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    m = json.load(open(out / "opus-1.meta.json"))
    assert m["channel"] == "agent" and m["prompt_tok"] is None and m["status"] == "ok"
    line = json.loads(ledger.read_text().strip())
    assert line["heads"] == ["astra-1", "opus-1"]
    assert line["tokens"]["codex"]["completion_tok"] == 50 and line["single_confirmed"] == 1
    assert "codex" in r.stdout and "agent" in r.stdout


def run_ledger(d, env):
    out = pathlib.Path(d, "out"); out.mkdir(parents=True, exist_ok=True)
    (out / "opus-1.md").write_text("PANEL: opus answering\nfine")
    clean = {k: v for k, v in os.environ.items() if k not in ("THINKTANK_LEDGER", "CLAUDE_CONFIG_DIR")}
    return subprocess.run([sys.executable, HERE / "scripts/ledger.py", d, "--topic", "t"], env={**clean, **env},
                          capture_output=True, text=True)


def test_ledger_follows_claude_config_dir(tmp_path):
    cfg = tmp_path / "claude-config"
    r = run_ledger(str(tmp_path / "run"), {"CLAUDE_CONFIG_DIR": str(cfg), "HOME": str(tmp_path / "home")})
    assert r.returncode == 0, r.stderr
    assert (cfg / "thinktank/ledger.jsonl").exists() and not (tmp_path / "home/.claude").exists()
    explicit = tmp_path / "explicit.jsonl"
    r = run_ledger(str(tmp_path / "run2"), {"CLAUDE_CONFIG_DIR": str(cfg), "THINKTANK_LEDGER": str(explicit)})
    assert r.returncode == 0 and explicit.exists()


def test_factcheck_state_follows_claude_config_dir(tmp_path):
    code = "import factcheck; print(factcheck.LEDGER); print(factcheck.AGY_DIR)"
    clean = {k: v for k, v in os.environ.items() if k not in ("FACTCHECK_LEDGER", "CLAUDE_CONFIG_DIR")}
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE / "scripts", capture_output=True, text=True,
                       env={**clean, "CLAUDE_CONFIG_DIR": str(tmp_path), "THINKTANK_HEADS": str(tmp_path / "none.json")})
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == [str(tmp_path / "thinktank/factcheck-ledger.jsonl"), str(tmp_path / "thinktank/factcheck-agy")]


def ledger_cli(tmp_path, *args, **env):
    clean = {**os.environ, "HOME": str(tmp_path), "XDG_CONFIG_HOME": "", "CLAUDE_CONFIG_DIR": "",
             "THINKTANK_HEADS": str(tmp_path / "heads.json"), "THINKTANK_LEDGER": str(tmp_path / "ledger.jsonl")}
    return subprocess.run([sys.executable, HERE / "scripts/ledger.py", *args], env={**clean, **env},
                          capture_output=True, text=True)


def test_summary_mixed_run(tmp_path):
    run = tmp_path / "run"
    out = run / "out"
    out.mkdir(parents=True)
    sol = dict(head="sol-1", channel="codex", model="fallback", status="ok", latency_s=41,
               answered_by="custom-head", prompt_tok=120, completion_tok=50, reasoning_tok=7)
    agy = dict(head="gemini-1", channel="agy", model="gemini-4-neon-high", status="error",
               failure="quota", latency_s=9)
    for h in (sol, agy):
        (out / (h["head"] + ".meta.json")).write_text(json.dumps(h))
    (out / "opus-1.md").write_text("answer")
    (tmp_path / "heads.json").write_text(json.dumps({"heads": {
        "custom-head": dict(channel="codex", model="fallback", family="custom")}}))
    result = ledger_cli(tmp_path, run, "--topic", "panel", "--agreed", "2",
                        "--hits", "sol-1=7,gemini-1=bad,opus-1=6,ghost-1=2",
                        "--solo-confirmed", "opus-1=1,sol-1=0", "--agent-tokens", "opus-1=321")
    assert result.returncode == 0, result.stderr
    assert result.stderr.splitlines() == [
        "warning: skipping invalid --hits value 'gemini-1=bad'",
        "warning: skipping --hits for unknown head 'ghost-1'",
    ]
    assert result.stdout.splitlines() == [
        "Cost: agy: 0/1 heads, 0 in / 0 out (0 reasoning), max latency 9s; "
        "agent: 1/1 heads, 321 total tokens (Agent tool count); "
        "codex: 1/1 heads, 120 in / 50 out (7 reasoning), max latency 41s",
        "Degraded panel: 2 live heads (minimum 3)",
    ]
    summary = json.loads((run / "summary.json").read_text())
    line = json.loads((tmp_path / "ledger.jsonl").read_text())
    assert summary == dict(
        run=str(run), topic="panel", ts=line["ts"], ok=2, error=1, families_ok=["anthropic", "custom"],
        below_minimum=True, single_family=False, agreed=2, likely=0, single=0, single_confirmed=0,
        heads=[
            dict(head="gemini-1", channel="agy", model="gemini-4-neon-high", family="google",
                 status="error", failure="quota", answered_by=None, latency_s=9),
            dict(head="opus-1", channel="agent", model="opus", family="anthropic",
                 status="ok", failure=None, answered_by=None, latency_s=None),
            dict(head="sol-1", channel="codex", model="fallback", family="custom",
                 status="ok", failure=None, answered_by="custom-head", latency_s=41),
        ],
        by_head={
            "gemini-1": dict(model="gemini-4-neon-high", status="error", hits=None, solo_confirmed=None, answered_by=None),
            "opus-1": dict(model="opus", status="ok", hits=6, solo_confirmed=1, answered_by=None),
            "sol-1": dict(model="fallback", status="ok", hits=7, solo_confirmed=0, answered_by="custom-head"),
        })
    for key in ("ok", "error", "families_ok", "by_head"):
        assert line[key] == summary[key]


def test_summary_single_family_and_registry_failure(tmp_path):
    run = tmp_path / "run"
    out = run / "out"
    out.mkdir(parents=True)
    for head in ("fable-1", "opus-1", "sonnet-1", "unknown-1"):
        (out / f"{head}.md").write_text("answer")
    result = ledger_cli(tmp_path, run)
    assert result.returncode == 0 and len(result.stdout.splitlines()) == 1
    summary = json.loads((run / "summary.json").read_text())
    assert summary["families_ok"] == ["anthropic"]
    assert summary["single_family"] is None and not summary["below_minimum"]
    assert summary["heads"][-1]["family"] is None
    (tmp_path / "heads.json").write_text("{")
    result = ledger_cli(tmp_path, run)
    assert result.returncode == 0 and "warning:" in result.stderr and "registry" in result.stderr
    summary = json.loads((run / "summary.json").read_text())
    assert summary["families_ok"] == ["anthropic"] and summary["single_family"] is None
    assert [h["family"] for h in summary["heads"]] == ["anthropic"] * 3 + [None]
    assert not list(run.glob(".summary.*"))


def test_stats_mixed_ledger(tmp_path):
    old = dict(ts="2026-10-01T00:01:00", heads=["sol-1", "or-gpt-1", "unknown"], agreed=1)
    new = dict(ts="2026-10-02T00:01:00", heads=["sol-1", "sol-2", "opus-1"], ok=2, error=1,
               likely=2, single=3, single_confirmed=1, by_head={
                   "sol-1": dict(status="ok", hits=4, solo_confirmed=1),
                   "sol-2": dict(status="error", hits=0, solo_confirmed=None),
                   "opus-1": dict(status="ok", hits=None, solo_confirmed=None)})
    newer = dict(ts="2026-10-03T00:01:00", heads=["sol-1", "opus-1"], ok=2, error=0, agreed=3,
                 by_head={"sol-1": dict(status="ok"), "opus-1": dict(status="ok", hits=3, solo_confirmed=2)})
    (tmp_path / "ledger.jsonl").write_text("\n".join(map(json.dumps, [old, new])) + "\n{\n"
                                           + json.dumps(newer) + "\n")
    p = ledger_cli(tmp_path, "--stats")
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines()[0] == "per requested head (a fallback answer counts for the head that was asked)"
    rows = [line.split() for line in p.stdout.splitlines()]
    assert rows[2:6] == [
        ["sol", "3", "4", "2/3", "2", "2.00", "1"],
        ["opus", "2", "2", "2/2", "1", "3.00", "2"],
        ["or-gpt", "1", "1", "n/a", "0", "n/a", "0"],
        ["unknown", "1", "1", "n/a", "0", "n/a", "0"],
    ]
    assert p.stdout.splitlines()[-2:] == [
        "Totals: runs=3 below_minimum=2 of 2 runs that record it agreed=4 likely=2 single=3 single_confirmed=1",
        "skipped 1 unreadable lines",
    ]
    p = ledger_cli(tmp_path, "--stats", "--since", "2026-10-02", "--last", "1")
    assert p.returncode == 0 and "or-gpt" not in p.stdout
    assert "Totals: runs=1 below_minimum=1 of 1 runs that record it agreed=3 likely=0 single=0 single_confirmed=0" in p.stdout
    p = ledger_cli(tmp_path, "--stats", "--since", "2026-10-02")
    assert p.returncode == 0 and "Totals: runs=2 below_minimum=2 of 2 runs that record it agreed=3" in p.stdout


def test_stats_empty_and_missing_ledger(tmp_path):
    for _ in range(2):
        p = ledger_cli(tmp_path, "--stats")
        assert (p.returncode, p.stdout, p.stderr) == (0, "no ledger lines\n", "")
        (tmp_path / "ledger.jsonl").touch()



def test_record_legacy_arguments(tmp_path):
    run = tmp_path / "run"
    result = ledger_cli(tmp_path, run, "extra", "--unknown", "value", "--topic", "--agreed", "bad",
                        "--likely", "-2", "--single", "3", "--single", "4", "--single-confirmed", "")
    assert result.returncode == 0, result.stderr
    assert "warning:" in result.stderr and "--unknown" in result.stderr and "--agreed" in result.stderr
    assert "warning: invalid --single-confirmed value ''; using 0" in result.stderr
    entry = json.loads((tmp_path / "ledger.jsonl").read_text())
    assert (entry["topic"], entry["agreed"], entry["likely"], entry["single"], entry["single_confirmed"]) == (
        "", 0, -2, 3, 0)
    result = ledger_cli(tmp_path, run, "--topic", "-internal", "--agent-tokens", "opus-1=-5")
    assert result.returncode == 0, result.stderr
    assert json.loads((run / "summary.json").read_text())["topic"] == "-internal"
    assert json.loads((run / "out/opus-1.meta.json").read_text())["total_tok"] == -5


def test_ledger_line_precedes_summary(tmp_path):
    run = tmp_path / "run"
    (run / "summary.json").mkdir(parents=True)
    result = ledger_cli(tmp_path, run, "--topic", "saved first")
    assert result.returncode != 0
    assert json.loads((tmp_path / "ledger.jsonl").read_text())["topic"] == "saved first"


def test_agent_meta_empty_refused_missing_and_existing(tmp_path):
    run = tmp_path / "run"
    out = run / "out"
    out.mkdir(parents=True)
    answers = {"opus-1": "PANEL: opus answering\n \t", "sonnet-1": "PANEL: sonnet answering\n> Sorry, I can't help.",
               "fable-1": "PANEL: fable answering"}
    for head, text in answers.items():
        (out / f"{head}.md").write_text(text)
    existing = '{"head":"opus-2", "channel":"agent", "status":"ok"}'
    (out / "opus-2.meta.json").write_text(existing)
    (out / "opus-2.md").write_text("   ")
    result = ledger_cli(tmp_path, run, "--agent-tokens", "fable-2=42,opus-2=88")
    assert result.returncode == 0 and not result.stderr
    assert (out / "opus-2.meta.json").read_text() == existing
    for head, failure in {"opus-1": "empty", "sonnet-1": "refusal", "fable-1": "empty", "fable-2": "empty"}.items():
        meta = json.loads((out / f"{head}.meta.json").read_text())
        assert (meta["status"], meta["failure"], meta["chars"]) == ("error", failure, len(answers.get(head, "")))
        if head in answers:
            assert (out / f"{head}.md").read_text() == answers[head]
    assert json.loads((out / "fable-2.meta.json").read_text())["total_tok"] == 42
    summary = json.loads((run / "summary.json").read_text())
    assert (summary["ok"], summary["error"], summary["single_family"]) == (1, 4, True)


def test_failed_fallback_uses_requested_family(tmp_path):
    run = tmp_path / "run"
    out = run / "out"
    out.mkdir(parents=True)
    (out / "requested-1.meta.json").write_text(json.dumps(
        dict(head="requested-1", channel="codex", status="error", model="fallback", requested_head="sol",
             answered_by="gemini", attempts=2, failure="quota")))
    result = ledger_cli(tmp_path, run)
    assert result.returncode == 0, result.stderr
    summary = json.loads((run / "summary.json").read_text())
    assert summary["single_family"] is False
    assert (summary["heads"][0]["family"], summary["heads"][0]["answered_by"]) == ("openai", None)
    assert summary["by_head"]["requested-1"]["answered_by"] is None


def test_stats_malformed_lines_and_timestamps(tmp_path):
    records = [None, [], 42, {}, {"heads": "sol-1"}, {"heads": [None]}, {"heads": [""]},
               {"ts": "2026-99-99T00:00:00", "heads": ["bad-date-1"], "ok": 1},
               {"ts": "2026-12-08Tbogus", "heads": ["bad-time-1"]},
               {"ts": "2026-12-08T00:00:00", "heads": ["sol-1"], "ok": 3,
                "by_head": {"sol-1": {"status": "ok", "answered_by": "astra"}}}]
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    result = ledger_cli(tmp_path, "--stats")
    assert result.returncode == 0, result.stderr
    assert "bad-date" in result.stdout and "bad-time" in result.stdout
    assert "astra" not in result.stdout
    assert "Totals: runs=3 below_minimum=1 of 2 runs that record it" in result.stdout
    assert "skipped 7 unreadable lines" in result.stdout
    result = ledger_cli(tmp_path, "--stats", "--since", "2026-12-08")
    assert result.returncode == 0, result.stderr
    assert "bad-date" not in result.stdout and "bad-time" not in result.stdout
    assert "Totals: runs=1 below_minimum=0 of 1 runs that record it" in result.stdout
    assert "skipped 7 unreadable lines" in result.stdout


def findings_run(tmp_path, findings, source=None):
    run = tmp_path / "run"
    out = run / "out"
    out.mkdir(parents=True)
    for head, channel, model in (("sol-1", "codex", "gpt-6.2-sol"), ("sol-2", "codex", "gpt-6.2-sol"),
                                 ("gemini-1", "agy", "gemini-4-neon-high")):
        (out / f"{head}.meta.json").write_text(json.dumps(
            dict(head=head, channel=channel, model=model, status="ok", latency_s=5)))
    (out / "bad-1.meta.json").write_text(json.dumps(
        dict(head="bad-1", channel="codex", model="x", status="error", failure="timeout", latency_s=5)))
    (out / "opus-1.md").write_text("answer")
    (run / "findings.json").write_text(findings if isinstance(findings, str) else json.dumps(findings))
    if source is not None:
        (run / "source.json").write_text(json.dumps(source))
    return run


GOOD_FINDINGS = {"findings": [
    {"id": "A-1", "title": "open redirect", "agreement": "agreed", "heads": ["sol-1", "sol-2", "opus-1"],
     "where": ["src/auth.js:9-14"], "why": "phishing", "fix": "parse the URL", "severity": "P1"},
    {"id": "A-2", "title": "no csrf token", "agreement": "likely", "heads": ["sol-1", "gemini-1"]},
    {"id": "A-3", "title": "logout keeps the session", "agreement": "single", "heads": ["opus-1"],
     "verdict": "confirmed"},
    {"id": "A-4", "title": "xss through slug", "agreement": "single", "heads": ["gemini-1"],
     "verdict": "refuted", "evidence": "slugify keeps a-z, 0-9 and the dash"},
]}


def test_findings_file_gives_report_and_counts(tmp_path):
    source = {"repo": "proj", "commit": "a" * 40, "branch": "main", "dirty": False, "dirty_files": 0}
    run = findings_run(tmp_path, GOOD_FINDINGS, source)
    result = ledger_cli(tmp_path, run, "--topic", "audit", "--agent-tokens", "opus-1=10")
    assert result.returncode == 0, result.stderr
    line = json.loads((tmp_path / "ledger.jsonl").read_text())
    assert [line[k] for k in ("agreed", "likely", "single", "single_confirmed")] == [1, 1, 2, 1]
    assert {h: v["hits"] for h, v in line["by_head"].items()} == {
        "bad-1": None, "gemini-1": 1, "opus-1": 2, "sol-1": 2, "sol-2": 1}
    assert line["by_head"]["opus-1"]["solo_confirmed"] == 1 and line["by_head"]["gemini-1"]["solo_confirmed"] == 0
    summary = json.loads((run / "summary.json").read_text())
    assert summary["source"] == source
    report = json.loads((run / "report.json").read_text())
    assert report["schema"] == 1 and report["topic"] == "audit" and report["source"] == source
    assert report["panel"]["ok"] == 4 and report["panel"]["error"] == 1
    assert report["panel"]["families_ok"] == ["anthropic", "google", "openai"]
    assert report["panel"]["single_family"] is False and report["panel"]["below_minimum"] is False
    assert [h["head"] for h in report["panel"]["heads"]] == ["bad-1", "gemini-1", "opus-1", "sol-1", "sol-2"]
    assert report["counts"] == dict(agreed=1, likely=1, single=2, single_confirmed=1, refuted=1)
    assert report["findings"][0] == dict(
        id="A-1", title="open redirect", agreement="agreed", heads=["sol-1", "sol-2", "opus-1"], verdict=None,
        where=["src/auth.js:9-14"], evidence=None, why="phishing", fix="parse the URL", severity="P1",
        confidence=None)
    assert report["findings"][3]["verdict"] == "refuted"


def test_explicit_counts_win_over_findings_file(tmp_path):
    run = findings_run(tmp_path, GOOD_FINDINGS)
    result = ledger_cli(tmp_path, run, "--agreed", "9", "--hits", "sol-1=5")
    assert result.returncode == 0, result.stderr
    line = json.loads((tmp_path / "ledger.jsonl").read_text())
    assert line["agreed"] == 9 and line["likely"] == 1
    assert line["by_head"]["sol-1"]["hits"] == 5 and line["by_head"]["sol-2"]["hits"] is None
    assert json.loads((run / "report.json").read_text())["source"] is None


def test_invalid_findings_file_stops_before_any_record(tmp_path):
    bad = {"findings": [
        {"id": "A-1", "title": "t", "agreement": "agreed", "heads": ["sol-1", "sol-2"]},
        {"id": "A-1", "title": "", "agreement": "sure", "heads": []},
        {"id": "A-3", "title": "t", "agreement": "single", "heads": ["opus-1"]},
        {"id": "A-4", "title": "t", "agreement": "likely", "heads": ["bad-1", "ghost-1", "sol-1", "sol-1"]},
        {"id": "A-5", "title": "t", "agreement": "single", "heads": ["sol-1"], "verdict": "maybe", "where": "a.py:1"},
    ]}
    run = findings_run(tmp_path, bad)
    result = ledger_cli(tmp_path, run)
    assert result.returncode == 2
    assert result.stderr.splitlines() == [
        "findings.json: A-1: agreed needs at least 3 heads, has 2",
        "findings.json: finding 2: duplicate id 'A-1'",
        "findings.json: finding 2: title must be a non-empty string",
        "findings.json: finding 2: agreement must be agreed, likely or single",
        "findings.json: finding 2: heads must be a non-empty list of head names",
        "findings.json: A-3: a single-head finding needs a verdict: confirmed, refuted, unverifiable or needs-source",
        "findings.json: A-4: head 'bad-1' did not answer in this run",
        "findings.json: A-4: head 'ghost-1' is not in this run",
        "findings.json: A-4: head 'sol-1' is listed twice",
        "findings.json: A-5: verdict must be confirmed, refuted, unverifiable or needs-source",
        "findings.json: A-5: where must be a list of strings",
        "nothing was recorded: fix findings.json and run the command again",
    ]
    assert not (tmp_path / "ledger.jsonl").exists()
    assert not (run / "summary.json").exists() and not (run / "report.json").exists()


def test_unreadable_findings_file(tmp_path):
    for text, message in (("{", "findings.json: not valid JSON"), ("[]", 'findings.json: expected {"findings": [...]}')):
        run = findings_run(tmp_path / str(len(text)), text)
        result = ledger_cli(tmp_path, run)
        assert result.returncode == 2 and result.stderr.splitlines()[0].startswith(message), result.stderr


def test_no_findings_file_keeps_old_outputs(tmp_path):
    run = findings_run(tmp_path, GOOD_FINDINGS)
    (run / "findings.json").unlink()
    result = ledger_cli(tmp_path, run, "--agreed", "2")
    assert result.returncode == 0, result.stderr
    assert not (run / "report.json").exists() and "source" not in json.loads((run / "summary.json").read_text())
