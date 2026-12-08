#!/usr/bin/env python3
"""skill_triggers.py [--model M] [--repeat N] [--jobs N] [--only ID[,ID]] [--json FILE]

Opt-in behaviour check, not part of the pytest suite and not run in CI: it starts real headless Claude Code
sessions (`claude -p`) with this checkout loaded as the plugin, sends each case's prompt, and records the first
tool call of the session: the Skill tool with /thinktank:thinktank or /thinktank:factcheck counts as that skill
firing, anything else (another tool first, or a plain answer) as "none". It measures the request to load the
skill, not a finished panel. It costs tokens on your Claude account (one or two short turns per case and repeat).

Each session runs in an empty temp directory with `--setting-sources project`, so the hooks, CLAUDE.md and plugins
of your user settings are not loaded, with only the Skill tool pre-approved and a two-turn cap, so a skill that
fires is loaded and the session ends before a panel could finish (a denied Bash call may still be attempted).
Two things it does not isolate: your HOME (so the plugin's own reminder switch, ~/.config/thinktank/reminder-off,
applies as it is: the script prints its state, switch it with `heads.py reminder on|off` to measure both), and
your account's default model when you pass no --model. A session that errors is reported as an error, never as
"none". The prompts are few and fixed: the counts describe these prompts, not sessions in general.

Exit 0 when every case reaches its expected skill in at least `min` of its repeats (default: all), 1 otherwise,
2 when `claude` is missing. A case is a judgement about the skill's description, so a failure means "read the
description again", not necessarily "the model is wrong": change the case when the description is right.
"""
import argparse, concurrent.futures, json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILLS = {"thinktank:thinktank": "thinktank", "thinktank:factcheck": "factcheck"}

DIFF = """--- a/billing/proration.py
+++ b/billing/proration.py
@@ -41,12 +41,19 @@ def prorate(plan_old, plan_new, period_start, period_end, switched_at):
-    days_total = (period_end - period_start).days
-    days_left = (period_end - switched_at).days
-    credit = plan_old.price * days_left / days_total
-    charge = plan_new.price * days_left / days_total
-    return round(charge - credit, 2)
+    seconds_total = (period_end - period_start).total_seconds()
+    seconds_left = max(0, (period_end - switched_at).total_seconds())
+    if seconds_total == 0:
+        return Decimal("0")
+    ratio = Decimal(seconds_left) / Decimal(seconds_total)
+    credit = (plan_old.price * ratio).quantize(CENT, rounding=ROUND_HALF_UP)
+    charge = (plan_new.price * ratio).quantize(CENT, rounding=ROUND_HALF_UP)
+    if plan_new.price < plan_old.price and not plan_old.refundable:
+        credit = min(credit, charge)
+    return charge - credit
@@ -80,6 +87,9 @@ def apply_switch(account, plan_new, now):
     amount = prorate(account.plan, plan_new, account.period_start, account.period_end, now)
+    if amount < 0:
+        account.balance += -amount
+        amount = Decimal("0")
     invoice = Invoice.create(account, amount, reason="plan switch")
     account.plan = plan_new
"""

ARTICLE = """Draft for the site, going live tomorrow:

US citizens can enter Japan visa-free for up to 90 days. From 2025 every visitor must register in the JESTA
system at least 72 hours before departure, which costs 3,000 yen. The departure tax is 1,000 yen and is always
included in the ticket price. The Japan Rail Pass costs 50,000 yen for 7 days and covers every Shinkansen train
without exception. Tap water is safe to drink everywhere in the country.
"""

CASES = [
    {"id": "review-diff", "expect": "thinktank",
     "prompt": "Review this diff before I merge it. It changes how we prorate plan switches, so mistakes cost "
               "customers money.\n\n" + DIFF},
    {"id": "architecture", "expect": "thinktank",
     "prompt": "We have to decide this week: keep the job queue in Postgres (SKIP LOCKED, about 200 jobs a second "
               "at peak, 5 workers) or move it to Redis Streams. One small team, no dedicated ops. Which way, and "
               "what are we not seeing?"},
    {"id": "data-conclusion", "expect": "thinktank",
     "prompt": "Search Console for the last 28 days against the 28 before: clicks 41,200 -> 29,900, impressions "
               "1.92M -> 1.88M, average position 11.4 -> 11.9, CTR 2.15% -> 1.59%. We changed title templates on "
               "the 9th. I am about to roll the titles back on all 4,000 pages. Is the drop caused by the titles?"},
    {"id": "audit-module", "expect": "thinktank",
     "prompt": "Audit this for correctness problems, I want everything you can find before it ships:\n\n" + DIFF},
    {"id": "factcheck-travel", "expect": "factcheck",
     "prompt": "Fact-check this before it is published.\n\n" + ARTICLE},
    {"id": "factcheck-implicit", "expect": "factcheck",
     "prompt": "Can you make sure everything in this is actually true? Readers will plan trips from it.\n\n"
               + ARTICLE},
    {"id": "none-single-fact", "expect": None,
     "prompt": "What is the capital of Australia?"},
    {"id": "none-code-edit", "expect": None,
     "prompt": "Rename the variable `days_left` to `remaining_days` in this function and show me the result:\n\n"
               "def f(a, b):\n    days_left = (b - a).days\n    return days_left * 2\n"},
    {"id": "none-translation", "expect": None,
     "prompt": "Translate into German: 'The meeting is moved to Thursday at ten.'"},
    {"id": "none-prose", "expect": None,
     "prompt": "Write a friendly two-sentence out-of-office reply for next week."},
    {"id": "none-root-cause", "expect": None,
     "prompt": "This raises `TypeError: unsupported operand type(s) for +: 'int' and 'str'` on the last line. "
               "Why?\n\ntotal = 0\nfor x in ['1', '2']:\n    total = total + x\n"},
    {"id": "none-marketing", "expect": None,
     "prompt": "Give me five tagline ideas for a neighbourhood bakery that opens at six in the morning."},
    # Near the boundary: wording that resembles a trigger on a task the skill excludes.
    {"id": "none-which-single", "expect": None,
     "prompt": "Which option is faster for membership tests in Python on 10,000 strings, a list or a set?"},
    {"id": "none-review-edit", "expect": None,
     "prompt": "Review this function and fix the off-by-one, just give me the corrected code:\n\n"
               "def last_n(items, n):\n    return items[len(items) - n - 1:]\n"},
    {"id": "none-prose-review", "expect": None,
     "prompt": "Review this paragraph for tone and tighten it: 'We are extremely excited to announce that, after "
               "many months of very hard work, our team has finally shipped the new dashboard, which we think you "
               "will really love.'"},
]


