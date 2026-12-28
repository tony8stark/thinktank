# Changelog

## 1.14.0 (2026-12-28)

- Ask for "ThinkTank deep" to send one difficult decision to Claude Fable at high effort, Gemini Carbon High and Claude Opus at low effort. To let the assistant choose this panel for the hardest reviews, say "Enable ThinkTank deep for the hardest tasks." Automatic deep reviews start off. The setting is shared by Codex and Claude Code on the same computer.
- The new `gemini-carbon` head uses `gemini-4-carbon-high` through Antigravity. The deep panel checks the registry and Carbon availability, skips pins and substitutes, and never adds a GPT or OpenRouter head. Reviewers use their respective accounts and may consume usage credits. Ordinary reviews and FactCheck keep their defaults.
- The Codex adapter records the effort it requested. If the Claude CLI returns a different model for Fable, the job fails and its actual model ID and token counts remain visible.
- Live test in Codex with Claude Code 2.1.358 and Antigravity CLI 1.6.4 on macOS. Fable 5.2, Carbon High and Opus 5.6 each found both defects in a scheduling algorithm. Their fix matched an exhaustive reference on 22,621 short input lists. One example verifies the integration, not the relative quality of the models.

## 1.13.0 (2026-12-28)

- ThinkTank and FactCheck now work in local Codex sessions as well as Claude Code. Both apps use the same GitHub marketplace, registry, briefs and reports. See the README for installation, or choose your app on the English or Ukrainian landing page.
- In Codex the default review goes to Claude Opus, Claude Sonnet and Gemini. With one provider, the panel uses repeats and reports the shared model family. If neither provider is available, choose heads explicitly. The default adds no GPT or OpenRouter calls. The main Codex conversation still uses GPT, and heads you select or pin can have their own costs.
- Codex runs Claude reviewers through Claude Code with a Claude plan login. ThinkTank gives them no tools. FactCheck gives them only WebSearch and WebFetch. The runner checks the reported tool list, keeps the model ID in the report and counts cache reads and writes. Claude Code as host keeps using its Agent tool.
- FactCheck in Codex uses Claude reviewers by default. Extra GPT extraction and rehearsal require a request. In Claude Code, corrected two conflicting instructions. FactCheck no longer recommends Gemini automatically when only Antigravity is installed, and updates use `CLAUDE_CODE_EXECPATH` if the desktop app has no `claude` on PATH.
- Checked with Codex CLI 0.180.0, Claude Code 2.1.358 and Antigravity CLI 1.6.4 on macOS. Opus, Sonnet and Gemini independently found both defects in a synthetic code example. Both Claude reviewers returned usable web evidence for an example domain. The script matched three quotes directly and marked two as corroborated on a page it could not read.

## 1.12.0 (2026-12-27)

- New head `gemini-helium`: Gemini Helium (high) through the Antigravity CLI, Google's successor to Gemini 4 Hydrogen. `gemini` stays on Gemini 4 Neon and now falls back to Helium first, then Hydrogen, then 3.8 Flash. Ask for `gemini-helium` by name when you want a faster Gemini head. An agy that does not list Helium skips it, so nothing breaks there.
- The OpenRouter head `or-gemini` runs `google/gemini-helium` instead of `google/gemini-4-hydrogen`, at the same catalogue price ($1.50 / $7.50 per million tokens, a lower bound).
- The opt-in codex head `astra` runs `gpt-6.3-astra` (was `gpt-6.2-astra`). `sol` stays on `gpt-6.2-sol` and `luna` on `gpt-6-luna`: codex 0.180.0 lists no newer Sol or Luna.
- Opus 5.6 needs no change: the `opus` head is a Claude Code model name, not a fixed version. On Claude Code 2.1.358 `opus` runs `claude-opus-5-6` and `sonnet` runs `claude-sonnet-5-6` (checked with a live call each). On an older Claude Code, update it to get them.
- Checked live on a three-question reasoning brief: Helium through agy (two runs, 9 s and 11 s), Helium through OpenRouter (13 s), Hydrogen (14 s), Neon (16 s) and Astra 6.3 (8 s) each answered 3 of 3. That shows the heads work, not which one is better.
- FactCheck still does not offer the Gemini heads: on agy 1.6.4 Helium has `search_web` but no tool that opens a page, as Neon and Hydrogen before it.
- A model you set in your own `~/.config/thinktank/heads.json` is not changed by this update.

