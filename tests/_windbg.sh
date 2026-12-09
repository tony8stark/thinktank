# temporary: facts about the Windows runner, removed before this branch is done
set -x
d=$(mktemp -d); mkdir -p "$d/.gemini/config/projects"; echo x > "$d/.local"
export HOME="$d"; echo "HOME=$HOME"
USERPROFILE="$(cygpath -w "$d")" python scripts/heads.py agy-project thinktank "$HOME/.local/share/thinktank/agy-thinktank"; echo rc=$?
ls -la "$d" "$d/.local"
type python3 python py
python3 --version; echo rc=$?
py -3 --version; echo rc=$?
echo "HOME default: $(env -u HOME bash -c 'echo $HOME')  USERPROFILE=$USERPROFILE"
bash scripts/py heads.py available
uname -s
