#!/usr/bin/env python3
"""heads.py: the head registry and the channels shared by thinktank.sh and factcheck.py.

  available                         channels this machine can run, one per line (agent is always there)
  list                              every head: name, channel, model, effort, family, web, available
  models [word ...]                 OpenRouter catalogue filtered by every word in id or name
  check-models                      missing or expiring OpenRouter heads (exit 1); catalogue failure exits 3
  set <name> <json-object-or-null>  write or remove one user registry entry
  panel                             available panel heads, name:copies in registry order
  resolved-model <log>              last resolved model in a log, or nothing; always exits 0
  model <name>                      "channel model effort" for one head (exit 1 if unknown), used by thinktank.sh
  fallback <name>                   print the primary and its fallbacks as "name channel model effort"
  failure-class <log> [--channel CH] classify the log tail as timeout, too_large, empty, quota, missing_model or other
  answer-check <answer-file>         print ok, empty or refusal; exit 0
  reminder on|off|status             control the prompt reminder switch
  call <name> <brief> <out> <log> [--timeout S] [--web] [--effort E] [--cwd DIR] [--queue-timeout S] [--agy-project NAME]
                                    run one agy, openrouter, opencode, local or command head; prints "ptok ctok rtok cost"
  substitutes                       available command replacements: replaced name, head name
  agy-run --timeout S --log FILE --cwd DIR -- command...
                                    run agy with a post-answer hang guard
  agy-project <name> <folder> [--grant G ...]
                                    create or repair an agy project with exactly these grants
  with-timeout <seconds> command... run a command, end its whole process tree after the time (exit 142); thinktank.sh on Windows
  update-check                      one line when a newer plugin version is out, else nothing; always exits 0

Registry: heads.json next to this script, merged with ~/.config/thinktank/heads.json (or $THINKTANK_HEADS):
same shape, a user entry replaces the default of that name, a null entry removes it.
OpenRouter needs OPENROUTER_API_KEY in the environment. OpenCode needs the `opencode` CLI with a provider set up."""
import sys, os, json, shutil, subprocess, signal, time, urllib.request, urllib.error
import argparse, re, tempfile, uuid, glob, urllib.parse
import ipaddress, math, hashlib, threading, queue, socket, errno

if __name__ == "__main__" and os.name == "nt":
    # Windows, started as a script: UTF-8 mode (files and pipes otherwise use the ANSI code page, and a non-ASCII
    # brief or registry breaks) and LF line ends on stdout and stderr, which bash reads. scripts/py and thinktank.sh
    # set PYTHONUTF8 already; this covers a plain `python heads.py ...`. Before any file is read: the registry is
    # loaded at import in factcheck.py. (From Oleg's patch, which ran on Windows 11.)
    if not sys.flags.utf8_mode:
        import subprocess as _sp
        sys.exit(_sp.call([sys.executable, "-X", "utf8", os.path.abspath(__file__), *sys.argv[1:]]))
    for _stream in (sys.stdout, sys.stderr):
        try: _stream.reconfigure(newline="\n")
        except (AttributeError, ValueError): pass

WINDOWS = os.name == "nt"
if WINDOWS: import msvcrt
else: import fcntl

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.expanduser("~/.config/thinktank")   # not XDG_CONFIG_HOME: registries written before 1.7 live here
USER_REGISTRY = os.environ.get("THINKTANK_HEADS") or os.path.join(CONFIG_DIR, "heads.json")
CLI_CHANNELS = ("codex", "agy", "opencode")
CHANNELS = (*CLI_CHANNELS, "openrouter", "local", "command", "agent")
HEAD_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
NO_FALLBACK = ("agent", "command")
# agy 1.5.26 cut decoded message content at exactly 191,579 UTF-8 bytes on 2026-12-08.
# Both a 207,220-byte text of mostly newline-free words and 229,919 bytes of source code
# full of quotes and newlines hit that boundary. Size parts by content bytes, not JSON line bytes.
AGY_PART_BYTES = 150000
OPENROUTER_URL = os.environ.get("OPENROUTER_URL") or "https://openrouter.ai/api/v1/chat/completions"
UPDATE_URL = os.environ.get("THINKTANK_UPDATE_URL") or "https://raw.githubusercontent.com/tony8stark/thinktank/main/.claude-plugin/plugin.json"
UPDATE_EVERY, UPDATE_DEADLINE = 86400, 3
# Not DISABLE_AUTOUPDATER: it only stops background updates, and the Claude desktop app sets it on every session.
UPDATE_OFF = ("THINKTANK_NO_UPDATE_CHECK", "DISABLE_UPDATES", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")


class RegistryError(ValueError):
    pass


def lock_file(f, block=True):
    """Exclusive lock on an open file (object or descriptor), held until unlock_file or close. Without block, a taken
    lock raises BlockingIOError. Windows locks the first byte with msvcrt, POSIX uses flock."""
    fd = f if isinstance(f, int) else f.fileno()
    if not WINDOWS:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB)); return
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try: msvcrt.locking(fd, msvcrt.LK_NBLCK, 1); return
        except OSError as e:
            if e.errno in (errno.EBADF, errno.EINVAL): raise  # a broken descriptor is not a taken lock
            if not block: raise BlockingIOError("lock is taken") from None
            time.sleep(.05)


def unlock_file(f):
    fd = f if isinstance(f, int) else f.fileno()
    if not WINDOWS: fcntl.flock(fd, fcntl.LOCK_UN); return
    os.lseek(fd, 0, os.SEEK_SET)
    try: msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError: pass


def win_job(p):
    """Windows: put the process into a new job object, so that its whole tree can be ended at once and ends by itself
    when this process dies. Returns the job handle, or None when the job could not be made (taskkill is the fallback)."""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]
        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)
        if not job: return None
        info = Extended(); info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        # JobObjectExtendedLimitInformation. The process already runs: a helper it starts before the next line
        # is outside the job (subprocess cannot start a process suspended), which is why kill_tree also runs taskkill.
        if not (k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k.AssignProcessToJobObject(job, int(p._handle))):
            k.CloseHandle(job); return None
        return job
    except Exception:
        return None


def spawn_group(cmd, **popen_kwargs):
    """Start cmd so that kill_tree can end it with every descendant: a new session on POSIX, a job object on Windows.
    Windows also resolves the program through PATH and PATHEXT, because npm installs CLIs as `name.cmd`."""
    if not WINDOWS: return subprocess.Popen(cmd, start_new_session=True, **popen_kwargs)
    cmd = win_argv(cmd)
    if cmd[0].lower().endswith((".cmd", ".bat")):
        # Windows runs a batch file through cmd.exe, which reads & | < > ^ % ! in an argument as its own syntax
        bad = next((a for a in cmd[1:] if re.search(r"[&|<>^%!\r\n]", str(a))), None)
        if bad is not None:
            raise OSError(f"cannot pass this argument through {os.path.basename(cmd[0])} safely: {str(bad)[:80]!r} "
                          "(cmd.exe special character; use a folder without it, or install the CLI as an .exe)")
    p = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **popen_kwargs)
    p.thinktank_job = win_job(p)
    return p


def close_group(p):
    """Windows: release the job object of a finished spawn_group process. Closing it ends whatever the process left
    running, so a head cannot leave helpers behind. Nothing to do on POSIX."""
    job = getattr(p, "thinktank_job", None)
    if not job: return False
    p.thinktank_job = None
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32")
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    ended = bool(k.TerminateJobObject(job, 1))
    k.CloseHandle(job)
    return ended


def kill_tree(p):
    """End the process and its descendants, then reap it."""
    if WINDOWS:
        if p.poll() is None:  # taskkill walks the tree from a live root: it catches a helper started before the job
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            except Exception: pass  # best effort: the job object below is what ends the tree
        close_group(p)
        try: p.kill()
        except OSError: pass
        try: p.wait(timeout=30)
        except subprocess.TimeoutExpired: pass
        return
    try: os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError): pass
    time.sleep(.2)
    try: os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError): pass
    p.wait()


