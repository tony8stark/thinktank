#!/bin/bash
# UserPromptSubmit hook: one fixed reminder line on every prompt, unless the user switched it off
# (heads.py reminder off creates the file below). Bash builtins only: this runs on every prompt.
# USERPROFILE first: on Windows (Git Bash) that is where heads.py, which writes the file, finds `~`.
[ ! -e "${USERPROFILE:-$HOME}/.config/thinktank/reminder-off" ] || exit 0
echo "thinktank-check: code review / audit / brainstorm / architecture / conclusion from data -> run /thinktank:thinktank (unless the user said off this session). Text with factual claims (tax, legal, forms, deadlines, prices, entry rules) going to publication or a final review -> /thinktank:factcheck. Single answer / code edit / prose / translation / mechanical step -> do not."
exit 0
