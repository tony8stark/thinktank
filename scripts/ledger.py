#!/usr/bin/env python3
"""Record a ThinkTank run or show head statistics from the ledger.

Usage:
  ledger.py <run-dir> [--topic T] [--agreed N] [--likely N] [--single N]
             [--single-confirmed N] [--agent-tokens head=N[,head=N]]
             [--hits head=N[,head=N]] [--solo-confirmed head=N[,head=N]]
  ledger.py --stats [--since YYYY-MM-DD] [--last N]

Recording fills in Agent-tool meta, appends one JSON line, writes
run-dir/summary.json, and prints the cost line and any degraded-panel notice.
When run-dir/findings.json exists it is checked first (an invalid file stops
the command before anything is recorded), the finding counts and per-head hits
come from it unless given as flags, and run-dir/report.json is written: the
panel, the revision from run-dir/source.json and the findings. Ledger path:
THINKTANK_LEDGER, else $CLAUDE_CONFIG_DIR/thinktank/ledger.jsonl, else
~/.claude/thinktank/ledger.jsonl.
"""
import argparse
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

import heads as head_registry

FINDING_COUNTS = ("agreed", "likely", "single", "single_confirmed")
TOKEN_FIELDS = ("prompt_tok", "completion_tok", "reasoning_tok", "cost_usd", "total_tok")
AGENT_FAMILIES = dict.fromkeys(("opus", "sonnet", "fable"), "anthropic")
REPORT_SCHEMA = 1
AGREEMENT_MINIMUM = {"agreed": 3, "likely": 2, "single": 1}
VERDICTS = ("confirmed", "refuted", "unverifiable", "needs-source")
VERDICT_LIST = "confirmed, refuted, unverifiable or needs-source"
FINDING_TEXT = ("evidence", "why", "fix", "severity", "confidence")
SOURCE_KEYS = ("repo", "commit", "branch", "dirty", "dirty_files")


def ledger_path():
    claude_dir = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return Path(os.environ.get("THINKTANK_LEDGER") or Path(claude_dir) / "thinktank/ledger.jsonl")


def head_name(job):
    return re.sub(r"-[0-9]+$", "", job)


def parse_counts(flag, value):
    counts = {}
    for item in (value or "").split(","):
        if not item:
            continue
        head, _, raw = item.partition("=")
        try:
            count = int(raw)
            if not head or "/" in head or (count < 0 and flag != "--agent-tokens"):
                raise ValueError()
        except ValueError:
            print(f"warning: skipping invalid {flag} value {item!r}", file=sys.stderr)
        else:
            counts[head] = count
    return counts


def load_heads(out, agent_tokens):
    if agent_tokens:
        out.mkdir(parents=True, exist_ok=True)
    heads = {}
    answers = {md.stem: md for md in out.glob("*.md")}
    for head in sorted(answers.keys() | agent_tokens.keys()):
        meta = out / f"{head}.meta.json"
        if not meta.exists():
            md = answers.get(head)
            text = md.read_text(encoding="utf-8", errors="replace") if md else ""
            if text.startswith("PANEL:"):
                text = text.partition("\n")[2]
            failure = "empty" if not text.strip() else "refusal" if head_registry.is_refusal(text) else None
            data = {"head": head, "channel": "agent", "model": head_name(head),
                    "status": "error" if failure else "ok", "latency_s": None,
                    "prompt_tok": None, "completion_tok": None, "reasoning_tok": None,
                    "cost_usd": None, "total_tok": agent_tokens.get(head), "chars": md.stat().st_size if md else 0}
            if failure:
                data["failure"] = failure
            meta.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for meta in sorted(out.glob("*.meta.json")):
        data = json.loads(meta.read_text(encoding="utf-8"))
        heads[data["head"]] = data
    return sorted(heads.values(), key=lambda h: h["head"])


def registry_families():
    try:
        registry = head_registry.registry()
    except (head_registry.RegistryError, OSError) as e:
        print(f"warning: could not load head registry: {e}", file=sys.stderr)
        registry = {}
    return {**{name: h["family"] for name, h in registry.items()
               if isinstance(h.get("family"), str) and h["family"].strip()}, **AGENT_FAMILIES}


def tokens_by_channel(heads):
    totals = {}
    for h in heads:
        t = totals.setdefault(h["channel"], {**dict.fromkeys((*TOKEN_FIELDS, "heads", "ok", "latency_s"), 0),
                                             "cost_usd": 0.0})
        t["heads"] += 1
        t["ok"] += h["status"] == "ok"
        for key in TOKEN_FIELDS:
            if h.get(key) is not None:
                t[key] += h[key]
        if h.get("latency_s") is not None:
            t["latency_s"] = max(t["latency_s"], h["latency_s"])
    return totals