## 1.11.0 (2026-12-16)

- A run can be pinned to a git commit. `revision.py <run-dir> <repo-dir> --cat <paths>` writes `source.json` into the run directory (repository name, commit, branch, whether the working tree is dirty) and prints, for the brief, a `Revision:` line and each named file as it is in that commit, with line numbers. Reason: in an audit run by another tool, 16 of 52 findings pointed at line numbers that matched no version of the code. Heads cannot see the repository, and code pasted without line numbers leaves them to guess. The output contract of the brief template has a `where` field for `path:line`.
- A machine-readable report. When the orchestrator writes `findings.json` into the run directory (id, title, agreement, the heads that raised it, where, verdict), `ledger.py` checks it before recording anything: a head that did not answer in this run, `agreed` with fewer than 3 heads or a single-head finding without a verdict stops the command with exit 2 and nothing recorded. A valid file gives `report.json` (`schema: 1`): the pinned revision, the panel (live heads, families, `single_family`, `below_minimum`) and the findings, refuted ones included. The finding counts and per-head hits come from the file, so `--agreed`, `--likely`, `--single`, `--single-confirmed`, `--hits` and `--solo-confirmed` are no longer typed by hand for such a run; a flag that is given still wins. Without `findings.json` nothing changes.
- `summary.json` carries `source` when the run is pinned.

## 1.10.0 (2026-12-08)

- Updating by reply works for people who have only the desktop app. When `claude` is not on PATH, the skill now runs the two update commands through `"$CLAUDE_CODE_EXECPATH"`, which the app sets to its own copy of Claude Code. Checked in a desktop session: both commands ran through that path.
- FactCheck no longer offers the Gemini heads. agy 1.5.26 gives a model in print mode `search_web` but no page-reading tool (checked on Gemini 4 Neon and on Hydrogen through the `factcheck` project), so a Gemini head cannot open a source and every verdict comes back `unverifiable`. The heads still exist; the skill tells Claude to say this before running one at the user's request. ThinkTank is not affected.
- `gemini-flash` (Gemini 3.8 Flash) is described as what it now is: a head for an older agy. agy 1.5.26 no longer lists the model; the fallback chain of `gemini` skips a model agy does not offer, so nothing changes in a run.
- Checked, no change needed: the ThinkTank skill description is 1,075 characters, under the 1,536 characters Claude Code keeps per skill in its listing.

## 1.9.0 (2026-12-08)

- The reminder line is on by default. Every prompt now carries one fixed line, about 50 tokens, that says when a panel or a fact-check applies and when it does not. Reason: the 1.8.0 measurement. On four prompts that should start a panel, Opus asked for the skill in 4 of 12 runs without the line and in 10 of 12 with it, and neither model asked for a skill on any of 27 runs of prompts that should not start one. To stop it, ask Claude to "turn the thinktank reminder off", or run `heads.py reminder off`: it creates `~/.config/thinktank/reminder-off`. The switch file of 1.7 and 1.8 (`~/.config/thinktank/reminder`) is no longer read. If you registered `hooks/thinktank-check.sh` by hand before 1.7.0, remove that entry from your settings, or you get the line twice.

## 1.8.0 (2026-12-08)

