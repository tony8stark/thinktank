# python.sh: sourced by thinktank.sh and scripts/py. Makes `python3` mean a working Python 3 on every system.
# macOS and Linux: nothing changes. Windows (Git Bash): `python3` is often the Microsoft Store stub that only prints
# an advert, so the first of python3, python, `py -3` that really runs wins; UTF-8 mode on, because the default
# there is the ANSI code page. TT_WINDOWS is non-empty on Windows. The caller sets HERE (its directory) first; TT_HOME
# is the home directory in a form Python reads on every system.
TT_WINDOWS=""; TT_HOME="$HOME"; TT_PYTHON_EXE=python3
case "$(uname -s 2>/dev/null)" in MINGW*|MSYS*|CYGWIN*) TT_WINDOWS=1 ;; esac
if [ -n "$TT_WINDOWS" ]; then
  export PYTHONUTF8=1
  # Paths handed to Python are written as C:/...: Git Bash does not reliably translate /c/... arguments for it.
  # TT_HOME is the user profile, which is what `~` means to Python there, even when HOME points elsewhere.
  TT_HOME="$(cygpath -m "${USERPROFILE:-$HOME}")"
  [ -z "${HERE:-}" ] || HERE="$(cygpath -m "$HERE")"
  TT_PYTHON=()
  for tt_candidate in python3 python "py -3"; do
    # shellcheck disable=SC2086
    if $tt_candidate -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      read -ra TT_PYTHON <<< "$tt_candidate"; break
    fi
  done
  [ ${#TT_PYTHON[@]} -gt 0 ] || { echo "FATAL: no working Python 3.9+ found (tried python3, python, py -3). Install it from python.org and reopen Claude Code." >&2; exit 2; }
  # The interpreter's own path, C:/... form: `exec` and heads.py with-timeout start a program, not a shell function.
  TT_PYTHON_EXE="$("${TT_PYTHON[@]}" -c 'import sys; print(sys.executable.replace(chr(92), "/"))' | tr -d '\r')"
  python3(){ command "$TT_PYTHON_EXE" "$@"; }
fi
