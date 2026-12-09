# thinktank (Claude Code plugin)

Two skills:

- `/thinktank:thinktank` fans one self-contained brief to several cheap LLM heads in parallel (codex, Gemini via agy, Opus via the Agent tool), merges findings by agreement, verifies single-head findings and reports tokens. For code reviews, audits, brainstorms, architecture questions and conclusions from data.
- `/thinktank:factcheck` checks a text claim by claim with web-enabled heads, verifies every cited quote against the live page, and writes a corrected text with sources. Optionally it also writes a dossier for a final review by a stronger model (for example GPT Pro); nothing requires one.

## How it works

**ThinkTank.** One brief goes to several independent heads at once. Agreement between heads is the signal; a finding only one head saw is checked by the orchestrator before it reaches the report.

```mermaid
flowchart TD
    A["Task: code review, audit, design question,<br/>or a conclusion from data"] --> C{"heads.py available:<br/>which channels does this machine have?"}
    C --> S["Claude picks the panel: heads and repeat counts<br/>from the available channels, mixing model families"]
    S --> B["Claude writes one self-contained brief:<br/>questions and material, no draft conclusions"]
    B -->|"codex, agy, OpenCode or<br/>OpenRouter heads, if any"| D["thinktank.sh runs them in parallel"]
    B -->|"Claude heads, if any"| E["Agent tool runs them<br/>(usually Opus)"]
    D --> F["Answers collected;<br/>failed heads are left out of the counts"]
    E --> F
    F --> G["Claude merges the findings by meaning"]
    G --> H["3+ heads: agreed"]
    G --> I["2 heads: likely"]
    G --> J["1 head: Claude checks it<br/>(confirmed, refuted, unverifiable or needs a source)"]
    G --> K["Heads contradict each other:<br/>resolved by evidence, never averaged"]
    H & I & J & K --> L["report.md plus a ledger line<br/>(heads, tokens, cost)"]
```

With only Claude available, the runner is skipped: three Opus heads for reviews and data conclusions, two Opus and one Sonnet for brainstorms, two Opus for narrow questions, and the report says "single model family". With fewer than three live heads the report is labeled "degraded panel". Anything a head says needs a source is checked against a real source or marked unverified.

**FactCheck.** Every claim is checked against the web by several heads. A script then fetches each cited page and checks the quotes: exact and near-exact matches count, and a quote from a page this machine cannot read counts only when two heads bring it independently (for money claims Claude opens such pages itself). Verdicts without such evidence do not count.

```mermaid
flowchart TD
    A["Text with factual claims"] --> B["init: number the paragraphs, record the context<br/>(audience, jurisdiction, period)"]
    B --> C["Claude writes claims.json:<br/>one checkable proposition per claim"]
    B -.->|"codex installed,<br/>standard or money tier"| X["extract: independent claim list<br/>from a second model"]
    X -.->|"union of both lists"| C
    C --> P["Claude picks the heads<br/>from the tier and the available channels"]
    P --> D["prep: one brief per head, long lists split into chunks;<br/>risky sentences no claim covers are flagged"]
    D -->|"codex, agy, OpenCode or<br/>OpenRouter heads, if any"| E["run: those heads search the web in parallel"]
    D -->|"Opus heads, if any"| F["Agent tool: Opus heads<br/>(WebSearch and WebFetch)"]
    E & F --> G["collect: fetch the cited pages, check every quote"]
    G -->|"every head with a checked quote says supported,<br/>at least two of them, a primary or official source<br/>(a secondary one is enough for low stakes)"| OK["auto-ok"]
    G -->|"everything else, new claims the heads found,<br/>and one auto-ok money claim as an audit"| H["Claude adjudicates by evidence, not votes:<br/>checks what the text means and in what scope;<br/>a correction needs a matching primary or official quote<br/>or a stated calculation"]
    H -.->|"optional, for claims still unresolved"| R["deep round: a new run on those claims"]
    R -.-> D
    OK & H --> J["revised.md and a table of changes with sources;<br/>claims still open are marked UNRESOLVED"]
    J -.->|"the rewrite added a new fact"| Z["delta round on the new facts"]
    Z -.-> D
    J -.->|"optional"| K["packet: dossier for a final review by a stronger model<br/>(for example GPT Pro); money tier with codex: rehearsed first"]
```

If fewer than two heads return a usable answer, the run is labeled "degraded" and Claude checks every claim itself.

## Install