- The ThinkTank skill is invoked more often without being asked, measured for the first time. A new opt-in script, `tests/evals/skill_triggers.py`, starts headless Claude Code sessions without the user's settings and records the first tool call for 15 fixed prompts: 4 that should start a panel (a diff review, an audit, an architecture choice, a conclusion from Search Console numbers), 2 that should start a fact-check, 9 that should start neither (3 of them worded like a review or a "which option" question on an excluded task). With the 1.7.0 description Opus asked for the ThinkTank skill in 0 of 16 runs of the four panel prompts, and in 4 of 8 with the reminder on. The description now leads with when to invoke the skill and states that the exclusions win. With it, 3 runs per prompt: Opus 4 of 12, Opus with the reminder on 10 of 12, Sonnet 12 of 12. FactCheck was requested in 6 of 6 runs on Opus and 5 of 6 on Sonnet. No skill was requested in any of the 27 runs of the nine other prompts, on either model. These are counts on a few fixed prompts in a bare headless session, not a rate for real work; what they support is: on Opus, switch the reminder on (`heads.py reminder on`) or call `/thinktank:thinktank` yourself. (The 1.7.0 figures counted a skill call within the first two turns; the 1.8.0 figures count the first tool call only, which is stricter.)
- A fallback fires less often for the wrong reason. `failure-class` used to search the last 4,000 bytes of a failed head's log for "quota", "rate limit", "429" or "model not found", and a log can end with the model's answer or echoed brief text. On the author's 6,810 stored logs the old rule read 175 logs of healthy heads (157 codex, 18 agy) as quota errors; had those heads failed for another reason, the job would have moved to a fallback head on a false ground. For codex, agy, OpenRouter and local heads the rule now reads only lines shaped like an error from the CLI or from the plugin itself, and the runner tells it the channel instead of guessing from the log. On that sample the 175 are gone; error-shaped text at the very end of a codex transcript can still be read as an error. codex's "Selected model is at capacity" counts as quota. OpenCode and command heads keep the old rule: their output formats are not known.
- The update notice can be answered in words: reply "update thinktank" and Claude runs the two update commands itself, the second only if the first succeeded. The commands are still in the line.
- `tests/test_skill_lint.py` binds flags to subcommands for `heads.py`, `factcheck.py`, `ledger.py` and `thinktank.sh`: a text that puts a real flag on the wrong subcommand now fails.

## 1.7.0 (2026-12-08)