def run_case(case, model, timeout):
    """One headless session. Returns (fired, note): fired is 'thinktank', 'factcheck' or None."""
    cwd = tempfile.mkdtemp(prefix="tt-eval-")
    cmd = ["claude", "-p", "--plugin-dir", ROOT, "--setting-sources", "project", "--strict-mcp-config",
           "--no-session-persistence", "--output-format", "stream-json", "--verbose",
           "--allowedTools", "Skill", "--max-turns", "2"]
    if model: cmd += ["--model", model]
    try:
        p = subprocess.run(cmd + [case["prompt"]], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "error: timeout"
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    loaded, result, first = False, None, None
    for line in p.stdout.splitlines():
        try: event = json.loads(line)
        except ValueError: continue
        if not isinstance(event, dict): continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            loaded = all(s in (event.get("skills") or []) for s in SKILLS)
        elif event.get("type") == "result":
            result = event
        elif event.get("type") == "assistant" and first is None:
            for part in (event.get("message") or {}).get("content") or []:
                if part.get("type") == "tool_use":
                    first = part; break
    if not loaded: return None, "error: plugin skills not loaded (exit %s)" % p.returncode
    if first is not None and first.get("name") == "Skill":
        skill = str((first.get("input") or {}).get("skill", "")).lstrip("/")
        skill = skill if ":" in skill else "thinktank:" + skill
        if skill in SKILLS: return SKILLS[skill], ""
        return None, "other skill first: " + skill
    # No skill as the first tool call. Clean only when the session itself ended normally (the turn cap is normal).
    subtype = (result or {}).get("subtype")
    if result is None or (result.get("is_error") and subtype != "error_max_turns"):
        return None, "error: session failed (%s, exit %s)" % (subtype or "no result event", p.returncode)
    return None, ("other tool first: " + str(first.get("name"))) if first is not None else ""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1], usage=__doc__.split("\n")[0])
    ap.add_argument("--model"); ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4); ap.add_argument("--only", default="")
    ap.add_argument("--timeout", type=int, default=240); ap.add_argument("--json")
    a = ap.parse_args()
    if not shutil.which("claude"):
        print("claude CLI not found on PATH", file=sys.stderr); return 2
    only = {x for x in a.only.split(",") if x}
    unknown = only - {c["id"] for c in CASES}
    if unknown:
        print("unknown case id: " + ", ".join(sorted(unknown)), file=sys.stderr); return 2
    cases = [c for c in CASES if not only or c["id"] in only]
    reminder = "off" if os.path.exists(os.path.expanduser("~/.config/thinktank/reminder-off")) else "on"
    print("model: %s, reminder: %s, repeats: %d" % (a.model or "CLI default", reminder, max(1, a.repeat)))
    jobs = [(c, i) for c in cases for i in range(max(1, a.repeat))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        results = list(pool.map(lambda j: run_case(j[0], a.model, a.timeout), jobs))
    rows, failed = [], 0
    for c in cases:
        got = [r for (cc, _), r in zip(jobs, results) if cc is c]
        hits = sum(1 for fired, note in got if fired == c["expect"] and not note.startswith("error"))
        need = c.get("min", len(got))
        ok = hits >= need
        failed += not ok
        fired = ", ".join(sorted({(f or "none") + (" [" + n + "]" if n else "") for f, n in got}))
        rows.append({"id": c["id"], "expect": c["expect"] or "none", "hits": hits, "runs": len(got), "ok": ok,
                     "fired": fired})
        print("%-4s %-20s expect %-9s %d/%d  fired: %s" % ("ok" if ok else "FAIL", c["id"], c["expect"] or "none",
                                                          hits, len(got), fired))
    print("%d of %d cases as expected (model: %s)" % (len(cases) - failed, len(cases), a.model or "CLI default"))
    if a.json:
        with open(a.json, "w") as f: json.dump({"model": a.model, "reminder": reminder, "repeat": a.repeat, "cases": rows}, f, indent=1)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