def win_program(name):
    """Windows: the file CreateProcess can start for this program name: `name.exe`, `name.cmd` and so on, looked up
    next to an explicit path or along PATH. A file without such an extension (a script with a shebang) is the last
    resort, so that `codex.cmd` wins over an extension-less `codex` beside it."""
    name = str(name)
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
    if os.path.splitext(name)[1].lower() in [e.lower() for e in exts]: return shutil.which(name) or name
    dirs = [""] if os.path.dirname(name) else os.environ.get("PATH", "").split(os.pathsep)
    for d in dirs:
        for e in exts:
            candidate = os.path.join(d, name + e)
            if os.path.isfile(candidate): return candidate
    return shutil.which(name) or name


def win_argv(cmd):
    """The command with its program resolved for Windows (subprocess alone does not find `name.cmd`); unchanged elsewhere."""
    return [win_program(cmd[0]), *cmd[1:]] if WINDOWS else list(cmd)


def local_url_problem(url, allow_lan_http=False):
    try:
        if not isinstance(url, str): return "base_url must be a string"
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname: return "base_url needs http or https and a host"
        if u.username is not None or u.password is not None or "?" in url or "#" in url:
            return "base_url must have no userinfo, query or fragment"
        u.port
        if u.scheme == "https": return None
        if u.hostname == "localhost": return None
        ip = ipaddress.ip_address(u.hostname)
        if ip.is_loopback: return None
        private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
        if allow_lan_http and any(ip in ipaddress.ip_network(n) for n in private): return None
    except ValueError:
        pass
    return "http base_url requires localhost or a literal loopback IP (allow_lan_http permits private IPs)"


def argv_problem(argv):
    if not isinstance(argv, list) or not argv or any(not isinstance(v, str) or not v.strip() for v in argv):
        return "must be a non-empty list of non-empty strings"
    if not os.path.isabs(os.path.expanduser(argv[0])): return "executable must be an absolute path"
    return None


# keys a head's "params" may not override: the runner owns them (prompt, model, streaming, the context window and
# the answer limit that the truncation and length checks rely on)
RESERVED_PARAMS = {"openrouter": {"model", "messages", "stream"},
                   "openai": {"model", "messages", "stream", "max_tokens"},
                   "ollama": {"num_ctx", "num_predict"}}