- ThinkTank's Claude heads run as the plugin agent `thinktank:panel-head`, which has only Read and Write: no shell, no web. Until now they were general-purpose agents told in the prompt to use no tools, so a brief carrying hostile text (a diff, a scraped page) was held back by wording alone. If the agent type is missing (plugin updated in a running session), the skill leaves the Claude heads out for untrusted material, and otherwise falls back to the old way once and says so.
- A failed head says why. The meta of a failed runner head has `failure`: `timeout`, `quota`, `missing_model`, `refusal`, `empty`, `too_large` or `other`, and the runner prints it (`error sol-1 2s (refusal)`). A refusal is new as a class: an answer of at most 600 characters that opens with a refusal phrase makes the head a failed one, its text is kept in `log/<head>.refusal.md`, and it is not counted as an answer. A refusal never triggers a fallback. An answer of only whitespace is `empty`. `ledger.py` applies the same two checks to the Claude heads, and records a Claude head that wrote no file as failed when it is named in `--agent-tokens`.
- `ledger.py` writes `summary.json` into the run directory: every head with model, family, status and failure, `ok`, `error`, `families_ok`, `below_minimum` (fewer than 3 live heads) and `single_family` (null when a live head's family is unknown). It is the file an unattended run reads. With fewer than 3 live heads the ledger prints `Degraded panel: <n> live heads (minimum 3)` after the cost line.
- What each head contributes: `ledger.py --hits head=N,...` and `--solo-confirmed head=N,...` record per head how many findings of the report it raised and how many of its single-head findings were confirmed; `ledger.py --stats` (`--since`, `--last`) prints the totals per head over the ledger.
- Heads can say what they could not judge: the brief template ends with an optional `not_assessed` block, and the report gets a "Not assessed" section. The skill also lists what each line of the report needs before it is written (for example: "confirmed" needs both the code checked and the correct behaviour sourced).
- The reminder hook is registered by the plugin (`hooks/hooks.json`) and prints nothing until switched on: ask Claude to turn it on, or run `heads.py reminder on` (`off`, `status`). The switch is the file `~/.config/thinktank/reminder`. If you registered the script by hand, remove that entry from your settings: a copy of the old script keeps printing whatever the switch says, and an entry pointing into the plugin directory went silent with this version.
- FactCheck: when Claude has a browser tool that acts in your own signed-in browser, it can submit the dossier to the final reviewer and read the reply itself, after you say yes and name the model; otherwise the clipboard route stays. Not exercised against a live reviewer site in this release: the steps are instructions to the session, with no script behind them.
- FactCheck: quote counts add up. Per-head stats now carry `quotes` (total) and `quotes_unchecked` (quotes on pages this machine could not read), and the run totals carry `quotes_total`; before, the buckets shown per head did not sum to the head's quotes.
- `tests/test_skill_lint.py` checks names in the skill texts, README and AGENTS.md against the scripts: subcommands, flags (per script, not per subcommand), shipped heads and their model ids, agents, paths, and three limits (agy part size, OpenCode brief limit, default timeout). It catches a renamed command or a stale model id, not prose that describes behaviour wrongly.

## 1.6.0 (2026-12-08)

- Large briefs reach the Gemini head. The runner used to refuse any brief over 100,000 bytes for agy, so on big code reviews the panel lost its Gemini head (three of four Gemini failures in one week of the author's runs). agy heads now read the brief from stdin. agy 1.5.26 cuts a single message at about 191 KB and answers as if nothing happened, so a longer brief goes as several turns of at most 150,000 bytes; a 287 KB brief was read whole in a live check (the answer needed its first and its last line). An agy without `--input-format` keeps the old argument route and its limit. OpenCode heads keep the 100,000-byte limit.
- Fallback heads. A head can carry `"fallback": ["<head>", ...]` in the registry; when it fails with a quota error or its model is gone, the runner tries the next head for that job. Shipped: `gemini` falls back to `gemini-hydrogen`, then `gemini-flash`. Before this, a missing Neon stopped the whole run (exit 3) and a quota error cost the panel its Gemini head. The meta file names the model that answered (`answered_by`, `requested_model`, `fallback_reason`, `attempts`) and the report must use it. Exit 3 now means that agy offers no model of a head's chain. Timeouts, refusals and empty answers do not trigger a fallback. `heads.py fallback <name>` and `heads.py failure-class <log>` show the chain and the class of a failure.
- FactCheck: completeness claims. A claim with `"kind": "completeness"` says that a list, count or "only / all" statement in the text is complete. Heads are told to search for the member that is missing, not only to check the listed ones, and `collect` never marks such a claim auto-ok. `prep` prints `COMPLETENESS?` hints for sentences with such words and no completeness claim in their paragraph. This is the kind of miss a final reviewer kept finding in list articles: every listed item was right and one was absent.
- FactCheck: `factcheck.py misses` summarises `factcheck-misses.jsonl`, the file that collects the final reviewer's findings on claims the stage had passed: rows by kind, by month and by run, with `--list`, `--kind`, `--run` and `--since`.
- Known and not fixed here: on agy 1.5.26 a Gemini FactCheck head (opt-in) answers `unverifiable` for every claim, because agy's print mode does not give the model its page-reading tool. ThinkTank's Gemini head is not affected.

## 1.5.7 (2026-11-19)

- The `gemini` head now runs Gemini 4 Neon (high), the larger Gemini 4 model, instead of Gemini 4 Hydrogen. It is slower: on one four-head brainstorm panel Neon answered in 166 s and Hydrogen in 87 s.
- Hydrogen stays as `gemini-hydrogen` (Gemini 4 Hydrogen high). If your `agy models` lists no Neon, the runner refuses `gemini` before launching anything (exit 3) and Claude re-runs the panel with `gemini-hydrogen`, or with `gemini-flash` when there is no Hydrogen either. To keep Hydrogen as your Gemini head: `heads.py set gemini '{"model": "gemini-4-hydrogen-high"}'`.
- The head `gemini-neon` from 1.5.6 is gone: `gemini` is that head now. The OpenRouter head `or-gemini` stays on `google/gemini-4-hydrogen`; `google/gemini-4-neon` costs twice as much ($3 / $15 per million tokens, catalogue price, a lower bound).

## 1.5.6 (2026-11-19)

- New opt-in head `gemini-neon`: Gemini 4 Neon (high) through the Antigravity CLI, the larger of Google's two current Gemini 4 models. Ask for it by name ("add Neon to the panel") or pin it with `heads.py set gemini-neon '{"panel": 1}'`. It needs an `agy` whose `agy models` lists `gemini-4-neon-high` (seen on agy 1.5.12); without it the runner refuses the head before launching anything (exit 3).
- `gemini` stays on Gemini 4 Hydrogen (high), the default Gemini head. On a three-question reasoning check both answered 3 of 3; Neon high took 27 s, Hydrogen high 17 s.

## 1.5.5 (2026-11-18)

- The codex heads run the GPT-6.2 models: `sol` is `gpt-6.2-sol` (was `gpt-6.1-sol`) and the opt-in `astra` is `gpt-6.2-astra` (was `gpt-6-astra`). The OpenRouter head `or-gpt` runs `openai/gpt-6.2-sol`, at the same catalogue price as before ($2 / $10 per million tokens, a lower bound).
- `luna` stays on `gpt-6-luna`: there is no 6.2 Luna. To keep an older model, set it in your `~/.config/thinktank/heads.json`; a model you already set there is not changed by this update.

## 1.5.4 (2026-11-15)

- macOS no longer asks whether "claude" may control "Codex Computer Use" during a run. The Codex desktop app sets the `notify` hook in `~/.codex/config.toml` to its Computer Use helper, which sends Apple Events after every codex turn; started from a head, the request was attributed to Claude Code. codex heads now run with `-c 'notify=[]'`, so the hook does not fire for them. Your own codex sessions keep it.
- The plugin never used that access. If you answered the dialog before, nothing needs undoing: "Don't Allow" was safe, and "Allow" can be removed in System Settings, Privacy & Security, Automation.

## 1.5.3 (2026-11-13)

- The OpenRouter head `or-gemini` runs `google/gemini-4-hydrogen` instead of `google/gemini-3.8-flash`, so it matches the `gemini` head. It costs more per token: $1.50 / $7.50 per million against $0.825 / $4.125 (catalogue prices, a lower bound). To stay on Flash, set the model back in your `~/.config/thinktank/heads.json`.
- On a 108 KB review brief the Flash head had spent its whole output cap on reasoning (62,914 of 65,532 tokens) and returned no finding. Hydrogen answered the same brief in the contract format with 26,897 reasoning tokens, in 181 s for $0.26.

## 1.5.2 (2026-11-13)

- The `gemini` head now runs Gemini 4 Hydrogen (high), which reached the Antigravity CLI on 2026-11-12, instead of Gemini 3.8 Flash. On a three-question reasoning check it answered as correctly and sooner (18 s against 26 s).
- `gemini-flash` stays on Gemini 3.8 Flash (high). If your `agy models` lists no Hydrogen, the runner refuses `gemini` before launching anything (exit 3) and Claude re-runs the panel with `gemini-flash` instead.

## 1.5.1 (2026-10-31)

- The prices `heads.py models` prints are the cheapest OpenRouter provider's, not what a call costs: GLM 5.3 listed at $0.07 / $1.40 per million tokens answered from a $0.104 / $2.77 endpoint. The README and the skill now say so and show how to fix the route with `params.provider`, and Claude reports a catalogue price as a lower bound.

## 1.5.0 (2026-10-30)

- Ask Claude to add, change, pin or remove a model and it does the work: finds the exact id, writes the entry, makes a test call. New commands behind that: `heads.py models` (OpenRouter's live catalogue), `heads.py set` (validated write to your registry; refuses command heads) and `heads.py check-models` (your OpenRouter heads that are gone or have an expiry date).
- `"panel": N` pins a head to every ThinkTank panel, so you no longer have to name it each time.
- OpenRouter aliases such as `~z-ai/glm-latest` work as models, and the run's meta records the model that really answered as `resolved_model`.
- Failed OpenRouter and local calls log only the provider's error message. The whole error body used to go to the head's log, and OpenRouter's body carries an account id. If you shared logs from a failed OpenRouter head, that id was in them.
- A weekly check opens an issue here when a shipped OpenRouter id disappears or gets an expiry date.

## 1.4.1 (2026-10-30)

- The update notice now works in the Claude desktop app. It was switched off by `DISABLE_AUTOUPDATER=1`, which the app sets on every session and which only stops background updates. That variable no longer turns the notice off; `THINKTANK_NO_UPDATE_CHECK`, `DISABLE_UPDATES` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` do, with any non-empty value.

## 1.4.0 (2026-10-30)

- ThinkTank and FactCheck end their report with one line when a newer plugin version is out. The plugin fetches its own `plugin.json` from GitHub at most once a day, sends nothing about you or your runs, gives up after 3 seconds and never stops a run. `THINKTANK_NO_UPDATE_CHECK=1` turns it off; `DISABLE_UPDATES=1`, `DISABLE_AUTOUPDATER=1` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` do too.

## 1.3.1 (2026-10-29)

- A user head whose channel this version does not know is skipped with a warning instead of failing the whole registry. Before, one head written for a newer version (for example a `command` head read by an older copy) left the runner with no heads at all. A broken entry for a known channel still fails loudly.

## 1.3.0 (2026-10-29)

- FactCheck's Opus heads run as the plugin's own `thinktank:web-checker` agent, which has only WebSearch, WebFetch, Read and Write, instead of `general-purpose` (which can run shell commands) held back only by the prompt. Measured on a 19-claim brief against `general-purpose` Opus the same day: 15 of 19 verdicts matched the final ones in both, one unverifiable claim in both, 26 of 26 quotes verified on the page versus 21 of 21.

- OpenRouter and local heads take a `params` object merged into each request (OpenRouter provider routing, a web search engine, temperature; Ollama `options`). Keys the runner owns (model, prompt, streaming, context window, answer limit) are refused at registry load.

## 1.2.1 (2026-10-29)

- Ledgers and the FactCheck agy folder follow `CLAUDE_CONFIG_DIR` when Claude Code runs with a separate config directory (default unchanged: `~/.claude/thinktank/`; `THINKTANK_LEDGER` and `FACTCHECK_LEDGER` still win).
- Plugin icon and a marketplace description.

## 1.2.0 (2026-10-29)

- Local models: a `local` channel for Ollama (native API, context window set per request) and any OpenAI-compatible server (LM Studio and LM Studio Bionic, llama.cpp, vLLM, Jan). A head fails instead of answering from a silently truncated brief, requests to one server queue (timeouts start at admission), http stays on loopback unless a LAN IP is allowed per head. ThinkTank only; never added to a panel automatically.
- Command heads: any program you trust can be a head (protocol 1: brief on stdin, answer in `--out`, exit 3 = unavailable), from your own registry file only. `replaces` plus `status` let the skills swap it in for Agent-tool Opus heads while it is usable (`heads.py substitutes`).
- FactCheck passes the whole registry entry to the channel, so per-head settings reach it.
- agy: when agy prints its answer and then does not exit, the runners stop waiting after a grace period instead of discarding the answer at the timeout (seen once on 2026-10-29: answer after 161 s, process alive until 900 s).

## 1.1.1 (2026-10-29)

- Security: OpenCode 2.x ignores `OPENCODE_PERMISSION`, so on 2.x an OpenCode head ran with OpenCode's default tools (file writes and shell commands in its scratch directory) instead of none. OpenCode heads now detect the version: 1.x keeps `OPENCODE_PERMISSION`; 2.x gets deny-all permission rules (plus `webfetch` and `websearch` for factcheck) through `OPENCODE_CONFIG_CONTENT` on a private `--standalone` server, because the shared background service does not read per-run config. Any other version is refused. Verified live on OpenCode 2.1.4. Update if you added an OpenCode head.

## 1.1.0 (2026-10-28)

- MIT license, contribution guide, this changelog.
- Works with only Claude Code installed: the skills detect available channels and size panels from them.
- Head registry `scripts/heads.json` with user overrides in `~/.config/thinktank/heads.json`, and two new channels: OpenRouter (API key) and OpenCode (CLI).
- Safer runs: agy and OpenCode heads run in isolated directories with restricted permissions, killed runs leave no head processes behind, cited URLs are limited to public http(s) pages, stale answers are never reused.
- FactCheck: stricter quote verification for money claims, honest dossier wording, Linux support for headless Chrome and the clipboard.
- README: How it works diagrams, update instructions.

## 1.0.0 (2026-10-23)

- First public version: ThinkTank and FactCheck skills.
