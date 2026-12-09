#!/bin/bash
# thinktank.sh <run-dir> <brief.md> [--heads "sol:3,gemini:1"] [--timeout SEC]
# Default codex head is sol (gpt-6.2-sol); astra is opt-in only.
# Launches codex, agy, opencode, openrouter, local and command heads in parallel on ONE brief. Heads come from heads.json (heads.py).
# Claude-family heads (opus, sonnet, fable) are launched by Claude via the Agent tool, not here.
# Writes out/<head>.md and out/<head>.meta.json; prints "THINKTANK DONE ok=N error=M"; exit 0 iff M=0.
# thinktank.sh --available prints the channels this machine can run, one per line (agent is always there).
# Windows: runs under Git Bash (the shell Claude Code uses there); python comes from scripts/python.sh, timeouts and
# process-tree kills from heads.py with-timeout instead of perl and process groups.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/python.sh"
HEADS_PY="$HERE/heads.py"
[ "${1:-}" = "--available" ] && exec "$TT_PYTHON_EXE" "$HEADS_PY" available
usage(){ echo 'usage: thinktank.sh <run-dir> <brief.md> [--heads SPEC] [--timeout SEC]' >&2; exit 2; }
[ $# -ge 2 ] || usage
RUN="$1"; BRIEF="$2"; shift 2
HEADS="sol:3"; TIMEOUT=900
while [ $# -gt 0 ]; do case "$1" in
  --heads) [ $# -ge 2 ] || usage; HEADS="$2"; shift 2;; --timeout) [ $# -ge 2 ] || usage; TIMEOUT="$2"; shift 2;;
  *) echo "unknown arg $1" >&2; exit 2;; esac; done

model_of(){ python3 "$HEADS_PY" model "$1"; }

# validate the spec before touching the filesystem, so a typo fails before anything is launched
[[ "$TIMEOUT" =~ ^[1-9][0-9]*$ ]] || usage
[[ "$HEADS" != *$'\n'* ]] || usage
[ -n "$HEADS" ] && [[ "$HEADS" != ,* && "$HEADS" != *, && "$HEADS" != *,,* ]] || usage
JOBS=(); NAMES=(); SEEN=","
IFS=, read -ra PARTS <<< "$HEADS"
[ ${#PARTS[@]} -gt 0 ] || usage
for p in "${PARTS[@]}"; do
  name="${p%%:*}"; n="${p#*:}"; [ "$n" = "$p" ] && n=1
  [[ "$n" =~ ^[1-9][0-9]*$ ]] || { echo "invalid count '$n'" >&2; exit 2; }
  case "$SEEN" in *",$name,"*) echo "duplicate head '$name'; use $name:2 for two copies" >&2; exit 2;; esac
  SEEN="$SEEN$name,"
  model_of "$name" >/dev/null || { echo "FATAL: unknown head '$name' (known: $(python3 "$HEADS_PY" list | cut -f1 | tr '\n' ' '))" >&2; exit 2; }
  read -r ch _ <<< "$(model_of "$name")"
  case "$ch" in codex|agy|opencode|openrouter|local|command|agent) ;; *) echo "unknown channel '$ch'" >&2; exit 2;; esac
  NAMES+=("$name")
  for ((i=1; i<=n; i++)); do JOBS+=("$name-$i"); done
