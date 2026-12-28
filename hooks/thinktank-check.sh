#!/bin/bash
# UserPromptSubmit hook: one fixed reminder line on every prompt, unless the user switched it off
# (heads.py reminder off creates the file below). Bash builtins only: this runs on every prompt.
[ ! -e "$HOME/.config/thinktank/reminder-off" ] || exit 0
if [ -n "${PLUGIN_ROOT:-}" ] || { [ -n "${CODEX_THREAD_ID:-}" ] && [ -z "${CLAUDECODE:-}" ]; }; then
  echo "thinktank-check: In Codex, use ThinkTank for reviews, design choices and data conclusions, FactCheck for factual texts before publication. Follow the Codex instructions in the skill. Skip simple tasks and respect off."
  exit 0
fi
echo "thinktank-check: code review / audit / brainstorm / architecture / conclusion from data -> run /thinktank:thinktank (unless the user said off this session). Text with factual claims (tax, legal, forms, deadlines, prices, entry rules) going to publication or a final review -> /thinktank:factcheck. Single answer / code edit / prose / translation / mechanical step -> do not."
exit 0