def validate_extra(h, path, name):
    ch = h["channel"]
    if "fallback" in h:
        if ch in NO_FALLBACK: return f"fallback is not allowed on {ch} heads"
        fb = h["fallback"]
        if not isinstance(fb, list) or not 1 <= len(fb) <= 3: return "fallback must be a list of 1 to 3 head names"
        if any(not isinstance(n, str) or not HEAD_NAME.fullmatch(n) for n in fb): return "fallback contains an invalid head name"
        if name in fb: return "fallback may not include the head itself"
        if len(set(fb)) != len(fb): return "fallback contains duplicate head names"
    if "panel" in h:
        if type(h["panel"]) is not int or not 1 <= h["panel"] <= 3: return "panel must be an integer 1..3"
        if ch == "agent": return "panel is not for agent heads"
    if "params" in h:
        kind = h.get("backend") if ch == "local" else ch
        if not isinstance(kind, str) or kind not in RESERVED_PARAMS: return "params is only for openrouter and local heads"
        if not isinstance(h["params"], dict): return "params must be an object"
        clash = sorted(RESERVED_PARAMS[kind] & set(h["params"]))
        if clash: return "params may not set " + ", ".join(clash)
    if "replaces" in h and ch != "command": return "replaces is only allowed on command heads"
    if ch == "command":
        if path != USER_REGISTRY: return "command heads are only allowed in the user registry"
        for k in ("command", "status"):
            if k == "status" and k not in h: continue
            problem = argv_problem(h.get(k))
            if problem: return k + " " + problem
        if "replaces" in h and (not isinstance(h["replaces"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", h["replaces"])):
            return "invalid replaces"
    if ch == "local":
        if h.get("backend") not in ("ollama", "openai"): return "backend must be ollama or openai"
        for k in ("allow_lan_http", "check_context"):
            if k in h and not isinstance(h[k], bool): return k + " must be a bool"
        if h.get("backend") == "openai" and "base_url" not in h: return "base_url is required for openai"
        problem = local_url_problem(h.get("base_url", "http://127.0.0.1:11434"), h.get("allow_lan_http", False))
        if problem: return problem
        if "api_key_env" in h and (not isinstance(h["api_key_env"], str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", h["api_key_env"])):
            return "invalid api_key_env"
        for k, low, high in (("context", 1024, None), ("max_output", 256, None), ("parallel", 1, 16)):
            if k in h and (type(h[k]) is not int or h[k] < low or (high and h[k] > high)):
                return k + " must be an integer " + (f"{low}..{high}" if high else f">= {low}")
        if h.get("web"): return "local heads have no web access"
    return None


def validate_name(name, path):
    if not HEAD_NAME.fullmatch(name):
        raise RegistryError(f"{path}: invalid head {name!r}: invalid name")


def validate_head(name, h, path):
    if (not isinstance(h, dict) or h.get("channel") not in CHANNELS
        or not isinstance(h.get("model"), str) or not h["model"].strip()
        or ("effort" in h and not isinstance(h["effort"], str))
        or ("web" in h and not isinstance(h["web"], bool))):
        raise RegistryError(f"{path}: invalid head {name!r}: invalid channel, model, effort or web")
    problem = validate_extra(h, path, name)
    if problem: raise RegistryError(f"{path}: invalid head {name!r}: {problem}")


def check_command_file(path, data):
    if any(isinstance(h, dict) and h.get("channel") == "command" for h in data["heads"].values()):
        if WINDOWS:
            # No POSIX owner or mode bits there. The stand-in: the file must sit inside the user's profile, which
            # other standard users cannot write; a THINKTANK_HEADS that points anywhere else gets no command heads.
            home = os.path.normcase(os.path.realpath(os.path.expanduser("~")))
            if os.path.normcase(os.path.realpath(path)).startswith(home.rstrip("\\/") + os.sep): return
            raise RegistryError(f"{path}: refusing command heads: on Windows the file must be inside your user profile ({home})")
        st = os.stat(path)
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            raise RegistryError(f"{path}: refusing command heads: the file must be owned by you and not writable by others")


def merge_heads(heads, data, path):
    for name, h in data["heads"].items():
        validate_name(name, path)
        if h is None and path == USER_REGISTRY:
            heads.pop(name, None); continue
        if path == USER_REGISTRY and isinstance(h, dict) and h.get("channel") not in CHANNELS:
            # written for a newer plugin version (2026-10-29: a pre-switch session's copy failed the whole registry
            # on one unknown channel and then knew no heads at all): skip that head, keep the others
            print(f"warning: {path}: head {name!r} uses channel {h.get('channel')!r}, which this thinktank version "
                  f"does not know (update the plugin); skipped", file=sys.stderr)
            continue
        validate_head(name, h, path)
        heads[name] = h


def registry():
    heads = {}
    for path in (os.path.join(HERE, "heads.json"), USER_REGISTRY):
        if path == USER_REGISTRY and not os.path.exists(path): continue
        try:
            with open(path) as f: data = json.load(f)
        except (OSError, ValueError) as e:
            raise RegistryError(f"{path}: invalid registry: {e}") from None
        if not isinstance(data, dict) or not isinstance(data.get("heads"), dict):
            raise RegistryError(f"{path}: heads must be an object")
        if path == USER_REGISTRY: check_command_file(path, data)
        merge_heads(heads, data, path)
    return heads


def fallback_chain(name, heads=None):
    heads = registry() if heads is None else heads
    return [name] + [n for n in heads.get(name, {}).get("fallback", ())
                     if n in heads and heads[n]["channel"] not in NO_FALLBACK]


LEGACY_QUOTA_REASON = r"quota|rate[-_ ]?limit|resource_exhausted|usage limit|too many requests"
QUOTA_REASON = LEGACY_QUOTA_REASON + r"|model is at capacity"
HTTP_QUOTA = r"(?:http|status(?:_code)?|code|error)(?: error)?[\s:=]+429\b"
MISSING_MODEL_REASON = (
    r"invalid model selection|not a valid model id|model is not supported|model not found|model_not_found|"
    r"unknown model|model ['\"\x60]?[\w./:@-]+['\"\x60]? (?:not found|does not exist)|"
    r"agy model not found in the live catalogue"
)
DIAGNOSTIC_PREFIX = re.compile(
    r"^(?:\[error\]|error:|stream error:|quota:|HTTP(?: Error)? \d{3}:|"
    r"status\s*:\s*\d{3}\b|code\s*:|agy result error:|agy model not found in the live catalogue:)", re.I
)
CODEX_DIAGNOSTIC = re.compile(
    r"^\d{4}-\d\d-\d\dT[\d:.]+(?:Z|[+-]\d\d:\d\d)\s+(?:ERROR|WARN)\s+"
    r"(?:codex[\w.-]*(?:::[\w.-]+)*:\s+)?"
)
HTTP_DIAGNOSTIC = re.compile(r"^HTTP (\d{3}): (.*)$")
OLLAMA_MISSING_MODEL = re.compile(r"^model (\S+) not found on \S+ \(ollama pull \1\)$")
STANDALONE_DIAGNOSTIC = re.compile(
    rf"(?:{QUOTA_REASON}|{HTTP_QUOTA}|{MISSING_MODEL_REASON}|"
    r"Individual quota reached\.(?: Please upgrade your subscription to increase your limits\."
    r"(?: Resets in [\dhms]+\.)?)?)", re.I
)
ANSI_STYLE = re.compile(r"\x1b\[[\d;]*m")
OPENCODE_LOG_HEADER = "OpenCode stderr:"


def agy_result_error(result):
    if isinstance(result, dict) and result.get("status") in ("ERROR", None) and isinstance(result.get("error"), str):
        return result["error"]
    return None


def agy_json_diagnostic(line):
    event = agy_object(line)
    if event.get("event") == "result":
        return agy_result_error(event.get("result"))
    if "event" not in event:
        return agy_result_error(event)


def failure_diagnostics(tail, channel):
    lines = [ANSI_STYLE.sub("", raw) for raw in tail.splitlines()]
    lines = [line for line in lines if line.strip()]
    for i, line in enumerate(lines):
        if channel == "codex":
            # The human renderer echoes the brief. Bare errors are reliable
            # only near the end, unlike timestamped logger diagnostics.
            match = CODEX_DIAGNOSTIC.match(line)
            if match:
                yield line[match.end():]
            elif i >= len(lines) - 20 and line.startswith(("ERROR:", "error:", "stream error")):
                yield line
        elif channel in ("openrouter", "local"):
            match = HTTP_DIAGNOSTIC.fullmatch(line)
            if match and match[1] != "402":
                yield "quota" if match[1] == "429" else match[2]
            elif channel == "local" and OLLAMA_MISSING_MODEL.fullmatch(line):
                yield "model not found"
        elif line.lstrip().startswith("{"):
            diagnostic = agy_json_diagnostic(line)
            if diagnostic is not None:
                yield diagnostic
        elif channel == "agy":
            if (line.startswith(("agy result error:", "error:", "Error:", "agy:"))
                    or "invalid model selection" in line.lower()):
                yield line
        elif DIAGNOSTIC_PREFIX.match(line) or STANDALONE_DIAGNOSTIC.fullmatch(line):
            yield line


def failure_class(log_path, channel=None):
    try:
        with open(log_path, "rb") as f:
            if channel is None:
                header = ANSI_STYLE.sub("", f.read(4000).decode("utf-8", errors="replace")).replace("\r\n", "\n")
                if header.startswith(OPENCODE_LOG_HEADER + "\n"):
                    channel = "opencode"
                elif re.search(r"^OpenAI Codex v", header, re.M):
                    channel = "codex"
            offset = max(0, f.seek(0, os.SEEK_END) - 4000)
            f.seek(max(0, offset - 1))
            partial = offset and f.read(1) != b"\n"
            raw = f.read(4000)
    except OSError:
        return "other"
    legacy = channel in ("command", "opencode")
    if partial and not legacy:
        # Ignore a cut first line if there is another line to inspect. A long
        # final line may be all we have, with or without a closing newline.
        _, _, rest = raw.partition(b"\n")
        if rest:
            raw = rest
    tail = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")  # logs written on Windows end lines with \r\n
    if legacy:
        diagnostics = tail
        quota_pattern = rf"{LEGACY_QUOTA_REASON}|(?:http|status|code|error)\D{{0,20}}429\b"
    else:
        diagnostics = "\n".join(failure_diagnostics(tail, channel))
        quota_pattern = rf"{QUOTA_REASON}|{HTTP_QUOTA}"
    if re.search(quota_pattern, diagnostics, re.I):
        return "quota"
    model_pattern = (MISSING_MODEL_REASON + r"|no such model"
                     if channel in ("openrouter", "local") else MISSING_MODEL_REASON)
    if re.search(model_pattern, diagnostics, re.I):
        return "missing_model"
    if re.search(r"^(?:TIMEOUT after \d+s|TimeoutError: .*)$", tail, re.M):
        return "timeout"
    if re.search(r"^brief too large for argv: \d+ bytes", tail, re.M):
        return "too_large"
    if re.search(r"^(?:command produced no answer|empty (?:agy|opencode|OpenRouter|local) answer)$", tail, re.M):
        return "empty"
    return "other"


def is_refusal(text):
    text = text.strip()
    if len(text) > 600:
        return False
    if text.startswith("PANEL:"):
        text = text.partition("\n")[2]
    text = re.sub(r'^[\s>*_`"\x27“”‘’]+', "", text)
    return bool(re.match(
        r"(?:(?:I['’]m sorry|I am sorry|Sorry|I apologize),?\s+(?:but\s+)?)?"
        r"I(?:\s+(?:can['’]t|cannot|can not|won['’]t(?: be able to)?|will not|am unable to|am not able to)"
        r"|['’]m unable to)\s+(?:to\s+)?"
        r"(?:help(?!\s+but\b)|assist|comply|fulfill?|provide|continue|do that|answer that|complete this)\b",
        text, re.I))


def is_socket_timeout(error):
    types = (TimeoutError, socket.timeout)
    return isinstance(error, types) or isinstance(getattr(error, "reason", None), types)


def reminder(action):
    # On by default since 1.9.0: the file that exists is the one that switches it off.
    switch = os.path.join(CONFIG_DIR, "reminder-off")
    try:
        if action == "off":
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(switch, "a"):
                pass
        elif action == "on":
            try: os.unlink(switch)
            except FileNotFoundError: pass
        try: os.unlink(os.path.join(CONFIG_DIR, "reminder"))   # the 1.7 and 1.8 switch file, no longer read
        except OSError: pass
        print("reminder: off" if os.path.exists(switch) else "reminder: on")
        return 0
    except OSError as e:
        print(f"reminder: {e.strerror}", file=sys.stderr)
        return 1


def same_folder(project_resources, folder):
    """Windows only: the entry names exactly this folder, whichever way its file URI is written."""
    if not WINDOWS: return False
    try: (resource,) = project_resources["resources"]; uri = resource["folderUri"]
    except (KeyError, TypeError, ValueError): return False
    if not isinstance(uri, str) or not uri.lower().startswith("file:"): return False
    def plain(text): return os.path.normcase(os.path.normpath(text)).rstrip("\\/")
    rest = urllib.parse.unquote(uri[5:]).lstrip("/\\")
    return plain(rest) == plain(folder)


def folder_uri(folder, windows=WINDOWS):
    """The folder's file URI. On Windows in the form agy writes for a project it creates itself (seen with agy 1.5.25:
    file:///f%3A/prog/...): forward slashes, lowercase drive letter, the colon and other special characters as %XX."""
    if not windows: return "file://" + folder
    slashes = folder.replace("\\", "/")
    if slashes.startswith("//"): return "file:" + urllib.parse.quote(slashes, safe="/")  # \\server\share
    if slashes[1:2] == ":": slashes = slashes[0].lower() + slashes[1:]
    return "file:///" + urllib.parse.quote(slashes, safe="/")


def ensure_agy_project(name, grants, folder):
    """Ensure a scoped agy project with exactly the requested allow list."""
    projects = os.path.expanduser("~/.gemini/config/projects")
    if not os.path.isdir(projects): return "error", "agy not set up: projects directory missing"
    folder = os.path.abspath(os.path.expanduser(folder))
    try:
        matches = []
        for path in sorted(glob.glob(os.path.join(projects, "*.json"))):
            with open(path) as f: d = json.load(f)
            if isinstance(d, dict) and d.get("name") == name: matches.append((path, d))
        os.makedirs(folder, exist_ok=True)
        status = "present" if matches else "created"
        if not matches:
            pid = str(uuid.uuid4())
            matches = [(os.path.join(projects, pid + ".json"), {"id": pid, "name": name})]
        # An entry that names the same folder in another spelling (file://C:\Users\..., file:///C:/Users/...: what
        # earlier versions of this code wrote) is left as it is: a real panel run answered with both.
        resources = {"resources": [{"folderUri": folder_uri(folder)}]}
        permissions = {"permissionGrants": {"allow": list(grants)}}
        for path, d in matches:
            if d.get("permissionGrants") == permissions and (
                    d.get("projectResources") == resources or same_folder(d.get("projectResources"), folder)): continue
            if status != "created": status = "repaired"
            d.update(projectResources=resources, permissionGrants=permissions)
            with open(path, "w") as f: json.dump(d, f, indent=2)
        return status, f"agy project {name}: {status}"
    except (OSError, ValueError) as e:
        return "error", f"agy project {name}: {e}"


def run_in_group(cmd, timeout, **popen_kwargs):
    """Run in a new session (a job object on Windows); return exit code or -1 on timeout, killing descendants on timeout or exception."""
    p = spawn_group(cmd, **popen_kwargs)
    pgfile = os.environ.get("THINKTANK_PGID")
    pgfile = pgfile + ".child" if pgfile else None
    def kill_group(): kill_tree(p)
    try:
        if pgfile:
            with open(pgfile, "w", newline="\n") as f: f.write(str(p.pid) + "\n")
        p.communicate(timeout=timeout)
        return p.returncode
    except subprocess.TimeoutExpired:
        kill_group(); return -1
    except BaseException:
        kill_group(); raise
    finally:
        close_group(p)
        if pgfile:
            try: os.unlink(pgfile)
            except FileNotFoundError: pass


def available():
    chans = [c for c in CLI_CHANNELS if shutil.which(c)]
    if os.environ.get("OPENROUTER_API_KEY"): chans.append("openrouter")
    try:
        hs = registry().values()
        if any(h["channel"] == "local" for h in hs): chans.append("local")
        if any(h["channel"] == "command" and os.path.isfile(os.path.expanduser(h["command"][0]))
               and os.access(os.path.expanduser(h["command"][0]), os.X_OK) for h in hs): chans.append("command")
    except RegistryError: pass
    return chans + ["agent"]


class CatalogueError(Exception):
    pass


def openrouter_url_safe(value):
    try:
        url = urllib.parse.urlsplit(value)
        safe = url.scheme == "https" or (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost"))
        url.port
        return bool(safe and url.hostname and url.username is None and url.password is None)
    except ValueError: return False


def openrouter_catalogue():
    url = re.sub(r"/chat/completions$", "/models", OPENROUTER_URL)
    if not openrouter_url_safe(url): raise CatalogueError("refusing unsafe OPENROUTER_URL")
    try:
        limit = 32 * 1024 * 1024
        with urllib.request.urlopen(url, timeout=15) as r: raw = r.read(limit)
        if len(raw) == limit: raise ValueError("catalogue exceeds 32 MB")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("data"), list): raise ValueError("invalid catalogue shape")
        entries = data["data"]
        if any(not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"] for e in entries):
            raise ValueError("invalid catalogue entry")
        return {e["id"]: e for e in entries}
    except Exception as e:
        raise CatalogueError("OpenRouter catalogue unavailable (" + type(e).__name__ + ")") from None


def model_price(entry, key):
    pricing = entry.get("pricing")
    try:
        value = float(pricing[key]) * 1000000
        return "%.4g" % value if math.isfinite(value) else "-"
    except (KeyError, TypeError, ValueError, OverflowError): return "-"


def provider_error(body):
    try: data = json.loads(body)
    except (ValueError, TypeError, RecursionError): return None
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict): error = error.get("message")
    return error if isinstance(error, str) else None


def resolved_model(log_path):
    model = None
    try:
        with open(log_path) as f:
            for line in f:
                try: data = json.loads(line)
                except ValueError: continue
                if isinstance(data, dict) and "id" in data and isinstance(data.get("model"), str): model = data["model"]
    except (OSError, UnicodeError): return None
    return model


COMMAND_BY_HAND = "command heads run programs and are added by hand"


def write_head(name, patch, path):
    try:
        with open(path) as f: data = json.load(f)
        mode = os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        data, mode = {"heads": {}}, 0o600
    if not isinstance(data, dict) or not isinstance(data.get("heads"), dict):
        raise RegistryError(f"{USER_REGISTRY}: heads must be an object")
    if data["heads"]: check_command_file(path, data)
    old = data["heads"].get(name)
    if isinstance(old, dict) and old.get("channel") == "command": raise RegistryError(COMMAND_BY_HAND)
    with open(os.path.join(HERE, "heads.json")) as f: defaults = json.load(f)["heads"]
    if patch is None:
        if name in defaults: data["heads"][name] = None
        elif name in data["heads"]: del data["heads"][name]
        else: raise RegistryError(f"unknown head: {name}")
    else:
        base = old if isinstance(old, dict) else defaults.get(name, {})
        if "channel" in patch and patch["channel"] != base.get("channel"): base = {}  # its fields belong to the old channel
        data["heads"][name] = {k: v for k, v in {**base, **patch}.items() if v is not None}
        validate_head(name, data["heads"][name], USER_REGISTRY)
    merged = dict(defaults)
    merge_heads(merged, data, USER_REGISTRY)  # the other entries too: never write a file registry() rejects
    fd, tmp = tempfile.mkstemp(prefix=".heads-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w") as f:
            if not WINDOWS: os.fchmod(f.fileno(), mode)
            json.dump(data, f, indent=2); f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    for target in merged.get(name, {}).get("fallback", ()):
        if target not in merged or merged[target]["channel"] in NO_FALLBACK:
            print(f"warning: fallback '{target}' of '{name}' is not a usable head and will be skipped", file=sys.stderr)


def set_head(name, value):
    """Change one head in the user registry. The fields in value replace those of the head as it stands, a null field
    removes that field, a null value removes the head. A different channel starts the entry from nothing."""
    try: patch = json.loads(value)
    except (ValueError, RecursionError): raise RegistryError("invalid JSON for head") from None
    validate_name(name, USER_REGISTRY)
    if patch is not None and not isinstance(patch, dict): raise RegistryError(f"invalid head {name!r}: a JSON object or null")
    if patch and patch.get("channel") == "command": raise RegistryError(COMMAND_BY_HAND)
    path = os.path.realpath(USER_REGISTRY)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # POSIX locks the directory itself; Windows cannot open a directory, so it locks a file in it
        lock = (os.open(os.path.join(os.path.dirname(path), ".heads.lock"), os.O_RDWR | os.O_CREAT) if WINDOWS
                else os.open(os.path.dirname(path), os.O_RDONLY))
        try:
            lock_file(lock)
            write_head(name, patch, path)
        finally: os.close(lock)
    except (OSError, ValueError) as e:
        raise RegistryError(" ".join(str(e).splitlines())) from None
    print(f"{name}: {USER_REGISTRY}")


def call_openrouter(h, prompt, out, logf, timeout, web=False, effort=None):
    """One chat completion. Returns (status, ptok, ctok, rtok, cost)."""
    if not openrouter_url_safe(OPENROUTER_URL):
        logf.write("refusing unsafe OPENROUTER_URL\n"); return "error", None, None, None, None
    body = {"model": h["model"], "messages": [{"role": "user", "content": prompt}], "usage": {"include": True}}
    eff = effort or h.get("effort", "-")
    if eff and eff != "-": body["reasoning"] = {"effort": eff}
    if web: body["plugins"] = [{"id": "web"}]
    body.update(h.get("params") or {})   # per-head request fields (provider routing, web engine, temperature, ...)
    req = urllib.request.Request(OPENROUTER_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": "Bearer " + os.environ.get("OPENROUTER_API_KEY", ""), "Content-Type": "application/json",
        "X-Title": "thinktank"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: d = json.load(r)
    except urllib.error.HTTPError as e:
        message = provider_error(e.read(65536).decode(errors="replace")) or "(no error message)"
        message = " ".join(message.splitlines())[:500]
        logf.write(f"HTTP {e.code}: {message}\n")
        return "error", None, None, None, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        if is_socket_timeout(e):
            logf.write(f"TIMEOUT after {timeout}s\n")
        logf.write(f"{type(e).__name__}: {e}\n"); return "error", None, None, None, None
    try:
        if not isinstance(d, dict) or not isinstance(d.get("choices"), list): raise ValueError()
        text = d["choices"][0]["message"]["content"]
        u = d["usage"]
        if not isinstance(text, str) or not isinstance(u, dict): raise ValueError()
        details = u.get("completion_tokens_details")
        if details is None: details = {}
        if not isinstance(details, dict): raise ValueError()
        rtok = details.get("reasoning_tokens")
    except (KeyError, IndexError, TypeError, ValueError):
        logf.write("invalid OpenRouter response shape\n"); return "error", None, None, None, None
    logf.write(json.dumps({k: d[k] for k in ("id", "model", "provider", "usage") if k in d}) + "\n")
    if not text.strip():
        logf.write("empty OpenRouter answer\n")
        return "error", u.get("prompt_tokens"), u.get("completion_tokens"), rtok, u.get("cost")
    with open(out, "w") as f: f.write(text.strip() + "\n")
    return "ok", u.get("prompt_tokens"), u.get("completion_tokens"), rtok, u.get("cost")


def opencode_major():
    """Major version of the opencode CLI on PATH, or None when it cannot be read."""
    try:
        r = subprocess.run(win_argv(["opencode", "--version"]), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired): return None
    m = re.search(r"(\d+)\.\d+\.\d+", r.stdout)  # "1.19.5" (v1) or "opencode v2.1.4" (v2)
    return int(m.group(1)) if r.returncode == 0 and m else None


def opencode_command(model, prompt, web):
    """(argv, extra env) that deny every tool except web search and fetch (when web), or None for an unknown version.
    v1 reads OPENCODE_PERMISSION. v2 ignores it: it takes ordered rules (last match wins) from OPENCODE_CONFIG_CONTENT,
    and only a --standalone server sees them; the shared background service keeps its own config."""
    tools = ("webfetch", "websearch") if web else ()
    major = opencode_major()
    if major == 1:
        perm = {"*": "deny", **{t: "allow" for t in tools}}
        return ["opencode", "run", "--model", model, prompt], {"OPENCODE_PERMISSION": json.dumps(perm)}
    if major == 2:
        rules = [{"action": "*", "resource": "*", "effect": "deny"}]
        rules += [{"action": t, "resource": "*", "effect": "allow"} for t in tools]
        return (["opencode", "run", "--standalone", "--model", model, prompt],
                {"OPENCODE_CONFIG_CONTENT": json.dumps({"permissions": rules}), "OPENCODE_DISABLE_PROJECT_CONFIG": "1"})
    return None


def call_opencode(h, prompt, out, logf, timeout, web=False, effort=None, cwd=None):
    """`opencode run` with every tool denied except web search and fetch (when web). Returns like call_openrouter."""
    command = opencode_command(h["model"], prompt, web)
    if command is None:
        logf.write("refusing to run: unknown OpenCode version, so its tools cannot be restricted (supported: 1.x, 2.x)\n")
        return "error", None, None, None, None
    cmd, extra = command
    env = dict(os.environ, **extra)
    with tempfile.TemporaryDirectory(prefix="thinktank-opencode-") as scratch, tempfile.TemporaryFile(mode="w+") as output:
        logf.write(OPENCODE_LOG_HEADER + "\n"); logf.flush()
        rc = run_in_group(cmd, timeout, stdin=subprocess.DEVNULL, stdout=output, stderr=logf,
                          cwd=cwd or scratch, env=env, text=True)
        output.seek(0); text = output.read()
    if rc == -1:
        logf.write(f"\nTIMEOUT after {timeout}s\n"); return "error", None, None, None, None
    if rc != 0:
        logf.write(f"\nopencode exit {rc}\n"); return "error", None, None, None, None
    if not text.strip():
        logf.write("\nempty opencode answer\n"); return "error", None, None, None, None
    with open(out, "w") as f: f.write(text.strip() + "\n")
    return "ok", None, None, None, None


def agy_parts(prompt, limit=AGY_PART_BYTES):
    """Prefer LF boundaries, otherwise break a long line between UTF-8 characters."""
    if limit < 1: raise ValueError("agy part limit must be positive")
    data = prompt.encode("utf-8")
    if len(data) <= limit: return [prompt]
    parts = []
    start = 0
    while len(data) - start > limit:
        end = data.rfind(b"\n", start, start + limit) + 1
        if not end:
            end = start + limit
            while end > start and (data[end] & 0xc0) == 0x80:
                end -= 1
            if end == start: raise ValueError("agy part limit cannot fit a UTF-8 character")
        parts.append(data[start:end].decode("utf-8"))
        start = end
    parts.append(data[start:].decode("utf-8"))
    return parts


def agy_stream_lines(prompt):
    parts = agy_parts(prompt)
    n = len(parts)
    lines = []
    for i, text in enumerate(parts, 1):
        if n > 1:
            instruction = ("More parts follow. Do not answer yet: reply with the single word OK." if i < n else
                           "This is the last part. Now answer the document as a whole.")
            text = f"[Part {i} of {n} of one document. {instruction}]\n\n{text}"
        lines.append(json.dumps({"event": "user", "message": {"role": "user", "content": text}}, ensure_ascii=False) + "\n")
    return lines


def agy_stream_supported():
    try:
        result = subprocess.run(win_argv(["agy", "--help"]), stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        return result.returncode == 0 and b"--input-format" in result.stdout + result.stderr
    except (OSError, subprocess.SubprocessError):
        return False


def agy_object(line):
    try: d = json.loads(line)
    except ValueError: return {}
    return d if isinstance(d, dict) else {}


def run_agy(cmd, timeout, logf, cwd, grace=None, *, stdin=None, result_count=None):
    """Stop a CLI that has delivered its JSON answer but keeps its session alive."""
    if grace is None:
        try: grace = float(os.environ.get("THINKTANK_AGY_GRACE", "30"))
        except ValueError: grace = 30
    grace = max(0, grace)
    p = spawn_group(cmd, stdin=subprocess.DEVNULL if stdin is None else stdin,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", cwd=cwd)
    pgfile = os.environ.get("THINKTANK_PGID")
    pgfile = pgfile + ".child" if pgfile else None
    events = queue.Queue()
    def reader(stream, kind):
        try:
            for line in stream: events.put((kind, line))
        finally:
            stream.close(); events.put((kind, None))
    threads = [threading.Thread(target=reader, args=(stream, kind), daemon=True)
               for stream, kind in ((p.stdout, "out"), (p.stderr, "err"))]
    def kill_group(): kill_tree(p)
    raw = []; ended = set(); answer_deadline = None; results = 0
    deadline = time.monotonic() + timeout
    stopped = None; stopped_at = None
    try:
        if pgfile:
            with open(pgfile, "w", newline="\n") as f: f.write(str(p.pid) + "\n")
        for t in threads: t.start()
        while len(ended) < 2 or p.poll() is None:
            now = time.monotonic()
            if stopped is not None:
                stopped_at = stopped_at or now
                # a descendant that left the process group may hold a pipe open: do not wait for it forever
                if now - stopped_at > 5: break
            if stopped is None and now >= deadline:
                kill_group(); stopped = -1
                logf.write(f"TIMEOUT after {timeout}s\n")
            elif stopped is None and answer_deadline is not None and now >= answer_deadline:
                if p.poll() is None:
                    kill_group(); stopped = 0
                    logf.write(f"agy printed its answer but did not exit; stopped after {grace:g}s\n")
                else:
                    stopped = p.returncode
                    # An exited wrapper may leave descendants holding its pipes open.
                    if len(ended) < 2: kill_group()
            try: kind, line = events.get(timeout=.05)
            except queue.Empty: continue
            if line is None: ended.add(kind); continue
            if kind == "out":
                d = agy_object(line)
                if result_count is not None and d.get("event") == "step_update":
                    step = d.get("step_update")
                    step_type = step.get("step_type") if isinstance(step, dict) else None
                    if step_type not in ("agent_response", "user_input"):
                        for diagnostic in ("auto-denied", "no output produced"):
                            if diagnostic in line:
                                logf.write(f"agy step diagnostic: {diagnostic}\n"); logf.flush()
                                break
                    continue
                if result_count is not None and d.get("event") == "init": continue
                raw.append(line)
                if result_count is not None:
                    result = d.get("result")
                    ready = False
                    if d.get("event") == "result":
                        results += 1
                        ready = results >= result_count or not isinstance(result, dict) or result.get("status") != "SUCCESS"
                        if isinstance(result, dict):
                            line = json.dumps(dict(d, result={k: v for k, v in result.items() if k != "response"})) + "\n"
                else:
                    ready = any(isinstance(d.get(k), str) and d[k].strip() for k in ("response", "result"))
                    if "response" in d or "result" in d:
                        line = json.dumps({k: v for k, v in d.items() if k not in ("response", "result")}) + "\n"
                if answer_deadline is None and ready:
                    answer_deadline = time.monotonic() + grace
            logf.write(line); logf.flush()
        return (stopped if stopped is not None else p.wait()), "".join(raw)
    except BaseException:
        kill_group(); raise
    finally:
        close_group(p)
        if pgfile:
            try: os.unlink(pgfile)
            except FileNotFoundError: pass


class AgyLog:
    """Track guard diagnostics as they are written, after stdout payload redaction."""
    def __init__(self, logf):
        self.logf = logf
        self.blocked = False

    def write(self, line):
        self.blocked |= "auto-denied" in line or "no output produced" in line
        return self.logf.write(line)

    def flush(self):
        self.logf.flush()


def log_agy_result_error(result, logf):
    message = agy_result_error(result)
    if message is not None:
        logf.write("agy result error: " + " ".join(message.splitlines())[:500] + "\n")


def call_agy(h, prompt, out, logf, timeout, web=False, effort=None, cwd=None, project=None):
    """Run agy in the caller's scoped project, using stdin turns when supported."""
    bad = ("error", None, None, None, None)
    if not project:
        logf.write("agy requires a project\n")
        return bad
    stream = agy_stream_supported()
    log = AgyLog(logf)
    cmd = ["agy", "--project", project]
    model_args = ["--model", h["model"]]
    timeout_args = ["--print-timeout", f"{timeout}s"]
    try:
        if stream:
            lines = agy_stream_lines(prompt)
            cmd += model_args + ["--input-format", "stream-json", "--output-format", "stream-json"] + timeout_args + ["-p="]
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8", newline="") as stdin:
                stdin.writelines(lines)
                stdin.seek(0)
                rc, raw = run_agy(cmd, timeout, log, cwd, stdin=stdin, result_count=len(lines))
        else:
            size = len(prompt.encode("utf-8"))
            if size > 100000:
                logf.write(f"brief too large for argv: {size} bytes (this agy has no --input-format: update agy)\n")
                return bad
            cmd += ["-p", prompt] + model_args + ["--output-format", "json"] + timeout_args
            rc, raw = run_agy(cmd, timeout, log, cwd)
    except OSError as e:
        logf.write(f"agy launch error: {e.strerror or type(e).__name__}\n")
        return bad
    objects = map(agy_object, raw.split("\n"))
    complete = True
    if stream:
        results = [d.get("result") for d in objects if d.get("event") == "result"]
        for result in results:
            log_agy_result_error(result, logf)
        if len(results) != len(lines):
            logf.write(f"agy stream failed: expected {len(lines)} results, received {len(results)}\n")
            complete = False
        elif any(not isinstance(d, dict) or d.get("status") != "SUCCESS" for d in results):
            logf.write("agy stream failed: not all results were successful\n")
            complete = False
        result = results[-1] if results and isinstance(results[-1], dict) else {}
        answer = result.get("response")
        if complete and len(lines) > 1 and isinstance(answer, str) and re.fullmatch(r"OK\.?", answer.strip(), re.I):
            logf.write("agy stream failed: the model acknowledged the last part instead of answering\n")
            complete = False
    else:
        result = next((d for d in reversed(list(objects)) if "response" in d or "result" in d or agy_result_error(d) is not None), {})
        log_agy_result_error(result, logf)
        answer = result.get("response") or result.get("result")
    usage = result.get("usage")
    if usage is None: usage = {}
    if not isinstance(usage, dict):
        logf.write("invalid agy usage\n")
        return bad
    tokens = (usage.get("input_tokens"), usage.get("output_tokens"), usage.get("thinking_tokens"), None)
    if not complete: return ("error", *tokens)
    if rc != 0 or log.blocked:
        logf.write(f"agy failed (exit {rc}, diagnostic or empty answer)\n")
        return ("error", *tokens)
    if answer is None or isinstance(answer, str) and not answer.strip():
        logf.write("empty agy answer\n")
        return ("error", *tokens)
    if not isinstance(answer, str):
        logf.write("invalid agy answer\n")
        return ("error", *tokens)
    with open(out, "w", encoding="utf-8") as f: f.write(answer.strip() + "\n")
    return ("ok", *tokens)


class NoLocalRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def call_local(h, prompt, out, logf, timeout, web=False, effort=None, cwd=None, queue_timeout=None):
    """Native local inference with endpoint slots and conservative prompt truncation checks."""
    error = ("error", None, None, None, None)
    try: os.unlink(out)
    except FileNotFoundError: pass
    def fail(reason):
        logf.write(reason + "\n"); return error
    if web: return fail("local heads have no web access")
    base = h.get("base_url", "http://127.0.0.1:11434").rstrip("/")
    problem = local_url_problem(base, h.get("allow_lan_http", False))
    if problem: return fail(problem)
    u = urllib.parse.urlsplit(base)
    host = u.hostname
    port = u.port if u.port is not None else (443 if u.scheme == "https" else 80)
    endpoint = f"{'[' + host + ']' if ':' in host else host}:{port}"
    key = hashlib.sha1(f"{u.scheme}://{endpoint}".encode()).hexdigest()
    headers = {"Content-Type": "application/json"}
    keyname = h.get("api_key_env")
    secret = os.environ.get(keyname, "") if keyname else ""
    if keyname:
        if not secret: return fail(f"api_key_env {keyname} is not set")
        headers["Authorization"] = "Bearer " + secret
    lockdir = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "thinktank", "locks")
    os.makedirs(lockdir, mode=0o700, exist_ok=True)
    start = time.monotonic(); slot = None
    wait = 3 * timeout if queue_timeout is None else queue_timeout
    try:
        while slot is None:
            for i in range(h.get("parallel", 1)):
                f = open(os.path.join(lockdir, f"{key}.{i}"), "a")
                try: lock_file(f, block=False)
                except BlockingIOError: f.close(); continue
                slot = f; break
            elapsed = time.monotonic() - start
            if slot is not None: break
            if elapsed >= wait: return fail(f"no free slot on {endpoint} after {wait:g}s")
            time.sleep(min(.5, wait - elapsed))
        if elapsed > 1: logf.write(f"queued {elapsed:.1f}s for {endpoint}\n")
        deadline = time.monotonic() + timeout
        opener = urllib.request.build_opener(NoLocalRedirect())
        def post(path, body):
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise TimeoutError("request timed out")
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers, method="POST")
            with opener.open(req, timeout=remaining) as r:
                if 300 <= r.status < 400: raise ValueError("redirect refused")
                return json.load(r)
        lower = math.ceil(sum(ord(c) < 128 for c in prompt) / 6 + sum(ord(c) >= 128 for c in prompt) / 4)
        upper = math.ceil(len(prompt) / 1.5)
        maximum = h.get("max_output", 8192)
        eff = effort or h.get("effort", "-")
        num_ctx = None
        if h["backend"] == "ollama":
            try: shown = post("/api/show", {"model": h["model"]})
            except urllib.error.HTTPError as e:
                if e.code == 404: return fail(f"model {h['model']} not found on {endpoint} (ollama pull {h['model']})")
                raise
            info = shown.get("model_info", {}) if isinstance(shown, dict) else {}
            trained = next((v for k, v in info.items() if k.endswith(".context_length") and type(v) is int), None) if isinstance(info, dict) else None
            caps = [v for v in (trained, h.get("context")) if v is not None]
            cap = min(caps) if caps else None
            if cap is not None and lower + maximum > cap:
                return fail(f"brief needs at least ~{lower} tokens plus {maximum} for the answer; the model allows {cap}")
            num_ctx = math.ceil((upper + maximum + 256) / 1024) * 1024
            if cap is not None: num_ctx = min(num_ctx, cap)
            body = {"model": h["model"], "stream": False, "messages": [{"role": "user", "content": prompt}],
                    "options": {**(h.get("params") or {}), "num_ctx": num_ctx, "num_predict": maximum}}
            if eff in ("low", "medium", "high"): body["think"] = eff
            elif eff == "none": body["think"] = False
            d = post("/api/chat", body)
        else:
            body = {"model": h["model"], "stream": False, "messages": [{"role": "user", "content": prompt}], "max_tokens": maximum}
            if eff != "-": body["reasoning_effort"] = eff
            body.update(h.get("params") or {})
            d = post("/chat/completions", body)
        try:
            if not isinstance(d, dict): raise ValueError()
            if h["backend"] == "ollama":
                content = d["message"]["content"]; reason = d.get("done_reason")
                p, c, r = d.get("prompt_eval_count"), d.get("eval_count"), None
            else:
                choice = d["choices"][0]; content = choice["message"]["content"]; reason = choice.get("finish_reason")
                usage = d.get("usage") or {}
                p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
                r = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            if not isinstance(content, str): raise ValueError()
            p, c, r = [v if type(v) is int and v >= 0 else None for v in (p, c, r)]
        except (KeyError, IndexError, TypeError, ValueError, AttributeError): return fail("invalid local response shape")
        # Only scalar metadata is logged, never provider-controlled response text or reasoning.
        logf.write(json.dumps({"model": h["model"], "prompt_tokens": p, "completion_tokens": c,
                               "reasoning_tokens": r, "reason": reason if reason in ("stop", "length") else None,
                               "num_ctx": num_ctx}) + "\n")
        # truncation first: a server that dropped part of the brief often also runs out of room for the answer
        if h.get("check_context", True):
            if p is None: return fail("server reported no prompt token count, so a truncated brief cannot be detected (set check_context false to accept)")
            if p < lower: return fail(f"context truncated: the server read {p} tokens, the brief has at least ~{lower}; raise the server's context (Ollama: OLLAMA_CONTEXT_LENGTH or the head's context field; LM Studio: lms load --context-length)")
        if reason == "length": return fail(f"answer cut before it finished ({c} tokens; the limit is max_output {maximum} or the server's context window)")
        if not content.strip(): return fail("empty local answer")
        with open(out, "w") as f: f.write(content.strip() + "\n")
        return "ok", p, c, r, None
    except urllib.error.HTTPError as e:
        detail = provider_error(e.read(65536).decode(errors="replace")) or "(no error message)"
        if secret: detail = detail.replace(secret, "[redacted]")
        detail = " ".join(detail.splitlines())[:300]
        return fail(f"HTTP {e.code}: {detail}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if is_socket_timeout(e):
            logf.write(f"TIMEOUT after {timeout}s\n")
        return fail(f"cannot reach {endpoint}: connection failed or timed out")
    except (ValueError, TypeError): return fail("invalid local response")
    finally:
        if slot is not None:
            unlock_file(slot); slot.close()


def call_command(h, prompt, out, logf, timeout, web=False, effort=None, cwd=None):
    error = ("error", None, None, None, None)
    try: os.unlink(out)
    except FileNotFoundError: pass
    out = os.path.abspath(out)
    argv = [os.path.expanduser(v) for v in h["command"]] + ["head", "--protocol", "1", "--mode",
            "factcheck" if web else "thinktank", "--model", h["model"], "--effort", effort or h.get("effort", "-"), "--out", out]
    with tempfile.TemporaryDirectory(prefix="thinktank-command-") as scratch:
        # newline="\n": the head reads the brief with the line ends it was given, on Windows too
        utf8 = {"encoding": "utf-8", "errors": "replace"} if WINDOWS else {}  # elsewhere: the locale, as before
        with open(os.path.join(scratch, "brief"), "w+", newline="\n", **utf8) as brief, \
                tempfile.TemporaryFile(mode="w+", **utf8) as stdout:
            brief.write(prompt); brief.seek(0)
            try:
                rc = run_in_group(argv, timeout, stdin=brief, stdout=stdout, stderr=logf, cwd=cwd or scratch, text=True)
            except OSError:
                logf.write("cannot start command head\n"); return error
            stdout.seek(0); lines = stdout.read().splitlines()
    if rc != 0:
        logf.write(f"TIMEOUT after {timeout}s\n" if rc == -1 else "command head unavailable (exit 3)\n" if rc == 3 else f"command exit {rc}\n")
        try: os.unlink(out)
        except FileNotFoundError: pass
        return error
    if not os.path.isfile(out) or not os.path.getsize(out):
        logf.write("command produced no answer\n"); return error
    last = next((line.strip() for line in reversed(lines) if line.strip()), "")
    fields = last.split(); tokens = (None, None, None, None)
    if len(fields) == 4:
        try:
            tokens = tuple(None if v == "-" else (float(v) if i == 3 else int(v)) for i, v in enumerate(fields))
            if any(v is not None and not math.isfinite(v) for v in tokens): raise ValueError()
            logf.write(" ".join(fields) + "\n")
        except ValueError: tokens = (None, None, None, None)
    return ("ok", *tokens)


def substitutes():
    for name, h in registry().items():
        if h["channel"] != "command" or not h.get("replaces"): continue
        if "status" in h:
            try:
                rc = run_in_group([os.path.expanduser(v) for v in h["status"]], 30,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError: continue
            if rc != 0: continue
        yield h["replaces"], name


def parse_version(v):
    m = re.fullmatch(r"(\d{1,9})\.(\d{1,9})\.(\d{1,9})", v) if isinstance(v, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


def latest_version():
    """The newest version on main, which is what `claude plugin update` installs: from the cache while it is under a day
    old, else one request. The attempt is recorded before the request, so neither a parallel run nor a failure repeats
    it today; where it cannot be recorded (OSError) there is no request at all."""
    base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "thinktank")
    cache = os.path.join(base, "update-check.json")

    def save(latest):
        tmp = f"{cache}.{os.getpid()}"
        with open(tmp, "w") as f: json.dump({"checked": time.time(), "latest": latest}, f)
        os.replace(tmp, cache)

    os.makedirs(base, exist_ok=True)
    with open(cache + ".lock", "a") as lock:
        lock_file(lock)
        try:
            with open(cache) as f: seen = json.load(f)
            known, age = seen.get("latest"), time.time() - seen["checked"]
        except Exception: known, age = None, UPDATE_EVERY
        if 0 <= age < UPDATE_EVERY: return known
        save(known)
    try:
        with urllib.request.urlopen(UPDATE_URL, timeout=UPDATE_DEADLINE) as r: known = json.loads(r.read(65536))["version"]
    except Exception: return known
    save(known)
    return known


def update_notice():
    if any(os.environ.get(v) for v in UPDATE_OFF): return None
    with open(os.path.join(HERE, "..", ".claude-plugin", "plugin.json")) as f: running = json.load(f)["version"]
    have = parse_version(running)
    if not have: return None
    latest = latest_version()
    new = parse_version(latest)
    if not new or new <= have: return None
    latest, running = (".".join(map(str, version)) for version in (new, have))
    return (f'thinktank {latest} is available (running: {running}). Reply "update thinktank" and Claude runs the update, '
            "or run it yourself: claude plugin marketplace update thinktank "
            "&& claude plugin update thinktank@thinktank, then restart Claude Code; if auto-update already fetched it, "
            "/reload-plugins is enough. Changes: https://github.com/tony8stark/thinktank/releases")


def update_check():
    """update_notice under one wall-clock deadline: a socket timeout covers neither DNS nor a response that trickles in.
    A daemon thread is simply abandoned at exit. Anything unexpected counts as no notice."""
    found = []

    def work():
        try: found.append(update_notice())
        except Exception: pass

    t = threading.Thread(target=work, daemon=True)
    t.start(); t.join(UPDATE_DEADLINE)
    return found[0] if found else None


CALLS = {"openrouter": call_openrouter, "opencode": call_opencode, "local": call_local, "command": call_command, "agy": call_agy}


def _main(a):
    if not a or a[0] in ("-h", "--help"): print(__doc__); return 0
    cmd = a[0]
    if cmd == "resolved-model":
        model = resolved_model(a[1]) if len(a) > 1 else None
        if model is not None: print(model)
        return 0
    if cmd == "failure-class":
        parser = argparse.ArgumentParser(prog="heads.py failure-class")
        parser.add_argument("log")
        parser.add_argument("--channel", choices=(*CLI_CHANNELS, "openrouter", "local", "command"))
        args = parser.parse_args(a[1:])
        print(failure_class(args.log, args.channel)); return 0
    if cmd == "answer-check":
        if len(a) != 2: raise RegistryError("usage: heads.py answer-check <answer-file>")
        try:
            with open(a[1], encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        print("empty" if not text.strip() else "refusal" if is_refusal(text) else "ok")
        return 0
    if cmd == "reminder":
        if len(a) != 2 or a[1] not in ("on", "off", "status"):
            raise RegistryError("usage: heads.py reminder on|off|status")
        return reminder(a[1])
    if cmd == "set":
        if len(a) != 3: raise RegistryError("set <name> <json-object-or-null>")
        set_head(a[1], a[2]); return 0
    if cmd in ("models", "check-models"):
        try: catalogue = openrouter_catalogue()
        except CatalogueError as e: print(e, file=sys.stderr); return 3
        if cmd == "models":
            for model, entry in sorted(catalogue.items()):
                text = (model + " " + str(entry.get("name", ""))).lower()
                if not all(word.lower() in text for word in a[1:]): continue
                print(model, entry.get("context_length") or "-", model_price(entry, "prompt"),
                      model_price(entry, "completion"), entry.get("expiration_date") or "-", sep="\t")
            return 0
        found = False
        listed = {m.split(":", 1)[1] for m in catalogue if ":" in m}  # :free, :batch are entries; :nitro, :online are not
        for name, h in registry().items():
            if h["channel"] != "openrouter": continue
            model = h["model"]
            base, _, suffix = model.partition(":")
            entry = catalogue.get(model) or (catalogue.get(base) if suffix not in listed else None)
            problem = "missing" if entry is None else "expires " + str(entry["expiration_date"]) if entry.get("expiration_date") else None
            if problem: print(name, model, problem, sep="\t"); found = True
        return 1 if found else 0
    if cmd == "panel":
        av = set(available())
        for name, h in registry().items():
            if "panel" in h and h["channel"] in av: print(f"{name}:{h['panel']}")
        return 0
    if cmd == "update-check":
        line = update_check()
        if line: print(line)
        return 0
    if cmd == "substitutes":
        for old, new in substitutes(): print(old + "\t" + new)
        return 0
    if cmd == "agy-run":
        parser = argparse.ArgumentParser(prog="heads.py agy-run")
        parser.add_argument("--timeout", type=int, required=True)
        parser.add_argument("--log", required=True); parser.add_argument("--cwd", required=True)
        parser.add_argument("argv", nargs=argparse.REMAINDER)
        args = parser.parse_args(a[1:])
        argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        if args.timeout <= 0 or not argv: parser.error("positive timeout and command required")
        with open(args.log, "w") as lf: rc, _ = run_agy(argv, args.timeout, lf, args.cwd)
        return 124 if rc == -1 else rc
    if cmd == "with-timeout":
        # thinktank.sh on Windows, where perl cannot make a process group that native programs obey
        if len(a) < 3 or not re.fullmatch(r"[1-9][0-9]*", a[1]):
            raise RegistryError("usage: heads.py with-timeout <seconds> command...")
        pidfile = os.environ.pop("THINKTANK_PGID", None)  # ours: a heads.py below must not write its own .child
        try: p = spawn_group(a[2:])
        except OSError as e: print(f"cannot start {a[2]}: {e}", file=sys.stderr); return 127
        try:
            if pidfile:
                with open(pidfile, "w", newline="\n") as f: f.write(str(os.getpid()) + "\n")  # bash reads it: no \r
            try: return p.wait(timeout=int(a[1]))
            except subprocess.TimeoutExpired:
                kill_tree(p); return 142
        except BaseException:
            kill_tree(p); raise
        finally:
            if pidfile:
                try: os.unlink(pidfile)
                except OSError: pass
    if cmd == "available":
        try: registry()
        except RegistryError as e: print(f"warning: {e}", file=sys.stderr)
        print("\n".join(available())); return 0
    if cmd == "list":
        av = set(available())
        for n, h in registry().items():
            print(f"{n}\t{h['channel']}\t{h['model']}\t{h.get('effort', '-')}\t{h.get('family', '?')}\t"
                  f"web={'yes' if h.get('web') else 'no'}\t{'available' if h['channel'] in av else 'missing'}"
                  + (f"\tpanel={h['panel']}" if "panel" in h else ""))
        return 0
    if cmd == "model":
        h = registry().get(a[1]) if len(a) > 1 else None
        if not h: return 1
        print(h["channel"], h["model"], h.get("effort", "-")); return 0
    if cmd == "fallback":
        heads = registry()
        if len(a) != 2 or a[1] not in heads: return 1
        for name in fallback_chain(a[1], heads):
            h = heads[name]
            print(name, h["channel"], h["model"], h.get("effort", "-"))
        return 0
    if cmd == "agy-project":
        parser = argparse.ArgumentParser(prog="heads.py agy-project")
        parser.add_argument("name"); parser.add_argument("folder")
        parser.add_argument("--grant", action="append", default=[])
        args = parser.parse_args(a[1:])
        status, message = ensure_agy_project(args.name, args.grant, args.folder)
        print(message); return 1 if status == "error" else 0
    if cmd == "call":
        parser = argparse.ArgumentParser(prog="heads.py call")
        for field in ("name", "brief", "out", "log"): parser.add_argument(field)
        parser.add_argument("--timeout", type=int, default=900)
        parser.add_argument("--effort"); parser.add_argument("--web", action="store_true")
        parser.add_argument("--cwd")
        parser.add_argument("--queue-timeout", type=int)
        parser.add_argument("--agy-project")
        args = parser.parse_args(a[1:])
        if args.timeout <= 0: parser.error("--timeout must be positive")
        if args.queue_timeout is not None and args.queue_timeout <= 0: parser.error("--queue-timeout must be positive")
        h = registry().get(args.name)
        if not h or h["channel"] not in CALLS: print(f"not a head heads.py runs (agy, openrouter, opencode, local, command): {args.name}", file=sys.stderr); return 2
        kw = {"cwd": args.cwd} if h["channel"] in ("agy", "opencode", "command") else {}
        if h["channel"] == "agy":
            if not args.agy_project:
                print("agy heads require --agy-project NAME", file=sys.stderr); return 2
            kw["project"] = args.agy_project
        if h["channel"] == "local": kw["queue_timeout"] = args.queue_timeout
        with open(args.log, "w", encoding="utf-8") as lf, open(args.brief, encoding="utf-8") as bf:
            st, p, c, r, cost = CALLS[h["channel"]](h, bf.read(), args.out, lf, args.timeout, args.web, args.effort, **kw)
        print(*["-" if v is None else v for v in (p, c, r, cost)])
        return 0 if st == "ok" else 1
    print(__doc__, file=sys.stderr); return 2


def main(a):
    try: return _main(a)
    except RegistryError as e:
        print(e, file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