done
[ ${#JOBS[@]} -gt 0 ] || usage
short_timeout(){ # <sec> cmd...: no pgid file, used before the run directory exists
  if [ -n "$TT_WINDOWS" ]; then local t="$1"; shift; THINKTANK_PGID="" python3 "$HEADS_PY" with-timeout "$t" "$@"
  else perl -e 'alarm shift; exec @ARGV' "$@"; fi
}
# Check each chain before launching anything. Exit 3 only when the catalogue rules out every candidate.
AGY_MODELS=""; NEEDS_AGY=0
candidate_offered(){
  [ "$1" != agy ] || [ -z "$AGY_MODELS" ] || grep -Fqx -- "$2" <<< "$AGY_MODELS"
}
for name in "${NAMES[@]}"; do
  chain=$(python3 "$HEADS_PY" fallback "$name") || exit 2
  first_model=""; offered_name=""; tried=""
  while read -r candidate ch model _; do
    [ -z "$first_model" ] && first_model="$model"
    tried="${tried:+$tried, }$model"
    if [ "$ch" = agy ] && [ "$NEEDS_AGY" -eq 0 ]; then
      NEEDS_AGY=1
      if AGY_MODELS="$(short_timeout 60 agy models 2>/dev/null)"; then
        AGY_MODELS="$(cut -f1 <<< "$AGY_MODELS" | tr -d '\r')"
      else
        AGY_MODELS=""
      fi
      [ -n "$AGY_MODELS" ] || echo "WARN: 'agy models' returned nothing, cannot pre-check agy models" >&2
    fi
    if [ -z "$offered_name" ] && candidate_offered "$ch" "$model"; then offered_name="$candidate"; fi
  done <<< "$chain"
  if [ -z "$offered_name" ]; then
    echo "FATAL: head '$name' has no offered model. Tried: $tried. Offered: $(echo "$AGY_MODELS" | grep -v ' ' | tr '\n' ' ')" >&2
    echo "Nothing was launched." >&2
    exit 3
  elif [ "$offered_name" != "$name" ]; then
    echo "NOTE: head '$name' model '$first_model' is not offered; trying fallback '$offered_name'." >&2
  fi
done
[ -s "$BRIEF" ] || { echo "FATAL: brief $BRIEF missing or empty" >&2; exit 2; }
if [ -e "$RUN/brief.md" ]; then
  python3 - "$RUN/brief.md" "$BRIEF" <<'PYBRIEF'
import sys
sys.exit(0 if open(sys.argv[1], "rb").read() == open(sys.argv[2], "rb").read() else 1)
PYBRIEF
  [ $? -eq 0 ] || { echo "run dir already holds a different brief; use a new run dir" >&2; exit 2; }
fi
# abs_dir: on Windows the C:/... form, which both bash and native programs (python, codex) read
abs_dir(){ if [ -n "$TT_WINDOWS" ]; then (cd "$1" && pwd -W); else (cd "$1" && pwd); fi; }
mkdir -p "$RUN/out" "$RUN/log" "$RUN/tmp"; RUN="$(abs_dir "$RUN")"
BRIEF="$(abs_dir "$(dirname "$BRIEF")")/$(basename "$BRIEF")"
[ "$BRIEF" = "$RUN/brief.md" ] || cp "$BRIEF" "$RUN/brief.md"

BRIEF_BYTES=$(python3 -c 'import os,sys; print(os.path.getsize(sys.argv[1]))' "$RUN/brief.md" | tr -d '\r')
AGY_READY=0; AGY_MESSAGE=""
if [ "$NEEDS_AGY" -eq 1 ]; then
  AGY_MESSAGE=$(python3 "$HEADS_PY" agy-project thinktank "$TT_HOME/.local/share/thinktank/agy-thinktank" 2>&1)
  [ $? -ne 0 ] || AGY_READY=1
fi

cleanup(){
  trap '' INT TERM
  local f pid; local groups=()
  for f in "$RUN"/tmp/*/pgid*; do
    [ -f "$f" ] || continue
    read -r pid < "$f"
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] || continue
    groups+=("$pid")
  done
  [ ${#groups[@]} -gt 0 ] || return 0
  if [ -n "$TT_WINDOWS" ]; then  # the files hold Windows pids of heads.py with-timeout; its job object dies with it
    for pid in "${groups[@]}"; do taskkill //T //F //PID "$pid" >/dev/null 2>&1 || :; done
    return 0
  fi
  for pid in "${groups[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || :; done
  sleep 1
  for pid in "${groups[@]}"; do kill -KILL -- "-$pid" 2>/dev/null || :; done
}
interrupted=0
trap 'interrupted=1; exit 130' INT
trap 'interrupted=1; exit 143' TERM
trap '[ "$interrupted" -eq 0 ] || cleanup' EXIT

with_timeout(){ # <sec> cmd...: record the group before allowing the child to launch.
  if [ -n "$TT_WINDOWS" ]; then python3 "$HEADS_PY" with-timeout "$@"; return; fi
  perl -e 'use POSIX qw(setpgid); my $t = shift; pipe(my $r, my $w) or die "pipe: $!";
    my $pid = fork; die "fork: $!" unless defined $pid;
    if (!$pid) { close $w; setpgid(0, 0); <$r>; close $r; exec @ARGV; exit 127 }
    close $r; setpgid($pid, $pid);
    open(my $f, ">", $ENV{THINKTANK_PGID}) or die "pgid: $!"; print $f "$pid\n"; close $f;
    print $w "go\n"; close $w;
    $SIG{ALRM} = sub { my @groups = ($pid);
      if (open(my $c, "<", $ENV{THINKTANK_PGID} . ".child")) {
        my $child = <$c>; close $c; push @groups, $child if $child =~ /^[1-9][0-9]*\s*$/;
      }
      kill "TERM", map { -$_ } @groups; sleep 1; kill "KILL", map { -$_ } @groups; exit 142 };
    alarm $t; waitpid $pid, 0; my $rc = $?; unlink $ENV{THINKTANK_PGID};
    exit($rc & 127 ? 128 + ($rc & 127) : $rc >> 8)' "$@"; }

write_meta(){ # head channel model status latency ptok ctok rtok cost resolved-model failure [requested-head requested-model answered-by fallback-reason attempts]
  python3 - "$RUN/out/$1.meta.json" "$@" <<'PY'
import sys, json, os
m, head, ch, model, status, lat, p, c, r, cost, resolved, failure = sys.argv[1:13]
out = os.path.join(os.path.dirname(m), head + ".md")
def num(x, f=int):
    try: return f(x)
    except Exception: return None
data = {"head": head, "channel": ch, "model": model, "status": status, "latency_s": int(lat),
  "prompt_tok": num(p), "completion_tok": num(c), "reasoning_tok": num(r), "cost_usd": num(cost, float),
  "chars": os.path.getsize(out) if os.path.exists(out) else 0}
if ch == "openrouter": data["resolved_model"] = resolved or None
if status == "error": data["failure"] = failure
if len(sys.argv) > 13:
    requested_head, requested_model, answered_by, reason, attempts = sys.argv[13:18]
    data.update(requested_head=requested_head, requested_model=requested_model,
                fallback_reason=reason, attempts=int(attempts))
    if status == "ok": data["answered_by"] = answered_by
json.dump(data, open(m, "w"), indent=1)
PY
}

codex_tokens(){ # <log> -> "ptok ctok rtok" from the session rollout
  local SID ROLL; SID=$(grep -m1 'session id:' "$1" | sed 's/.*session id: *//')
  [ -n "$SID" ] || { echo "  "; return; }
  ROLL=$(find "$TT_HOME/.codex/sessions" -name "*$SID.jsonl" 2>/dev/null | head -1)
  [ -n "$ROLL" ] || { echo "  "; return; }
  python3 - "$ROLL" <<'PY'
import json, sys, re
last = None
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    m = re.search(r'"total_token_usage":(\{[^}]*\})', line)
    if m: last = json.loads(m.group(1))
print(*([last.get(k, "") for k in ("input_tokens", "output_tokens", "reasoning_output_tokens")] if last else ["", "", ""]))
PY
}
codex_tokens_clean(){ codex_tokens "$1" | tr -d '\r'; }

run_head(){
  local head="$1" name="${1%-*}"
  local candidate ch model eff chain requested_model first_reason="" attempts=0
  local OUT="$RUN/out/$head.md" LOG="$RUN/log/$head.log" SCR="$RUN/tmp/$head"
  chain=$(python3 "$HEADS_PY" fallback "$name") || return 1
  read -r candidate ch requested_model eff <<< "$chain"
  [ "$ch" = "agent" ] && return 0                      # Claude heads are the Agent tool's job
  if [ -s "$OUT" ] && python3 - "$RUN/out/$head.meta.json" <<'PYDONE'
import json, sys
try:
    with open(sys.argv[1]) as f: done = json.load(f).get("status") == "ok"
except (OSError, ValueError, AttributeError): done = False
sys.exit(0 if done else 1)
PYDONE
  then echo "skip $head"; return 0; fi
  local REFUSAL="$RUN/log/$head.refusal.md"
  rm -f "$OUT" "$LOG" "$REFUSAL" "$RUN/log/$head".attempt*.log
  mkdir -p "$SCR"
  local start status p c r cost rc reason tokens budget line answer check log_reason remaining="$chain"
  local args
  start=$(date +%s)
  export THINKTANK_PGID="$SCR/pgid"
  while read -r line <&3; do   # fd 3: a head that reads stdin must not eat the rest of the chain
    read -r candidate ch model eff <<< "$line"
    attempts=$((attempts + 1)); p=""; c=""; r=""; cost=""; reason=""
    rc=1; answer="$OUT"
    rm -f "$SCR"/pgid*
    : > "$LOG"
    if [ "$ch" = agy ] && [ "$AGY_READY" -ne 1 ]; then
      echo "cannot ensure agy project thinktank: $AGY_MESSAGE" > "$LOG"; reason=other
    elif ! candidate_offered "$ch" "$model"; then
      echo "agy model not found in the live catalogue: $model" > "$LOG"; reason=missing_model
    elif [ "$ch" = opencode ] && [ "$BRIEF_BYTES" -gt 100000 ]; then
      echo "brief too large for argv: $BRIEF_BYTES bytes" > "$LOG"; reason=too_large
    elif [ "$ch" = opencode ] && [ -n "$TT_WINDOWS" ] && [ "$BRIEF_BYTES" -gt 30000 ]; then
      # a Windows command line holds 32,767 characters, and OpenCode takes the brief as an argument
      echo "brief too large for argv: $BRIEF_BYTES bytes (Windows command line limit)" > "$LOG"; reason=too_large
    else
      case "$ch" in
        codex)
          answer="$SCR/answer.md"
          rm -f "$answer"
          # notify=[]: skip the user's codex notify hook. The Codex desktop app points it at its Computer Use helper,
          # which sends Apple Events, and macOS then asks to let "claude" control "Codex Computer Use".
          ( cd "$SCR" && with_timeout "$TIMEOUT" codex exec --skip-git-repo-check -s read-only \
              -m "$model" -c model_reasoning_effort="\"$eff\"" -c 'notify=[]' -o "$answer" - < "$RUN/brief.md" > "$LOG" 2>&1 ) 3<&-
          rc=$?
          read -r p c r <<< "$(codex_tokens_clean "$LOG")" ;;
        agy|openrouter|opencode|local|command)
          budget="$TIMEOUT"
          args=(call "$candidate" "$RUN/brief.md" "$OUT" "$LOG" --timeout "$TIMEOUT" --cwd "$SCR")
          case "$ch" in
            agy) budget=$((TIMEOUT + 60)); args+=(--agy-project thinktank) ;;
            local) budget=$((TIMEOUT * 4 + 60)); args+=(--queue-timeout "$((TIMEOUT * 3))") ;;
          esac
          tokens=$(with_timeout "$budget" "$TT_PYTHON_EXE" "$HEADS_PY" "${args[@]}" 3<&-)
          rc=$?
          read -r p c r cost <<< "$tokens" ;;
        *) echo "unknown channel '$ch'" > "$LOG" ;;
      esac
      if [ "$rc" -eq 142 ]; then
        reason=timeout
      elif [ "$rc" -eq 0 ]; then
        check=empty
        if [ -f "$answer" ]; then
          check=$(python3 "$HEADS_PY" answer-check "$answer") || check=other
        fi
        case "$check" in
          ok)
            if [ "$answer" = "$OUT" ] || cp "$answer" "$OUT"; then status=ok; break; fi
            reason=other ;;
          refusal)
            mv "$answer" "$REFUSAL" || rm -f "$answer"
            reason=refusal ;;
          empty) reason=empty ;;
          *) reason=other ;;
        esac
      fi
      if [ "$reason" != refusal ]; then
        log_reason=$(python3 "$HEADS_PY" failure-class "$LOG" --channel "$ch") || log_reason=other
        case "$log_reason" in
          quota|missing_model) reason="$log_reason" ;;
          *) reason="${reason:-$log_reason}" ;;
        esac
      fi
    fi
    status=error
    rm -f "$OUT"
    [[ "$remaining" == *$'\n'* ]] || break
    case "$reason" in quota|missing_model) ;; *) break ;; esac
    [ -n "$first_reason" ] || first_reason="$reason"
    mv "$LOG" "$RUN/log/$head.attempt$attempts.log"
    remaining="${remaining#*$'\n'}"
  done 3<<< "$chain"
  rm -f "$SCR"/pgid*
  local lat=$(( $(date +%s) - start )) resolved="" suffix=""
  [ "$ch" != openrouter ] || [ "$status" != ok ] || resolved=$(python3 "$HEADS_PY" resolved-model "$LOG")
  if [ "$attempts" -gt 1 ]; then
    write_meta "$head" "$ch" "$model" "$status" "$lat" "$p" "$c" "$r" "$cost" "$resolved" "$reason" "$name" "$requested_model" "$candidate" "$first_reason" "$attempts"
    [ "$status" != ok ] || suffix=" (fallback: $candidate, $first_reason)"
  else
    write_meta "$head" "$ch" "$model" "$status" "$lat" "$p" "$c" "$r" "$cost" "$resolved" "$reason"
  fi
  [ "$status" != error ] || suffix=" ($reason)"
  echo "$status $head ${lat}s$suffix"
}

for j in "${JOBS[@]}"; do run_head "$j" & done; wait
ok=0; err=0
for j in "${JOBS[@]}"; do
  name="${j%-*}"; read -r ch _ <<< "$(model_of "$name")"; [ "$ch" = "agent" ] && continue
  if [ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["status"])' "$RUN/out/$j.meta.json" 2>/dev/null | tr -d '\r')" = "ok" ]; then ok=$((ok+1)); else err=$((err+1)); fi
done
echo "THINKTANK DONE ok=$ok error=$err"; [ $err -eq 0 ]