def write_json(run, name, data):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=f".{name}.", dir=run, delete=False) as f:
            temp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(temp, run / name)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def load_source(run):
    """The revision revision.py recorded for this run, or None."""
    try:
        data = json.loads((run / "source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("commit"), str):
        return None
    return {key: data.get(key) for key in SOURCE_KEYS}


def load_findings(run, heads):
    """(findings, errors) from run/findings.json; (None, []) when there is no file."""
    try:
        raw = (run / "findings.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, []
    except (OSError, UnicodeError) as e:
        return None, [f"cannot read the file: {e}"]
    try:
        data = json.loads(raw)
    except ValueError as e:
        return None, [f"not valid JSON: {e}"]
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        return None, ['expected {"findings": [...]}']
    status = {h["head"]: h["status"] for h in heads}
    findings, errors, seen = [], [], set()
    for number, item in enumerate(data["findings"], 1):
        if not isinstance(item, dict):
            errors.append(f"finding {number}: must be an object")
            continue
        ident = item.get("id")
        valid_id = isinstance(ident, str) and bool(ident.strip())
        label = ident if valid_id and ident not in seen else f"finding {number}"
        problems = []
        if not valid_id:
            problems.append("id must be a non-empty string")
        elif ident in seen:
            problems.append(f"duplicate id {ident!r}")
        seen.add(ident if valid_id else None)
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            problems.append("title must be a non-empty string")
        agreement = item.get("agreement")
        if agreement not in AGREEMENT_MINIMUM:
            problems.append("agreement must be agreed, likely or single")
        named = item.get("heads")
        if not isinstance(named, list) or not named or not all(isinstance(h, str) and h for h in named):
            problems.append("heads must be a non-empty list of head names")
            named = None
        elif agreement in AGREEMENT_MINIMUM and len(set(named)) < AGREEMENT_MINIMUM[agreement]:
            problems.append(f"{agreement} needs at least {AGREEMENT_MINIMUM[agreement]} heads, has {len(set(named))}")
        verdict = item.get("verdict")
        if verdict is None and agreement == "single":
            problems.append(f"a single-head finding needs a verdict: {VERDICT_LIST}")
        elif verdict is not None and verdict not in VERDICTS:
            problems.append(f"verdict must be {VERDICT_LIST}")
        for head in dict.fromkeys(named or ()):
            if head not in status:
                problems.append(f"head {head!r} is not in this run")
            elif status[head] != "ok":
                problems.append(f"head {head!r} did not answer in this run")
            if named.count(head) > 1:
                problems.append(f"head {head!r} is listed twice")
        where = item.get("where")
        if where is not None and (not isinstance(where, list) or not all(isinstance(w, str) and w for w in where)):
            problems.append("where must be a list of strings")
        for key in FINDING_TEXT:
            if item.get(key) is not None and not isinstance(item[key], str):
                problems.append(f"{key} must be a string")
        errors += [f"{label}: {problem}" for problem in problems]
        if not problems:
            findings.append({"id": ident, "title": item["title"], "agreement": agreement, "heads": named,
                             "verdict": verdict, "where": where or [],
                             **{key: item.get(key) for key in FINDING_TEXT}})
    return (None, errors) if errors else (findings, [])


def finding_counts(findings):
    counts = {key: sum(f["agreement"] == key for f in findings) for key in AGREEMENT_MINIMUM}
    counts["single_confirmed"] = sum(f["agreement"] == "single" and f["verdict"] == "confirmed" for f in findings)
    counts["refuted"] = sum(f["verdict"] == "refuted" for f in findings)
    hits, solo = {}, {}
    for f in findings:
        for head in f["heads"]:
            hits[head] = hits.get(head, 0) + (f["verdict"] != "refuted")
            solo[head] = solo.get(head, 0) + (f["agreement"] == "single" and f["verdict"] == "confirmed")
    return counts, hits, solo


def print_cost(tokens):
    parts = []
    for ch, t in tokens.items():
        if ch == "agent":
            parts.append(f"{ch}: {t['ok']}/{t['heads']} heads, " +
                         (f"{t['total_tok']} total tokens (Agent tool count)" if t["total_tok"] else "tokens n/a"))
        else:
            parts.append(f"{ch}: {t['ok']}/{t['heads']} heads, {t['prompt_tok']} in / {t['completion_tok']} out "
                         f"({t['reasoning_tok']} reasoning), max latency {t['latency_s']}s"
                         + (f", ${t['cost_usd']:.3f}" if t["cost_usd"] else ""))
    print("Cost: " + "; ".join(parts))


def record(args):
    run = Path(os.path.abspath(args.run_dir))
    counts = {flag: parse_counts(flag, getattr(args, flag[2:].replace("-", "_")))
              for flag in ("--agent-tokens", "--hits", "--solo-confirmed")}
    heads = load_heads(run / "out", counts["--agent-tokens"])
    jobs = {h["head"] for h in heads}
    for flag, values in counts.items():
        for job in values:
            if job not in jobs:
                print(f"warning: skipping {flag} for unknown head {job!r}", file=sys.stderr)

    findings, errors = load_findings(run, heads)
    if errors:
        for error in errors:
            print(f"findings.json: {error}", file=sys.stderr)
        print("nothing was recorded: fix findings.json and run the command again", file=sys.stderr)
        return 2
    derived = {}
    if findings is not None:
        derived, hits, solo = finding_counts(findings)
        # A flag the caller gave wins as a whole; the file fills in only what was not given.
        if args.hits is None:
            counts["--hits"] = hits
        if args.solo_confirmed is None:
            counts["--solo-confirmed"] = solo
    for key in FINDING_COUNTS:
        if getattr(args, key) is None:
            setattr(args, key, derived.get(key, 0))
    source = load_source(run)

    families = registry_families()
    summary_heads = []
    for h in heads:
        answered_by = h.get("answered_by") if h["status"] == "ok" else None
        requested = h.get("requested_head") or head_name(h["head"])
        summary_heads.append({
            **{key: h.get(key) for key in ("head", "channel", "model", "status", "failure", "latency_s")},
            **({"resolved_model": h["resolved_model"]} if h.get("resolved_model") else {}),
            "answered_by": answered_by,
            "family": families.get(answered_by or requested),
        })
    ok_families = [h["family"] for h in summary_heads if h["status"] == "ok"]
    ok = len(ok_families)
    families_ok = sorted({family for family in ok_families if family is not None})
    by_head = {h["head"]: {"model": h["model"], "status": h["status"], "answered_by": h["answered_by"],
                          "hits": counts["--hits"].get(h["head"]),
                          "solo_confirmed": counts["--solo-confirmed"].get(h["head"])} for h in summary_heads}

    common = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": str(run), "topic": args.topic,
              "ok": ok, "error": len(heads) - ok, "families_ok": families_ok, "by_head": by_head,
              **{key: getattr(args, key) for key in FINDING_COUNTS}}
    below_minimum = ok < 3
    tokens = tokens_by_channel(heads)
    single_family = None if None in ok_families else len(families_ok) == 1
    summary = dict(common, heads=summary_heads, below_minimum=below_minimum, single_family=single_family)
    if source is not None:
        summary["source"] = source
    line = dict(common, heads=[h["head"] for h in heads], tokens=tokens)
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    run.mkdir(parents=True, exist_ok=True)
    write_json(run, "summary.json", summary)
    if findings is not None:
        write_json(run, "report.json", {
            "schema": REPORT_SCHEMA, "ts": common["ts"], "topic": args.topic, "source": source,
            "panel": {"ok": ok, "error": len(heads) - ok, "families_ok": families_ok, "single_family": single_family,
                      "below_minimum": below_minimum, "heads": summary_heads},
            "counts": {key: derived[key] for key in (*FINDING_COUNTS, "refuted")},
            "findings": findings})
    print_cost(tokens)
    if below_minimum:
        print(f"Degraded panel: {ok} live heads (minimum 3)")
    return 0


def read_ledger(path, since, last):
    lines = []
    skipped = 0
    try:
        source = path.open("rb")
    except FileNotFoundError:
        return lines, skipped
    with source:
        for raw in source:
            try:
                line = json.loads(raw)
            except (UnicodeError, ValueError):
                skipped += 1
                continue
            if not isinstance(line, dict) or not isinstance(line.get("heads"), list) or any(
                not isinstance(job, str) or not job.strip() for job in line["heads"]
            ):
                skipped += 1
                continue
            if since is not None:
                try:
                    day = datetime.fromisoformat(line.get("ts")).date().isoformat()
                except (ValueError, TypeError):
                    continue
                if day < since:
                    continue
            lines.append(line)
    return (lines[-last:] if last else []) if last is not None else lines, skipped


def print_stats(since, last):
    lines, skipped = read_ledger(ledger_path(), since, last)
    if not lines:
        print("no ledger lines")
    else:
        heads = {}
        findings = dict.fromkeys(FINDING_COUNTS, 0)
        below_minimum = 0
        known_minimum = 0
        for line in lines:
            for key in findings:
                if type(line.get(key)) is int:
                    findings[key] += line[key]
            if type(line.get("ok")) is int:
                known_minimum += 1
                below_minimum += line["ok"] < 3
            by_head = line.get("by_head")
            seen = set()
            for job in line["heads"]:
                name = head_name(job)
                row = heads.setdefault(name, dict.fromkeys(("runs", "jobs", "known", "ok", "hit_jobs", "hits", "solo"), 0))
                if name not in seen:
                    row["runs"] += 1
                    seen.add(name)
                row["jobs"] += 1
                entry = by_head.get(job) if isinstance(by_head, dict) else None
                if not isinstance(entry, dict):
                    continue
                if entry.get("status") in ("ok", "error"):
                    row["known"] += 1
                    row["ok"] += entry["status"] == "ok"
                if type(entry.get("hits")) is int:
                    row["hit_jobs"] += 1
                    row["hits"] += entry["hits"]
                if type(entry.get("solo_confirmed")) is int:
                    row["solo"] += entry["solo_confirmed"]

        header = ("Head", "Runs", "Jobs", "OK rate", "Hit jobs", "Mean hits", "Solo confirmed")
        rows = [header]
        for name, row in sorted(heads.items(), key=lambda item: (-item[1]["runs"], item[0])):
            rate = f"{row['ok']}/{row['known']}" if row["known"] else "n/a"
            mean = f"{row['hits'] / row['hit_jobs']:.2f}" if row["hit_jobs"] else "n/a"
            rows.append((name, str(row["runs"]), str(row["jobs"]), rate, str(row["hit_jobs"]), mean, str(row["solo"])))
        widths = [max(map(len, column)) for column in zip(*rows)]
        print("per requested head (a fallback answer counts for the head that was asked)")
        for name, *cells in rows:
            print("  ".join([name.ljust(widths[0]), *(cell.rjust(width) for cell, width in zip(cells, widths[1:]))]))
        print(f"Totals: runs={len(lines)} below_minimum={below_minimum} of {known_minimum} runs that record it "
              + " ".join(f"{key}={value}" for key, value in findings.items()))
    if skipped:
        print(f"skipped {skipped} unreadable lines")


def iso_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected YYYY-MM-DD")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("run_dir", nargs="?")
    parser.add_argument("--topic", nargs="?", default="", const="")
    for key in FINDING_COUNTS:
        parser.add_argument("--" + key.replace("_", "-"), nargs="?", const=0)
    for flag in ("--agent-tokens", "--hits", "--solo-confirmed"):
        parser.add_argument(flag, nargs="?" if flag == "--agent-tokens" else None, metavar="HEAD=N[,HEAD=N]")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--since", type=iso_date, metavar="YYYY-MM-DD")
    parser.add_argument("--last", type=int, metavar="N")
    legacy = {"--topic", "--agent-tokens", *("--" + key.replace("_", "-") for key in FINDING_COUNTS)}
    record_flags = legacy | {"--hits", "--solo-confirmed"}
    ignored = []
    if argv and not (argv[0] == "-h" or argv[0].startswith("--")):
        # The old positional form took the first occurrence and any following
        # token not starting with "--" as its value, even if it started with "-".
        seen, normalized = set(), []
        index = 1
        while index < len(argv):
            arg = argv[index]
            index += 1
            if arg in record_flags:
                value = None
                if index < len(argv) and not argv[index].startswith("--"):
                    value = argv[index]
                    index += 1
                if arg not in legacy or arg not in seen:
                    normalized.append(arg if value is None else f"{arg}={value}")
                    seen.add(arg)
            elif arg.split("=", 1)[0] in record_flags:
                normalized.append(arg)
            else:
                ignored.append(arg)
        argv = [*normalized, "--", argv[0]]
    args, extras = parser.parse_known_args(argv)
    if args.stats:
        if extras:
            parser.error(f"unrecognized arguments: {' '.join(extras)}")
        if args.run_dir is not None:
            parser.error("--stats does not take a run directory")
        if args.last is not None and args.last < 0:
            parser.error("--last must be non-negative")
        print_stats(args.since, args.last)
    else:
        if args.run_dir is None:
            parser.error("a run directory or --stats is required")
        if args.since is not None or args.last is not None:
            parser.error("--since and --last require --stats")
        if ignored or extras:
            print(f"warning: ignoring unrecognized arguments: {' '.join(ignored + extras)}", file=sys.stderr)
        for key in FINDING_COUNTS:
            value = getattr(args, key)
            if value is None:
                continue
            try:
                count = int(value)
            except ValueError:
                print(f"warning: invalid --{key.replace('_', '-')} value {value!r}; using 0", file=sys.stderr)
                count = 0
            setattr(args, key, count)
        return record(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
