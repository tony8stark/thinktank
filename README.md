# ThinkTank for Claude Code and Codex

Give several models the same question in separate conversations. Your main assistant compares their answers, checks individual findings and tells you where the models disagree or lacked evidence. The reviewers never see each other's drafts.

[Introduction and install prompts](https://alex-borshch.com/thinktank/) · [Українською](https://alex-borshch.com/uk/thinktank/)

- **ThinkTank** reviews code, design choices or conclusions from data. It records which heads answered, where they agreed and how many tokens they reported.
- **FactCheck** checks each claim against web sources. A script checks the quoted words on the cited pages. You get a corrected text with sources and, optionally, a dossier for another reviewer.

In Codex, try **"Use ThinkTank to review this diff with Claude and Gemini. Check any finding only one model raised."** With both CLIs available, the default reviewers are Claude Opus, Claude Sonnet and Gemini Neon. Codex prepares the brief, checks the evidence and writes the report. You still use GPT for that conversation. The default panel adds no GPT calls.

## How it works

**ThinkTank.** One brief goes to several independent heads at once. Agreement between heads is the signal; a finding only one head saw is checked by the orchestrator before it reaches the report.

```mermaid
flowchart TD
    A["Task: code review, audit, design question,<br/>or a conclusion from data"] --> C{"heads.py available:<br/>which channels does this machine have?"}
    C --> S["Your assistant picks the panel: heads and repeat counts<br/>from the available channels, mixing model families"]
    S --> B["Your assistant writes one self-contained brief:<br/>questions and material, no draft conclusions"]
    B -->|"CLI, local or<br/>OpenRouter heads, if any"| D["thinktank.sh runs them in parallel"]
    B -->|"Claude Code host only"| E["Agent tool runs them<br/>(usually Opus)"]
    D --> F["Answers collected;<br/>failed heads are left out of the counts"]
    E --> F
    F --> G["Your assistant merges the findings by meaning"]
    G --> H["3+ heads: agreed"]
    G --> I["2 heads: likely"]
    G --> J["1 head: Your assistant checks it<br/>(confirmed, refuted, unverifiable or needs a source)"]
    G --> K["Heads contradict each other:<br/>resolved by evidence, never averaged"]
    H & I & J & K --> L["report.md plus a ledger line<br/>(heads, tokens, cost)"]
```

When Claude Code hosts the panel and only its Agent tool is available, the runner is skipped: three Opus heads for reviews and data conclusions, two Opus and one Sonnet for brainstorms, two Opus for narrow questions, and the report says "single model family". With fewer than three live heads the report is labeled "degraded panel". Anything a head says needs a source is checked against a real source or marked unverified.

**FactCheck.** Every claim is checked against the web by several heads. A script then fetches each cited page and checks the quotes: exact and near-exact matches count, and a quote from a page this machine cannot read counts only when two heads bring it independently (for money claims your assistant opens such pages itself). Verdicts without such evidence do not count.

```mermaid
flowchart TD
    A["Text with factual claims"] --> B["init: number the paragraphs, record the context<br/>(audience, jurisdiction, period)"]
    B --> C["Your assistant writes claims.json:<br/>one checkable proposition per claim"]
    B -.->|"extra GPT extraction enabled"| X["extract: independent claim list<br/>from a second model"]
    X -.->|"union of both lists"| C
    C --> P["Your assistant picks the heads<br/>from the tier and the available channels"]
    P --> D["prep: one brief per head, long lists split into chunks;<br/>risky sentences no claim covers are flagged"]
    D -->|"Web-enabled runner heads"| E["run: those heads search the web in parallel"]
    D -->|"Claude Code host only"| F["Agent tool: Opus heads<br/>(WebSearch and WebFetch)"]
    E & F --> G["collect: fetch the cited pages, check every quote"]
    G -->|"every head with a checked quote says supported,<br/>at least two of them, a primary or official source<br/>(a secondary one is enough for low stakes)"| OK["auto-ok"]
    G -->|"everything else, new claims the heads found,<br/>and one auto-ok money claim as an audit"| H["Your assistant checks the evidence<br/>against the meaning and scope of the claim.<br/>a correction needs a matching primary or official quote<br/>or a stated calculation"]
    H -.->|"optional, for claims still unresolved"| R["deep round: a new run on those claims"]
    R -.-> D
    OK & H --> J["revised.md and a table of changes with sources;<br/>claims still open are marked UNRESOLVED"]
    J -.->|"the rewrite added a new fact"| Z["delta round on the new facts"]
    Z -.-> D
    J -.->|"optional"| K["packet: dossier for a final review by a stronger model<br/>(for example GPT Pro); optional GPT rehearsal"]
```

Two kinds of claim never pass on agreement alone: a money claim needs a quote that matches the page exactly, and a claim that a list is complete (all the fees, every required document) always goes to your main assistant. If fewer than two heads return a usable answer, the run is labeled "degraded" and your assistant checks every claim.

## Reading a run from another program

Every run has a directory under `~/.local/share/thinktank/runs/`. Two files in it are meant for programs, not people:

- `summary.json`: which heads ran, their model, family and status, `ok`, `error`, `families_ok`, `single_family`, `below_minimum`, and `source` when the run is pinned to a commit.
- `report.json` (`schema: 1`), written when the run has findings to act on: `source` (repository name, commit, branch, `dirty`), `panel` (the same facts as the summary), `counts`, and `findings`. Each finding has `id`, `title`, `agreement` (`agreed`: 3 or more heads, `likely`: 2, `single`: 1), `heads`, `verdict` (`confirmed`, `refuted`, `unverifiable`, `needs-source` or null; always set on a single-head finding), `where` (a list of `path:line` in the pinned commit), and the optional `evidence`, `why`, `fix`, `severity`, `confidence`. Refuted findings stay in the list with their verdict.

A tool that turns findings into tickets should read `report.json`, check `panel.single_family` and `panel.below_minimum` before trusting agreement, and take `where` as lines of `source.commit`, not of the current branch. `report.md` is for reading.

## Install

### Codex on your computer

Use the Codex CLI or a local desktop session with shell access. Install the same Git marketplace from the terminal or ask Codex to run these commands for you.

```bash
codex plugin marketplace add tony8stark/thinktank
codex plugin add thinktank@thinktank
codex plugin list -m thinktank --json
```

Look for `thinktank@thinktank` with `enabled: true`, then start a new chat. For an existing installation, use the update instructions below. You can ask "Which ThinkTank heads can I use?", "Run ThinkTank on this design" or "Use ThinkTank FactCheck on this article". Say "ThinkTank off" to silence automatic panels for this conversation and "ThinkTank on" to bring them back.

The plugin runs on your computer and needs permission to read the relevant files, write the run directory and contact the selected providers. A restricted session may require approval. You can use the skills without trusting the optional reminder hook.

### Claude Code

```
/plugin marketplace add tony8stark/thinktank
/plugin install thinktank@thinktank
```

Then ask for it in plain words ("run a thinktank review of this diff", "fact-check this article") or call `/thinktank:thinktank` and `/thinktank:factcheck` directly. The slash commands always work; plain words usually do (see below). `/thinktank:thinktank off` stops automatic panels for the rest of the session, `on` brings them back.

### Updates

**Codex.** Ask Codex to "update thinktank". It refreshes just this marketplace and reinstalls the plugin, then checks the installed version. Open a new chat.

```bash
codex plugin marketplace upgrade thinktank
codex plugin add thinktank@thinktank
codex plugin list -m thinktank --json
```

**Claude Code.**

Claude Code leaves auto-update off for third-party marketplaces like this one. Turn it on once: run `/plugin`, open the Marketplaces tab, select `thinktank`, choose Enable auto-update. New versions then arrive in the background; run `/reload-plugins` or start a new session to load them. The Claude desktop app sets `DISABLE_AUTOUPDATER=1` on its sessions, which keeps plugin auto-update off there too (Claude Code's `FORCE_AUTOUPDATE_PLUGINS=1` overrides it).

To update by hand, run in a shell:

```bash
claude plugin marketplace update thinktank
claude plugin update thinktank@thinktank
```

and restart Claude Code.

Whatever you choose, when a newer version is out ThinkTank and FactCheck add one line about it at the end of their report. You can answer it with "update thinktank": the assistant updates the copy in the app you are using.

Every version is listed on the [Releases page](https://github.com/tony8stark/thinktank/releases) and in [CHANGELOG.md](CHANGELOG.md). To hear about new ones from GitHub, use Watch, Custom, Releases on the repo page.

### When the panel starts by itself in Claude Code

The skills are meant to fire without being asked: a code review, a design question or a conclusion from data should start a panel, a text with factual claims that you are about to publish or hand to a reviewer a fact-check. How reliably that happens depends on the model running your session. `tests/evals/skill_triggers.py` measures it on 15 fixed prompts in headless sessions without your user settings, counting the first tool call. On 2026-12-08, 3 runs per prompt:

| | panel prompts (4) | fact-check prompts (2) | other prompts (9) |
|---|---|---|---|
| Sonnet, reminder off | 12 of 12 asked for the panel | 5 of 6 | 0 of 27 asked for a skill |
| Opus, reminder off | 4 of 12 | 6 of 6 | 0 of 27 |
| Opus, reminder on | 10 of 12 | 6 of 6 | 0 of 27 |

A few fixed prompts in a bare session are not your work, so read the table as a direction, not a rate. It is why the reminder below is on by default since 1.9.0.

### Reminder hook

In Codex you can review the optional reminder under Hooks. Both hosts share the on/off switch. In Claude Code the plugin registers a `UserPromptSubmit` hook (`hooks/hooks.json`) that adds one fixed line, about 50 tokens, to every prompt in every project: it reminds Claude when a panel or a fact-check applies and when it does not. It is on by default. To stop it, ask Claude to "turn the thinktank reminder off" (it runs `heads.py reminder off`, which creates the file `~/.config/thinktank/reminder-off`; `on` and `status` work the same way). The panel then starts by itself less often on Opus, as the table shows; `/thinktank:thinktank` always works. This switch is permanent and separate from `/thinktank:thinktank off`, which only silences automatic panels for one session.

If you registered the script by hand for a version before 1.7.0, remove that entry from `~/.claude/settings.json`, or you get the line twice.

## Deep reviews

For a single difficult decision, try **"ThinkTank deep, review this plan for migrating the database without downtime."** One brief goes to three reviewers in parallel.

| Reviewer | Effort | How it runs |
|---|---|---|
| Claude Fable | High | Claude Code plan login in Codex, Agent tool in Claude Code |
| Gemini Carbon | High | `gemini-carbon` (agy, gemini-4-carbon-high) |
| Claude Opus | Low | Same channel as Fable, independent answer |

That gives you three answers from two model families. The deep panel uses this fixed list. It skips pinned heads, command substitutes and fallback chains. The coordinating chat still uses tokens. Check your plan before enabling it. [Fable availability and usage credits](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan) and [Gemini Carbon access](https://antigravity.google/docs/models/) depend on the account.

To make this automatic, say **"Enable ThinkTank deep for the hardest tasks."** To stop, say **"Turn off automatic ThinkTank deep."** This setting starts off and applies to both apps on this computer. The assistant judges the decision when the skill runs. A risky migration with several interacting systems or two competing explanations that survived testing qualify. File length alone does not. Ordinary panels and FactCheck keep their defaults.

For script users, `python3 scripts/heads.py deep status` shows this preference. Use `deep on` or `deep off` to change it. Preview the fixed list with `python3 scripts/heads.py default-panel --deep`. With the Codex host selected, `bash scripts/thinktank.sh <new-run-dir> <brief.md> --deep` runs all three. Claude Code runs the two Claude agents itself. Use the same mode for retries. The runner checks the Carbon catalogue and the restricted agy project before sending the brief. If a model fails, the report names the missing reviewer. The Codex adapter rejects a different model returned in place of Fable and keeps its model ID and token counts.

## Requirements

### When Codex is the host

For the default panel you need at least one of the following on PATH. The Codex session uses the login of each local CLI.

| Available to Codex | ThinkTank reviewers | FactCheck reviewers |
|---|---|---|
| Claude Code and Antigravity | Claude Opus, Claude Sonnet, Gemini Neon | Claude only |
| Claude Code (`claude`, signed in with a Claude plan) | Claude Opus twice and Claude Sonnet | Claude only |
| Antigravity (`agy`, signed in) | Gemini Neon three times | Choose a web-enabled head explicitly |
| Neither | Choose heads explicitly | Choose web-enabled heads explicitly |

The default head `gemini` (agy, gemini-4-neon-high) requests Gemini Neon. If Antigravity does not list Neon or Neon reports a quota error, ThinkTank tries Gemini Helium first. The report names the model that answered.

**What uses your quota.** Codex does the coordination. With the default panel, Claude and Gemini use their own accounts. The main chat's usage is separate from the per-head ledger. The Claude count includes cache reads and writes. The CLI's equivalent API price is not recorded as a charge. Account limits and any extra usage settings still apply. Explicitly selected or pinned heads can use GPT, metered APIs, local servers or your own commands. Existing user overrides and pins are shared between hosts. A bare OpenRouter key never adds a paid head to the Codex defaults.

**Claude access.** Use a recent Claude Code CLI with `--safe-mode`, `--restricted` and a Claude plan login (tested with 2.1.358). The runner checks `claude auth status --json` and skips API-only logins. It passes the brief on stdin, disables session persistence and supplies no custom MCP servers. ThinkTank gets no tools. FactCheck gets WebSearch and WebFetch only. If the CLI fails or returns an unexpected tool list the head is excluded. For plan usage see [Anthropic's notes on print mode](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan).

**FactCheck in Codex.** Quick runs Sonnet twice, standard runs Opus and Sonnet, and money runs Opus twice and Sonnet. These are single-family checks. All heads check every claim, across chunks for long texts. Codex builds the claim list itself. Independent GPT extraction and dossier rehearsal are opt-in here. The tested version of the Antigravity CLI lacks a page reader in print mode, so it is excluded from the web defaults.

In registry files, keep `agent` for Claude heads. In a Codex run the scripts display `claude` for that channel.

**Host selection.** The skills set `THINKTANK_HOST=codex` in Codex. Scripts also recognize `CODEX_THREAD_ID` outside Claude Code. Set `THINKTANK_HOST=claude` for the original behavior when nesting tools. Run `python3 scripts/heads.py default-panel` with the Codex host selected to preview the base spec, or `python3 scripts/heads.py default-panel --web standard` for FactCheck. In the Codex host, the existing `agent` entries resolve to the `claude` CLI at run time without editing your registry.

### When Claude Code is the host

Claude Code works alone. The skills detect what else is installed and size the panel from it:

| installed | panel |
|-----------|-------|
| Claude Code only | Opus (and Sonnet) heads via the Agent tool, in the version your Claude Code maps those names to (Opus 5.6 on Claude Code 2.1.358); works, but one model family shares blind spots |
| + [codex CLI](https://github.com/openai/codex), signed in | codex heads (`gpt-6.2-sol`, low effort) carry the repeats, Opus adds a second family; recommended. `luna` (`gpt-6-luna`) and `astra` (`gpt-6.3-astra`) are also shipped but join only when you name them |
| + `agy` (Antigravity CLI) | adds a Gemini head: `gemini` (Gemini 4 Neon). When Neon is out of quota or your `agy models` does not list it, that job falls back to `gemini-helium` (Gemini Helium), then `gemini-hydrogen` (Gemini 4 Hydrogen), then `gemini-flash` (Gemini 3.8 Flash, on an older agy that still lists it), and the report names the model that answered |
| + `OPENROUTER_API_KEY` in the environment | OpenRouter heads (`or-gpt`, `or-gemini`, `or-deepseek`): other model families without installing their CLIs; paid per call |
| + [OpenCode](https://opencode.ai) CLI, 1.x or 2.x | any model you have set up in OpenCode, once you add a head for it (below) |
| + a local model server: [Ollama](https://ollama.com), [LM Studio](https://lmstudio.ai) (or LM Studio Bionic), llama.cpp, vLLM, Jan | local heads you add yourself (below): with the server on your own machine, private and free per call, but weaker than hosted models; ThinkTank only, never picked automatically |

### Shared requirements

The scripts need `bash`, `python3` (3.9 or newer) and `perl`, all preinstalled on macOS and most Linux distributions. For factcheck, optionally `pdftotext` (PDF quotes; `brew install poppler` or `apt install poppler-utils`) and Chrome or Chromium for JS-heavy pages (found automatically; set `THINKTANK_CHROME` to a binary to override).

Works on macOS and Linux. Windows (under Git Bash) is in testing in [pull request 2](https://github.com/tony8stark/thinktank/pull/2) and is not in a release yet.

codex heads run with `-c 'notify=[]'`, so the `notify` hook in your `~/.codex/config.toml` does not fire for them. The Codex desktop app points that hook at its Computer Use helper, which sends Apple Events; started from a head, it made macOS ask whether "claude" may control "Codex Computer Use". The plugin never needed that access: if you still see the dialog on an older version, "Don't Allow" is safe.

For the full list, detection means a CLI is on `PATH`, a key is in the environment, or (for local and command heads) you configured such a head; it does not check that you are signed in or that a local server is running. Ask your assistant "which thinktank heads are available?", or run `python3 scripts/heads.py list` from a clone of this repo.

## Adding or changing heads

The easy way is to ask your assistant in plain words: "add GLM 5.3 through OpenRouter to the panel", "always include it", "move it to 5.4", "drop Astra". It looks up the exact id, writes the entry, and makes a test call.

Your choices live in `~/.config/thinktank/heads.json` (or the file in `THINKTANK_HEADS`), which plugin updates leave alone. The defaults live in `scripts/heads.json` and change with plugin versions. An entry in your file replaces the default of that name, `null` removes one. A head whose channel this version does not know (a file written for a newer version of the plugin) is skipped with a warning; the other heads still load.

The same steps by hand, for a GLM head through OpenRouter, from the installed plugin folder under `~/.codex/plugins/cache/thinktank/thinktank/` or `~/.claude/plugins/cache/thinktank/thinktank/`:

```bash
python3 scripts/heads.py models glm
python3 scripts/heads.py set or-glm '{"channel": "openrouter", "model": "z-ai/glm-5.3", "effort": "-", "family": "zhipu", "web": true}'
```

`models` prints OpenRouter's live catalogue: id, context, USD per million tokens in and out (the cheapest provider's, see below), expiry date. `set` validates the whole file before writing and merges: `set or-glm '{"model": "z-ai/glm-5.4"}'` changes only the model, a `null` field removes that field, and `set <name> null` removes the head. Command heads are the exception: `set` refuses them, because they run programs, so add those to the file by hand.

**A new version of a model.** Replace the id when GLM 5.4 comes out, or use an OpenRouter alias such as `~z-ai/glm-latest`, which always points at the newest version. An exact id keeps a panel comparable from run to run; an alias can change without notice, so the run's meta file (`out/or-glm-1.meta.json`) records the model that really answered as `resolved_model`. `python3 scripts/heads.py check-models` lists your OpenRouter heads that are gone or have an expiry date.

**Every ordinary panel, or only when asked.** A head you add joins a ThinkTank panel when you name it ("add or-glm:1"). To have it in every ordinary panel, ask your assistant or run `set or-glm '{"panel": 1}'`: that many copies join each run, up to 3, within the panel limit of 7 heads. Deep reviews and FactCheck ignore `panel`. To use a head in FactCheck, name it there, and it needs `web: true`. Works on any channel except `agent`, including local and command heads.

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

OpenRouter and local heads take an optional `params` object that is merged into each request: into the request body for OpenRouter and OpenAI-compatible servers (for example `{"provider": {"order": ["deepinfra"]}, "temperature": 0.2}`, or `{"plugins": [{"id": "web", "engine": "native"}]}` to make factcheck use the model's own web search), into `options` for Ollama (for example `{"temperature": 0.2}`). It cannot replace the model, the prompt or streaming, nor, on local heads, the context and answer limits that the truncation check relies on.

### Fallback heads

A head can name up to three other heads to try when it fails with a quota error or its model is gone:

```
python3 scripts/heads.py set gemini '{"fallback": ["gemini-helium", "gemini-hydrogen", "gemini-flash"]}'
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

The runner calls `~/bin/my-head head --protocol 1 --mode thinktank --model opus --effort low --out <file>` with the brief on stdin, in a scratch directory, and kills it with its child processes on timeout. The program writes the answer to the `--out` file, may print `ptok ctok rtok cost` (numbers or `-`) as its last line of output, and exits 0 on success, 3 when it cannot run right now (no credit, no key), anything else on failure. With `"web": true` FactCheck calls it too, with `--mode factcheck`; then the program must give its model web search and page fetching and nothing else, because the plugin cannot sandbox your program. Add `"replaces": "opus"` and `"status": ["~/bin/my-head", "status"]` to have Claude Code use this head in place of Agent-tool Opus heads whenever `status` exits 0 (for example while a prepaid credit lasts). Codex ignores this substitution. Name the command head explicitly or pin it for ThinkTank.

## What leaves your machine

A brief or a text to check is sent to every head in the panel: to OpenAI through codex, to Google through agy, to Anthropic through the Agent tool or Claude Code CLI, to OpenRouter and the model provider it routes to, to whatever OpenCode is configured with, or to your own command heads. A local head sends it only to the server in its `base_url`. When enabled, GPT extraction also sends the text to codex and rehearsal sends the dossier to codex. Both are opt-in when Codex hosts FactCheck. The checker requests every page the heads cite, from your IP, some through headless Chrome. Do not run it on material you may not share with those providers. Runs, including briefs, answers and logs, stay on disk in `~/.local/share/thinktank/runs/` until you delete them. API keys are read from the environment, and the plugin does not write them to logs; what your own command head prints to stderr goes into its log as is.

To tell you about new versions, the plugin fetches its own `plugin.json` from GitHub at the end of a run, at most once a day. The request carries nothing about you or your runs, though GitHub sees it like any other request from your IP. Set `THINKTANK_NO_UPDATE_CHECK=1` to turn it off; `DISABLE_UPDATES=1` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` turn it off too. It gives up after 3 seconds and never stops a run.

## Layout

- `.codex-plugin/plugin.json` and `.claude-plugin/plugin.json` point to the same skills. Both hosts use `.claude-plugin/marketplace.json`.

- `skills/thinktank/` SKILL.md, brief template
- `skills/factcheck/` SKILL.md, checker and extraction briefs
- `agents/web-checker.md` the FactCheck Opus head: WebSearch, WebFetch, Read and Write only
- `agents/panel-head.md` the ThinkTank Claude head: Read and Write only
- `scripts/heads.json` head registry, `scripts/heads.py` registry loader, channel detection, the OpenRouter, OpenCode, local and command channels, and the update check
- `scripts/thinktank.sh` parallel runner (writes `out/<head>.md` + `.meta.json`; a failed head's meta says why in `failure`), `scripts/ledger.py` (ledger line, `summary.json` for the run, `report.json` when the run has a `findings.json`, `--stats` over the ledger), `scripts/revision.py` (pins a run to a git commit: `source.json`, and the reviewed files with line numbers for the brief)
- `scripts/factcheck.py` (available, setup, init, extract, prep, run, collect, packet, rehearse, pro, misses; see its docstring). `factcheck.py setup` creates a restricted agy project `factcheck` (read_url + search_web only).
- `hooks/hooks.json`, `hooks/thinktank-check.sh` the reminder line, on until switched off.
- `.claude-plugin/plugin.json` the plugin manifest (its `version` is what installed copies update on), `.claude-plugin/marketplace.json` makes this repo its own marketplace.
- `docs/en.html`, `docs/index.html` the landing page in English and Ukrainian, published at the addresses above.
- `.github/workflows/` tests on Linux and macOS, a release for every new version pushed to `main`, a weekly check that the shipped OpenRouter model ids still exist.
- `tests/evals/skill_triggers.py` opt-in check of when the skills fire: real headless `claude -p` sessions on a fixed set of prompts (costs tokens, not part of the test suite or CI).
- `tests/test_skill_lint.py` checks names in the skill texts, this README and AGENTS.md against the scripts: subcommands, flags (per subcommand where the source allows it), shipped heads and their model ids, agents, paths, three size and timeout limits. It does not check that the prose describes the behaviour correctly.

Runs go to `~/.local/share/thinktank/runs/`, ledgers to `~/.claude/thinktank/` (or `$CLAUDE_CONFIG_DIR/thinktank/` when you run Claude Code with a separate config directory; override with `THINKTANK_LEDGER`, `FACTCHECK_LEDGER`).

## Contributing and license

Pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Tests: `uv run --with pytest pytest tests/` (no network, fake CLIs); CI runs them on Linux and macOS.

MIT License, see [LICENSE](LICENSE).