```
/plugin marketplace add tony8stark/thinktank
/plugin install thinktank@thinktank
```

Then ask for it in plain words ("run a thinktank review of this diff", "fact-check this article") or call `/thinktank:thinktank` and `/thinktank:factcheck` directly.

### Updates

Claude Code leaves auto-update off for third-party marketplaces like this one. Turn it on once: run `/plugin`, open the Marketplaces tab, select `thinktank`, choose Enable auto-update. New versions then arrive in the background; run `/reload-plugins` or start a new session to load them. The Claude desktop app sets `DISABLE_AUTOUPDATER=1` on its sessions, which keeps plugin auto-update off there too (Claude Code's `FORCE_AUTOUPDATE_PLUGINS=1` overrides it).

To update by hand, run in a shell:

```bash
claude plugin marketplace update thinktank
claude plugin update thinktank@thinktank
```

and restart Claude Code.

Whatever you choose, when a newer version is out ThinkTank and FactCheck add one line about it at the end of their report. You can answer it with "update thinktank": Claude then runs the two update commands itself and tells you to restart.

Every version is listed on the [Releases page](https://github.com/tony8stark/thinktank/releases) and in [CHANGELOG.md](CHANGELOG.md). To hear about new ones from GitHub, use Watch, Custom, Releases on the repo page.

### When the panel starts by itself

The skills are meant to fire without being asked: a code review, a design question or a conclusion from data should start a panel, a text with factual claims a fact-check. How reliably that happens depends on the model running your session. `tests/evals/skill_triggers.py` measures it on 15 fixed prompts in headless sessions without your user settings, counting the first tool call. On 2026-12-08, 3 runs per prompt:

| | panel prompts (4) | fact-check prompts (2) | other prompts (9) |
|---|---|---|---|
| Sonnet, reminder off | 12 of 12 asked for the panel | 5 of 6 | 0 of 27 asked for a skill |
| Opus, reminder off | 4 of 12 | 6 of 6 | 0 of 27 |
| Opus, reminder on | 10 of 12 | 6 of 6 | 0 of 27 |

A few fixed prompts in a bare session are not your work, so read the table as a direction, not a rate. It is why the reminder below is on by default since 1.9.0.

### Reminder hook

The plugin registers a `UserPromptSubmit` hook (`hooks/hooks.json`) that adds one fixed line, about 50 tokens, to every prompt in every project: it reminds Claude when a panel or a fact-check applies and when it does not. It is on by default. To stop it, ask Claude to "turn the thinktank reminder off" (it runs `heads.py reminder off`, which creates the file `~/.config/thinktank/reminder-off`; `on` and `status` work the same way). The panel then starts by itself less often on Opus, as the table shows; `/thinktank:thinktank` always works.

If you registered the script by hand for a version before 1.7.0, remove that entry from `~/.claude/settings.json`, or you get the line twice.

## Requirements

Only Claude Code is required. The skills detect what else is installed and size the panel from it:

| installed | panel |
|-----------|-------|
| Claude Code only | Opus (and Sonnet) heads via the Agent tool; works, but one model family shares blind spots |
| + [codex CLI](https://github.com/openai/codex), signed in | codex heads (`gpt-6.2-sol`, low effort) carry the repeats, Opus adds a second family; recommended |
| + `agy` (Antigravity CLI) | adds a Gemini head: `gemini` (Gemini 4 Neon). When Neon is out of quota or your `agy models` does not list it, that job falls back to `gemini-hydrogen` (Gemini 4 Hydrogen), then `gemini-flash` (Gemini 3.8 Flash, on an older agy that still lists it), and the report names the model that answered |
| + `OPENROUTER_API_KEY` in the environment | OpenRouter heads (`or-gpt`, `or-gemini`, `or-deepseek`): other model families without installing their CLIs; paid per call |
| + [OpenCode](https://opencode.ai) CLI, 1.x or 2.x | any model you have set up in OpenCode, once you add a head for it (below) |
| + a local model server: [Ollama](https://ollama.com), [LM Studio](https://lmstudio.ai) (or LM Studio Bionic), llama.cpp, vLLM, Jan | local heads you add yourself (below): private and free per call, but weaker than hosted models; ThinkTank only, never picked automatically |

Also `python3` (3.9 or newer) and `perl` (preinstalled on macOS and most Linux distributions). For factcheck, optionally `pdftotext` (PDF quotes; `brew install poppler` or `apt install poppler-utils`) and Chrome or Chromium for JS-heavy pages (found automatically, on Windows also Edge; set `THINKTANK_CHROME` to a binary to override). Works on macOS and Linux; Windows is experimental, see below.

codex heads run with `-c 'notify=[]'`, so the `notify` hook in your `~/.codex/config.toml` does not fire for them. The Codex desktop app points that hook at its Computer Use helper, which sends Apple Events; started from a head, it made macOS ask whether "claude" may control "Codex Computer Use". The plugin never needed that access: if you still see the dialog on an older version, "Don't Allow" is safe.

Detection means a CLI is on `PATH` or a key is in the environment; it does not check that you are signed in. Ask Claude "which thinktank heads are available?", or run `python3 scripts/heads.py list` from a clone of this repo.

### Windows (experimental)

The scripts run on native Windows since this version. Besides the test suite on GitHub's `windows-latest` runner (fake CLIs), one person has run it on one real machine; what that run showed and what is still open is at the end of this section.

What it needs on Windows:

- [Git for Windows](https://git-scm.com/install/windows). Claude Code runs its Bash tool and plugin hooks in Git Bash, and the ThinkTank runner is a bash script. Without Git Bash the plugin does not work.
- Python 3.9 or newer from [python.org](https://www.python.org/downloads/windows/) or `winget install Python.Python.3.12`. The scripts are started through `scripts/py`, which takes the first of `python3`, `python` and `py -3` that really runs, so the Microsoft Store stub named `python3` does no harm. `perl` is not needed there.

What the tests cover on Windows: the registry and `heads.py` commands, OpenRouter, local and command heads, the runner with fake `codex`, `agy` and `opencode` programs (parallel heads, timeouts that end the whole process tree, fallbacks, failure classes), the FactCheck pipeline, the ledger, the reminder hook started as `bash <script>`, the update check.

What differs from macOS and Linux:

- A head that runs out of time is ended with its child processes through a Windows job object instead of a process group.
- Command heads: Windows has no owner and mode bits to check on `heads.json`, so the condition there is that the file sits inside your user profile (other standard users cannot write there). A `THINKTANK_HEADS` that points outside the profile gets no command heads.
- A CLI installed by npm is a `.cmd` file (`codex.cmd`), which Windows runs through `cmd.exe`. An argument with one of `& | < > ^ % !` in it cannot pass through that safely, so such a call is refused with a message; in practice that means a run folder or user name with `&` in it. A CLI installed as an `.exe` (winget, the standalone installers) has no such limit.
- OpenCode takes the brief as a command-line argument, and a Windows command line holds 32,767 characters: there the runner stops at 30,000 bytes of brief for OpenCode (100,000 elsewhere).
- `~` is your user profile: the registry is `%USERPROFILE%\.config\thinktank\heads.json`, caches are under `%USERPROFILE%\.cache\thinktank`.
- A command head's program must be something Windows can start: an `.exe`, a `.cmd`, or an interpreter followed by the script, such as `["C:\\Python312\\python.exe", "C:\\tools\\head.py"]`.
- From a clone, write `bash scripts/py heads.py list` where this README says `python3 scripts/heads.py list`.

Confirmed on a real machine (a colleague's run of commit `4309a02` of the Windows branch; Windows 11 Pro 23H2, Git Bash, Python 3.11.7 from Anaconda, codex-cli 0.155.1 installed by npm as `codex.cmd`, agy 1.5.25):

- Installing the plugin in Claude Code; the reminder hook prints its line on every prompt.
- A panel of two codex heads and one Gemini head with a Ukrainian brief: three answers, Cyrillic intact, codex token counts read from `%USERPROFILE%\.codex\sessions`, `sandbox: read-only` in the codex log.
- A 5-second timeout ends both kinds of head as `timeout` and leaves no processes. Ending the runner's process tree (`taskkill /T /F`, or `kill -TERM` from Git Bash) leaves none either.
- `scripts/py` picks a working Python when the first `python3` on PATH is the Microsoft Store stub.
- FactCheck reads PDFs with the `pdftotext` that Git for Windows ships, and renders a JS-heavy page with Chrome when `THINKTANK_CHROME` names it (the temporary profile is removed).

Still open (CI cannot show these):

1. Chrome or Edge found without `THINKTANK_CHROME`. The run above did not find Chrome; the lookup in the usual install folders was added after it and has only run in tests.
2. The agy project folder. Since that run the folder is written the way agy writes it for its own projects (`file:///c%3A/Users/...`). The panel answers either way, because the project is picked by name; whether agy ties the folder to the project has not been shown.
3. An OpenCode head with the real `opencode.exe`.
4. Esc in Claude Code during a run (the run above used `taskkill /T /F` on the runner as a stand-in).
5. A script started directly with `python` instead of `scripts/py`: the restart in UTF-8 mode was added after that run and has only run on the CI runner.

## Adding or changing heads

The easy way is to ask Claude in plain words: "add GLM 5.3 through OpenRouter to the panel", "always include it", "move it to 5.4", "drop Astra". It looks up the exact id, writes the entry, and makes a test call.

Your choices live in `~/.config/thinktank/heads.json` (or the file in `THINKTANK_HEADS`), which plugin updates leave alone. The defaults live in `scripts/heads.json` and change with plugin versions. An entry in your file replaces the default of that name, `null` removes one. A head whose channel this version does not know (a file written for a newer version of the plugin) is skipped with a warning; the other heads still load.

The same steps by hand, for a GLM head through OpenRouter, from the plugin folder (`~/.claude/plugins/cache/thinktank/thinktank/<version>/`):

```bash
python3 scripts/heads.py models glm
python3 scripts/heads.py set or-glm '{"channel": "openrouter", "model": "z-ai/glm-5.3", "effort": "-", "family": "zhipu", "web": true}'
```

`models` prints OpenRouter's live catalogue: id, context, USD per million tokens in and out (the cheapest provider's, see below), expiry date. `set` validates the whole file before writing and merges: `set or-glm '{"model": "z-ai/glm-5.4"}'` changes only the model, a `null` field removes that field, and `set <name> null` removes the head. Command heads are the exception: `set` refuses them, because they run programs, so add those to the file by hand.

**A new version of a model.** Replace the id when GLM 5.4 comes out, or use an OpenRouter alias such as `~z-ai/glm-latest`, which always points at the newest version. An exact id keeps a panel comparable from run to run; an alias can change without notice, so the run's meta file (`out/or-glm-1.meta.json`) records the model that really answered as `resolved_model`. `python3 scripts/heads.py check-models` lists your OpenRouter heads that are gone or have an expiry date.

**Every panel, or only when asked.** A head you add joins a ThinkTank panel when you name it ("add or-glm:1"). To have it in every panel, ask Claude or run `set or-glm '{"panel": 1}'`: that many copies join each run, up to 3, within the panel limit of 7 heads. FactCheck ignores `panel`; name the head there, and it needs `web: true`. Works on any channel except `agent`, including local and command heads.

**Price and provider on OpenRouter.** The prices in `models` are a lower bound. One model usually has many providers with different prices and quantizations, and [OpenRouter picks one for each request](https://openrouter.ai/docs/guides/routing/provider-selection) from price, speed and reliability, so the provider can change between runs. On 2026-10-31 GLM 5.3 was listed at $0.07 / $1.40 per million tokens, and a head with no route set answered from a $0.104 / $2.77 endpoint. `cost_usd` in the run's meta file is what a call really cost, and the head's log (`log/or-glm-1.log`) names the provider. To fix the route, set the head's `params`, which replaces any `params` it had:

```bash
python3 scripts/heads.py set or-glm '{"params": {"provider": {"sort": "price"}}}'
python3 scripts/heads.py set or-glm '{"params": {"provider": {"quantizations": ["fp8"]}}}'
python3 scripts/heads.py set or-glm '{"params": {"provider": {"order": ["z-ai"], "allow_fallbacks": false}}}'
```

The first takes the cheapest provider, the second only fp8 endpoints, the third only Z.AI, and that head fails when Z.AI is down. Each provider's slug is on the model's page at openrouter.ai.

The file by hand, with an OpenCode head and a different OpenRouter model:

```json
{
  "heads": {
    "oc-kimi": {"channel": "opencode", "model": "openrouter/moonshotai/kimi-k3", "effort": "-", "family": "moonshot", "web": true},
    "or-deepseek": {"channel": "openrouter", "model": "deepseek/deepseek-v4.1-flash", "effort": "-", "family": "deepseek", "web": true},
    "astra": null
  }
}
```

`channel` is `codex`, `agy`, `opencode`, `openrouter`, `local`, `command` or `agent`; `model` is the id that channel expects (`provider/model`; for OpenCode take it from `opencode models`, for OpenRouter from openrouter.ai/models); `family` is used to keep panels mixed; `web: true` lets factcheck use the head. OpenCode heads run with every tool denied except `websearch` and `webfetch` (factcheck): on OpenCode 1.x through `OPENCODE_PERMISSION`, on 2.x (which ignores that variable) through permission rules in `OPENCODE_CONFIG_CONTENT` on a private `--standalone` server. Other versions are refused rather than run unrestricted.

OpenRouter and local heads take an optional `params` object that is merged into each request: into the request body for OpenRouter and OpenAI-compatible servers (for example `{"provider": {"order": ["deepinfra"]}, "temperature": 0.2}`, or `{"plugins": [{"id": "web", "engine": "native"}]}` to make factcheck use the model's own web search), into `options` for Ollama (for example `{"temperature": 0.2}`). It cannot replace the model, the prompt, streaming, or the context and answer limits that the checks rely on.

### Fallback heads

A head can name up to three other heads to try when it fails with a quota error or its model is gone:

```
python3 scripts/heads.py set gemini '{"fallback": ["gemini-hydrogen", "gemini-flash"]}'
```

That is the shipped setting for `gemini`. The job keeps its name (`gemini-1`), the log of the attempt that gave way stays as `log/gemini-1.attempt1.log`, and the meta file records `requested_model`, `answered_by`, `fallback_reason` and `attempts`, so a report never files an answer under the wrong model. A timeout, a refusal or an empty answer does not trigger a fallback. The shipped registry only falls back within one channel; a fallback you add on OpenRouter costs money each time it fires. Not for Agent-tool or command heads.

Large briefs: agy heads read the brief from stdin, in parts of 150,000 bytes (agy 1.5.26 cuts a single message at about 191 KB and answers as if nothing happened), so a 300 KB review brief reaches Gemini whole. This needs an agy with `--input-format`; an older one gets the brief as an argument and refuses over 100,000 bytes. OpenCode heads still refuse briefs over 100,000 bytes.

### Local models (Ollama, LM Studio, llama.cpp, vLLM, Jan)

```json
{
  "heads": {
    "local-gemma": {"channel": "local", "backend": "ollama", "model": "gemma4:26b", "effort": "-", "family": "google"},
    "local-qwen": {"channel": "local", "backend": "openai", "base_url": "http://127.0.0.1:1234/v1", "model": "qwen3.8-30b", "effort": "-", "family": "qwen"}
  }
}
```

- `"backend": "ollama"` talks to Ollama's own API (default `http://127.0.0.1:11434`) and sets the context window on every request, sized to the brief and capped by the model's trained context (and by `context`, if you set it). This is the recommended way to use Ollama.
- `"backend": "openai"` works with any OpenAI-compatible server: LM Studio and LM Studio Bionic (`http://127.0.0.1:1234/v1`), llama.cpp `llama-server`, vLLM, Jan. A request cannot set the context window on these servers, so load the model with a large one: in LM Studio `lms load <model> --context-length 65536` (its default is 8k tokens, too small for most briefs).
- **Silent truncation.** Ollama drops the start of a prompt that does not fit the context window and still answers with HTTP 200: measured on a model loaded with a 4,096-token window, it read 2,051 tokens of a 16,031-token brief and answered wrong. So a local head fails when the server reports fewer prompt tokens than the brief must contain (a conservative lower bound from its length), or reports no count at all (`"check_context": false` accepts such a server at your own risk). This catches the known truncation; it cannot prove that a server did not drop something in the middle. The error message says how to raise the window.
- Ollama chooses its default window from GPU memory (4,096 tokens below 24 GiB, 32,768 up to 48 GiB, 262,144 above). With `"backend": "ollama"` the default does not matter, but a model that does not fit your memory at the window a long brief needs fails to load: set `context` to cap the window.
- Requests to one server run one at a time (Ollama serves one request per model by default), so `local-gemma:3` takes three times as long; a queued head's timeout starts when its turn comes. Set `"parallel": 2` if your server runs requests in parallel (`OLLAMA_NUM_PARALLEL`).
- Optional fields: `api_key_env` (the name of an environment variable holding a Bearer token, for servers with auth on), `context`, `max_output` (answer tokens, default 8192; an answer cut at this limit counts as failed), `parallel`, `check_context`, `params` (above).
- `base_url` may be https to any host, or plain http to `localhost`, `127.0.0.1` or `[::1]`. A server elsewhere on your network over plain http needs a literal private IP and `"allow_lan_http": true` (the brief then travels unencrypted).
- Local heads are for ThinkTank only: they cannot search the web, so FactCheck refuses them. The skills never add one to a panel on their own; name it ("run a thinktank with local-gemma:2 and sol:2"). A laptop-sized model is much weaker than a hosted frontier model, and a weak head dilutes a panel, so reports label local answers and do not count repeats of one local head as independent agreement.
- OpenCode 2.x also lists Ollama and LM Studio models (`opencode models`), so an `opencode` head reaches them too, but without the context window and the truncation check: prefer the `local` channel.

### Your own program (command heads)

A head can be any program you trust, for example a wrapper around an API account this plugin does not support. Command heads are accepted only from your own `~/.config/thinktank/heads.json` (or `THINKTANK_HEADS`), and only when that file is owned by you and not writable by others:

```json
"my-claude": {"channel": "command", "command": ["~/bin/my-head"], "model": "opus", "effort": "low", "family": "anthropic", "web": false}
```

The runner calls `~/bin/my-head head --protocol 1 --mode thinktank --model opus --effort low --out <file>` with the brief on stdin, in a scratch directory, and kills it with its child processes on timeout. The program writes the answer to the `--out` file, may print `ptok ctok rtok cost` (numbers or `-`) as its last line of output, and exits 0 on success, 3 when it cannot run right now (no credit, no key), anything else on failure. With `"web": true` FactCheck calls it too, with `--mode factcheck`; then the program must give its model web search and page fetching and nothing else, because the plugin cannot sandbox your program. Add `"replaces": "opus"` and `"status": ["~/bin/my-head", "status"]` to have the skills use this head in place of Agent-tool Opus heads whenever `status` exits 0 (for example while a prepaid credit lasts).

## What leaves your machine

A brief or a text to check is sent to every head in the panel: to OpenAI through codex, to Google through agy, to Anthropic through the Agent tool, to OpenRouter and the model provider it routes to, to whatever OpenCode is configured with, or to your own command heads. A local head sends it only to the server in its `base_url`. Do not run it on material you may not share with those providers. Runs, including briefs, answers and logs, stay on disk in `~/.local/share/thinktank/runs/` until you delete them. API keys are read from the environment and never written to logs.

To tell you about new versions, the plugin fetches its own `plugin.json` from GitHub at the end of a run, at most once a day. The request carries nothing about you or your runs, though GitHub sees it like any other request from your IP. Set `THINKTANK_NO_UPDATE_CHECK=1` to turn it off; `DISABLE_UPDATES=1` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` turn it off too. It gives up after 3 seconds and never stops a run.

## Layout

- `skills/thinktank/` SKILL.md, brief template
- `skills/factcheck/` SKILL.md, checker and extraction briefs
- `agents/web-checker.md` the FactCheck Opus head: WebSearch, WebFetch, Read and Write only
- `agents/panel-head.md` the ThinkTank Claude head: Read and Write only
- `scripts/heads.json` head registry, `scripts/heads.py` registry loader, channel detection, the OpenRouter, OpenCode, local and command channels, and the update check
- `scripts/thinktank.sh` parallel runner (writes `out/<head>.md` + `.meta.json`; a failed head's meta says why in `failure`), `scripts/ledger.py` (ledger line, `summary.json` for the run, `--stats` over the ledger)
- `scripts/factcheck.py` (setup, init, extract, prep, run, collect, packet, rehearse, pro, misses; see its docstring). `factcheck.py setup` creates a restricted agy project `factcheck` (read_url + search_web only).
- `hooks/hooks.json`, `hooks/thinktank-check.sh` the reminder line, on until switched off.
- `tests/evals/skill_triggers.py` opt-in check of when the skills fire: real headless `claude -p` sessions on a fixed set of prompts (costs tokens, not part of the test suite or CI).
- `tests/test_skill_lint.py` checks names in the skill texts, this README and AGENTS.md against the scripts: subcommands, flags (per subcommand where the source allows it), shipped heads and their model ids, agents, paths, three size and timeout limits. It does not check that the prose describes the behaviour correctly.

Runs go to `~/.local/share/thinktank/runs/`, ledgers to `~/.claude/thinktank/` (or `$CLAUDE_CONFIG_DIR/thinktank/` when you run Claude Code with a separate config directory; override with `THINKTANK_LEDGER`, `FACTCHECK_LEDGER`).

## Contributing and license

Pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Tests: `uv run --with pytest pytest tests/` (no network, fake CLIs); CI runs them on Linux, macOS and Windows.

MIT License, see [LICENSE](LICENSE).
