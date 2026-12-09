#!/usr/bin/env python3
"""Record a ThinkTank run or show head statistics from the ledger.

Usage:
  ledger.py <run-dir> [--topic T] [--agreed N] [--likely N] [--single N]
             [--single-confirmed N] [--agent-tokens head=N[,head=N]]
             [--hits head=N[,head=N]] [--solo-confirmed head=N[,head=N]]
  ledger.py --stats [--since YYYY-MM-DD] [--last N]

Recording fills in Agent-tool meta, appends one JSON line, writes
run-dir/summary.json, and prints the cost line and any degraded-panel notice. Ledger path:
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

if __name__ == "__main__" and os.name == "nt":
    # Windows, started as a script: UTF-8 mode (files and pipes otherwise use the ANSI code page, and a non-ASCII
    # brief or registry breaks) and LF line ends on stdout and stderr, which bash reads. scripts/py and thinktank.sh
    # set PYTHONUTF8 already; this covers a plain `python heads.py ...`. Before any file is read: the registry is
    # loaded at import in factcheck.py. (From Oleg's patch, which ran on Windows 11.)
    if not sys.flags.utf8_mode:
        import subprocess as _sp
        sys.exit(_sp.call([sys.executable, "-X", "utf8", os.path.abspath(__file__), *sys.argv[1:]]))
    for _stream in (sys.stdout, sys.stderr):
        try: _stream.reconfigure(newline="\n")
        except (AttributeError, ValueError): pass

import heads as head_registry

FINDING_COUNTS = ("agreed", "likely", "single", "single_confirmed")
TOKEN_FIELDS = ("prompt_tok", "completion_tok", "reasoning_tok", "cost_usd", "total_tok")
AGENT_FAMILIES = dict.fromkeys(("opus", "sonnet", "fable"), "anthropic")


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


def write_summary(run, summary):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".summary.", dir=run, delete=False) as f:
            temp = Path(f.name)
            json.dump(summary, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(temp, run / "summary.json")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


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

    families = registry_families()
    summary_heads = []
    for h in heads:
        answered_by = h.get("answered_by") if h["status"] == "ok" else None
        requested = h.get("requested_head") or head_name(h["head"])
        summary_heads.append({
            **{key: h.get(key) for key in ("head", "channel", "model", "status", "failure", "latency_s")},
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
    line = dict(common, heads=[h["head"] for h in heads], tokens=tokens)
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    run.mkdir(parents=True, exist_ok=True)
    write_summary(run, summary)
    print_cost(tokens)
    if below_minimum:
        print(f"Degraded panel: {ok} live heads (minimum 3)")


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
        parser.add_argument("--" + key.replace("_", "-"), nargs="?", default=0, const=0)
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
            try:
                count = int(value)
            except ValueError:
                print(f"warning: invalid --{key.replace('_', '-')} value {value!r}; using 0", file=sys.stderr)
                count = 0
            setattr(args, key, count)
        record(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
