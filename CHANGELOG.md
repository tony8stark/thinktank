# Changelog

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
