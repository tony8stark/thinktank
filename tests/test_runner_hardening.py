"""Offline runner and registry regressions, with isolated HOME and fake CLIs."""
import io, json, os, signal, subprocess, sys, time, threading, http.server
import pytest
from test_heads import load, fake_bin, clean_path, RUNNER, SCRIPTS


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('THINKTANK_HEADS', str(tmp_path / 'heads.json'))
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    return dict(os.environ, PATH=clean_path(tmp_path))


def run(tmp_path, env, spec='sol:1', text='brief', args=None):
    brief = tmp_path / 'input.md'; brief.write_bytes(text.encode())   # bytes: text mode would add \r on Windows
    return subprocess.run(['bash', RUNNER, str(tmp_path / 'run'), str(brief), '--heads', spec] + (args or []),
                          env=env, capture_output=True, text=True, timeout=20)


def meta(tmp_path, head):
    return json.loads((tmp_path / f'run/out/{head}-1.meta.json').read_text())


def cli(env, *args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, 'heads.py'), *args], env=env,
                          capture_output=True, text=True)


@pytest.mark.parametrize('args', [[], ['one']])
def test_usage(env, args):
    p = subprocess.run(['bash', RUNNER, *args], env=env, capture_output=True, text=True)
    assert p.returncode == 2 and len(p.stderr.splitlines()) == 1 and 'usage' in p.stderr.lower()


@pytest.mark.parametrize('spec', ['', ',', '\n', 'sol:1\nnope:1', 'sol:0', 'sol:-1', 'sol:no', 'sol:01', 'sol:1,sol:1', 'sol:1,', ',sol:1'])
def test_invalid_spec(tmp_path, env, spec):
    p = run(tmp_path, env, spec)
    assert p.returncode == 2 and not (tmp_path / 'run').exists()
    if spec == 'sol:1,sol:1': assert 'sol:2' in p.stderr


# an unknown channel is skipped with a warning instead (test_user_head_with_unknown_channel_is_skipped_not_fatal)
@pytest.mark.parametrize('entry', [{'channel': 'codex', 'model': ''},
    {'channel': 'codex', 'model': 'm', 'effort': 1}, {'channel': 'codex', 'model': 'm', 'web': 'yes'}, []])
def test_registry_invalid_entry(tmp_path, env, entry):
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'bad': entry}}))
    for args in [('list',), ('model', 'bad'), ('call', 'bad', 'b', 'o', 'l')]:
        p = cli(env, *args)
        assert p.returncode == 2 and 'heads.json' in p.stderr and 'bad' in p.stderr and 'Traceback' not in p.stderr
    assert run(tmp_path, env, 'bad:1').returncode == 2
    assert not (tmp_path / 'run').exists()


@pytest.mark.parametrize('data', ['{', '{"heads": []}', '{"heads":{"../bad":null}}'])
def test_broken_registry_available(tmp_path, env, data):
    (tmp_path / 'heads.json').write_text(data)
    assert cli(env, 'list').returncode == 2
    p = cli(env, 'available')
    assert p.returncode == 0 and 'agent' in p.stdout and 'warning' in p.stderr.lower()


def test_retry_and_different_brief(tmp_path, env):
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', 'while [ $# -gt 0 ]; do [ "$1" = -o ] && echo fresh > "$2"; shift; done'))
    assert run(tmp_path, env).returncode == 0
    assert 'skip sol-1' in run(tmp_path, env).stdout
    p = run(tmp_path, env, text='different')
    assert p.returncode == 2 and 'run dir already holds a different brief; use a new run dir' in p.stderr
    assert (tmp_path / 'run/brief.md').read_text() == 'brief'
    (tmp_path / 'run/out/sol-1.md').unlink()
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', 'exit 0'))
    assert run(tmp_path, env).returncode == 1
    assert meta(tmp_path, 'sol')['status'] == 'error'
    assert not (tmp_path / 'run/tmp/sol-1/answer.md').exists()


def agy_env(tmp_path, env, diagnostic=''):
    (tmp_path / '.gemini/config/projects').mkdir(parents=True)
    body = '''if [ "$1" = models ]; then echo gemini-4-neon-high; exit; fi
if [ "$1" = --help ]; then echo "legacy agy"; exit; fi
python3 - "$@" <<'INNER'
import json,os,sys
print(json.dumps({'response': 'auto-denied ' + os.getcwd() + ' ' + ' '.join(sys.argv[1:])}))
INNER
''' + diagnostic
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'agy', body))
    return env


def test_agy_project_cwd_and_response(tmp_path, env):
    agy_env(tmp_path, env)
    p = run(tmp_path, env, 'gemini:1')
    assert p.returncode == 0, p.stdout + p.stderr
    answer = (tmp_path / 'run/out/gemini-1.md').read_text()
    assert '--project thinktank' in answer and str(tmp_path / 'run/tmp/gemini-1') in answer


@pytest.mark.parametrize('diagnostic', ['echo auto-denied', 'echo "no output produced"'])
def test_agy_diagnostics_fail(tmp_path, env, diagnostic):
    agy_env(tmp_path, env, diagnostic)
    assert run(tmp_path, env, 'gemini:1').returncode == 1
    assert not (tmp_path / 'run/out/gemini-1.md').exists()


def test_agy_missing_setup_other_heads_run(tmp_path, env):
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'agy', 'if [ "$1" = models ]; then echo gemini-4-neon-high; else echo SHOULD-NOT-RUN; fi'),
                             fake_bin(tmp_path, 'codex', 'while [ $# -gt 0 ]; do [ "$1" = -o ] && echo ok > "$2"; shift; done'))
    assert run(tmp_path, env, 'gemini:1,sol:1').returncode == 1
    assert 'agy not set up' in (tmp_path / 'run/log/gemini-1.log').read_text()
    assert meta(tmp_path, 'sol')['status'] == 'ok'


@pytest.mark.parametrize('head,channel', [('gemini', 'agy'), ('oc', 'opencode')])
def test_argv_size(tmp_path, env, head, channel):
    if channel == 'agy': agy_env(tmp_path, env)
    else: (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'oc': {'channel': channel, 'model': 'm'}}}))
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', 'while [ $# -gt 0 ]; do [ "$1" = -o ] && echo ok > "$2"; shift; done'), env['PATH'])
    assert run(tmp_path, env, head + ':1,sol:1', 'x' * 100001).returncode == 1
    assert meta(tmp_path, 'sol')['status'] == 'ok'
    assert meta(tmp_path, head)['failure'] == 'too_large'
    message = 'brief too large for argv: 100001 bytes'
    if channel == 'agy': message += ' (this agy has no --input-format: update agy)'
    assert (tmp_path / f'run/log/{head}-1.log').read_text() == message + '\n'


def test_agy_project_helper(tmp_path, env):
    m = load(env); folder = str(tmp_path / 'scope')
    assert m.ensure_agy_project('thinktank', [], folder)[0] == 'error'
    projects = tmp_path / '.gemini/config/projects'; projects.mkdir(parents=True)
    assert m.ensure_agy_project('thinktank', [], folder)[0] == 'created'
    path = next(projects.glob('*.json')); d = json.loads(path.read_text())
    assert d['permissionGrants']['permissionGrants']['allow'] == [] and os.path.isdir(folder)
    d['permissionGrants']['permissionGrants']['allow'] = ['*']; path.write_text(json.dumps(d))
    assert m.ensure_agy_project('thinktank', [], folder)[0] == 'repaired'
    assert m.ensure_agy_project('thinktank', [], folder)[0] == 'present'
    d = json.loads(path.read_text()); d['projectResources'] = {}; path.write_text(json.dumps(d))
    assert m.ensure_agy_project('thinktank', [], folder)[0] == 'repaired'
    assert cli(env, 'agy-project', 'thinktank', folder, '--grant', 'read_url(*)').returncode == 0


@pytest.mark.parametrize('args', [[], ['sol'], ['sol','b','o','l','--timeout','bad'], ['sol','b','o','l','--timeout']])
def test_call_usage(env, args):
    p = cli(env, 'call', *args)
    assert p.returncode == 2 and 'usage:' in p.stderr and 'Traceback' not in p.stderr


def alive(pid):
    if os.name == 'nt':
        import ctypes
        k = ctypes.WinDLL('kernel32'); k.OpenProcess.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]; k.CloseHandle.argtypes = [ctypes.c_void_p]
        for _ in range(100):
            h = k.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
            if not h: return False
            running = k.WaitForSingleObject(h, 0) == 258  # WAIT_TIMEOUT
            k.CloseHandle(h)
            if not running: return False
            time.sleep(.02)
        return True
    for _ in range(100):
        try: os.kill(pid, 0)
        except ProcessLookupError: return False
        if sys.platform.startswith('linux'):
            try:
                with open(f'/proc/{pid}/stat') as f:
                    if f.read().rsplit(')', 1)[1].split()[0] == 'Z': return False
            except FileNotFoundError: return False
        time.sleep(.02)
    return True


def force_kill(pid):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True); return
    try: os.kill(pid, signal.SIGKILL)
    except ProcessLookupError: pass


def wait_file(path):
    for _ in range(100):
        if path.exists() and path.read_text().strip(): return int(path.read_text())
        time.sleep(.05)
    pytest.fail('child did not start')


def test_group_kills_ignoring_grandchild(tmp_path, env):
    m = load(env); pidfile = tmp_path / 'pid'
    grandchild = ("import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);open(" + repr(str(pidfile))
                  + ",'w').write(str(os.getpid()));time.sleep(60)")
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c'," + repr(grandchild) + "]); time.sleep(60)"
    try:
        assert m.run_in_group([sys.executable, '-c', code], 1) == -1
        pid = wait_file(pidfile)
        assert not alive(pid)
    finally:
        if pidfile.exists():
            force_kill(int(pidfile.read_text()))


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize("channel", ["codex", "opencode"])
def test_runner_term_kills_child(tmp_path, env, sig, channel):
    pidfile = tmp_path / 'pid'
    env['PIDFILE'] = str(pidfile)
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, channel, '[ "$1" = --version ] && { echo "opencode v2.1.4"; exit 0; }; echo $$ > "$PIDFILE"; trap "" TERM; exec sleep 60'))
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'sleeper': {'channel':channel, 'model':'m'}}}))
    brief = tmp_path / 'input.md'; brief.write_text('brief')
    p = subprocess.Popen(['bash', RUNNER, str(tmp_path / 'run'), str(brief), '--heads', 'sleeper:1'], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        pid = wait_file(pidfile); p.send_signal(sig); p.wait(timeout=10)
        assert not alive(pid)
    finally:
        p.kill() if p.poll() is None else None
        if pidfile.exists():
            force_kill(int(pidfile.read_text()))


def test_opencode_cwd_and_error(tmp_path, env, monkeypatch):
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'opencode', '[ "$1" = --version ] && { echo "1.19.5"; exit 0; }; pwd; exit "${FAIL:-0}"'))
    monkeypatch.setenv('PATH', env['PATH']); m = load(env)
    out = tmp_path / 'answer'
    with open(tmp_path / 'log', 'w') as log:
        assert m.call_opencode({'model':'m'}, 'hi', out, log, 5)[0] == 'ok'
    assert out.read_text().strip() != os.getcwd()
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'oc': {'channel':'opencode','model':'m'}}}))
    env['FAIL'] = '1'
    assert run(tmp_path, env, 'oc:1').returncode == 1
    assert not (tmp_path / 'run/out/oc-1.md').exists()
    env['FAIL'] = '0'
    assert run(tmp_path, env, 'oc:1').returncode == 0
    printed = (tmp_path / 'run/out/oc-1.md').read_text().strip()   # the fake's `pwd`: /c/Users/... under Git Bash
    if os.name == 'nt': printed = subprocess.run(['bash', '-c', 'cygpath -w "$1"', 'bash', printed], capture_output=True, text=True).stdout.strip()
    assert printed == str(tmp_path / 'run/tmp/oc-1')


@pytest.mark.parametrize('url', ['http://example.com', 'file:///tmp/foo', 'ftp://localhost', 'http://127.0.0.1.evil.test'])
def test_openrouter_url_refused(tmp_path, env, url, monkeypatch):
    m = load(env); m.OPENROUTER_URL = url
    def forbidden(*a, **kw): pytest.fail('request sent')
    monkeypatch.setattr(m.urllib.request, 'urlopen', forbidden)
    log = io.StringIO()
    assert m.call_openrouter({'model':'m'}, 'hi', tmp_path / 'out', log, 1)[0] == 'error'
    assert 'URL' in log.getvalue()


@pytest.mark.parametrize('response', [[], {}, {'choices':[],'usage':{}}, {'choices':[{'message':{'content':123}}],'usage':{}},
    {'choices':[{'message':{'content':'answer'}}],'usage':[]}, {'choices':[{'message':{'content':'answer'}}],'usage':{'completion_tokens_details':[]}}])
def test_bad_openrouter_response(tmp_path, env, response):
    m = load(env); m.OPENROUTER_URL = 'http://127.0.0.1:1234'
    from unittest.mock import patch
    with patch.object(m.urllib.request, 'urlopen', return_value=io.StringIO(json.dumps(response))):
        log = io.StringIO()
        assert m.call_openrouter({'model':'m'}, 'hi', tmp_path / 'out', log, 2)[0] == 'error'
        assert 'response' in log.getvalue().lower()


@pytest.mark.parametrize('args', [['--topic'], ['--agent-tokens'], ['--agent-tokens','sol=oops,opus=2']])
def test_ledger_flags(tmp_path, env, args):
    env['THINKTANK_LEDGER'] = str(tmp_path / 'ledger.jsonl')
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS,'ledger.py'), str(tmp_path / 'run'), *args], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    if args[-1] == 'sol=oops,opus=2': assert 'warning' in p.stderr.lower()


def test_call_nonzero_removes_partial_answer(tmp_path, env):
    import shlex
    body = '''if [ "$2" = call ]; then
  echo partial > "$5"; echo '1 2 3 4'; exit 7
fi
exec ''' + shlex.quote(sys.executable) + ' "$@"'
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'python3', body))
    p = run(tmp_path, env, 'or-gpt:1')
    assert p.returncode == 1 and meta(tmp_path, 'or-gpt')['status'] == 'error'
    assert not (tmp_path / 'run/out/or-gpt-1.md').exists()


def test_openrouter_http500_runner(tmp_path, env):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(500); self.end_headers(); self.wfile.write(b'failed')
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        env['OPENROUTER_URL'] = f'http://127.0.0.1:{srv.server_port}'
        env['OPENROUTER_API_KEY'] = 'test-only'
        assert run(tmp_path, env, 'or-gpt:1').returncode == 1
        assert 'HTTP 500' in (tmp_path / 'run/log/or-gpt-1.log').read_text()
        assert not (tmp_path / 'run/out/or-gpt-1.md').exists()
    finally: srv.shutdown(); srv.server_close()


def test_openrouter_log_allowlist(tmp_path, env):
    from unittest.mock import patch
    m = load(env); m.OPENROUTER_URL = 'https://example.com/completions'
    response = {'id':'id', 'model':'m', 'provider':'p', 'usage':{'completion_tokens_details':None}, 'private':'excluded',
                'choices':[{'message':{'content':'answer'}}]}
    log = io.StringIO()
    with patch.object(m.urllib.request, 'urlopen', return_value=io.StringIO(json.dumps(response))):
        assert m.call_openrouter({'model':'m'}, 'hi', tmp_path / 'out', log, 2)[0] == 'ok'
    assert set(json.loads(log.getvalue())) == {'id','model','provider','usage'}


def test_failed_meta_is_retried(tmp_path, env):
    out = tmp_path / 'run/out'; out.mkdir(parents=True)
    (out / 'sol-1.md').write_text('partial')
    (out / 'sol-1.meta.json').write_text(json.dumps({'status':'error'}))
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', 'exit 0'))
    assert run(tmp_path, env).returncode == 1
    assert not (out / 'sol-1.md').exists()


def test_group_exception_cleanup(tmp_path, env, monkeypatch):
    m = load(env)
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
    def fail(**kwargs): raise RuntimeError('interrupted')
    monkeypatch.setattr(p, 'communicate', fail)
    monkeypatch.setattr(m.subprocess, 'Popen', lambda *a, **kw: p)
    with pytest.raises(RuntimeError, match='interrupted'): m.run_in_group(['unused'], 10)
    assert p.poll() is not None


def test_relative_runner_uses_absolute_registry_path(tmp_path, env):
    import shlex
    body = 'case "$1" in /*|[A-Za-z]:*|-|-c) ;; *) echo "relative helper path" >&2; exit 9;; esac\nexec ' + shlex.quote(sys.executable) + ' "$@"'
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'python3', body))
    brief = tmp_path / 'brief.md'; brief.write_text('brief')
    p = subprocess.run(['bash', 'scripts/thinktank.sh', str(tmp_path / 'run'), str(brief), '--heads', 'opus:1'],
                       cwd=os.path.dirname(SCRIPTS), env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def read_log(log):
    log.flush(); log.seek(0); return log.read()


def command_script(tmp_path, body):
    path = tmp_path / 'command-head'
    path.write_text('#!' + sys.executable + '\n' + body + '\n'); path.chmod(0o700)
    return str(path)


@pytest.mark.parametrize('tail,want', [('11 3 2 0.25', (11, 3, 2, .25)), ('not tokens', (None,) * 4)])
def test_command_protocol(tmp_path, env, tail, want):
    m = load(env)
    path = command_script(tmp_path, "import json,sys,os\na=sys.argv[1:]\nassert a[:3] == ['head','--protocol','1']\n"
        "out=a[a.index('--out')+1]\nopen(out,'w').write(json.dumps({'argv':a,'stdin':sys.stdin.read(),'cwd':os.getcwd()}))\n"
        "print('stdout must stay private')\nprint(" + repr(tail) + ")")
    out = tmp_path / 'out'; out.write_text('stale'); log = open(tmp_path / 'command.log', 'w+')
    result = m.call_command(dict(command=[path], model='custom', effort='low'), 'THE BRIEF', out, log, 3, web=True, effort='high', cwd=str(tmp_path))
    assert result == ('ok', *want)
    data = json.loads(out.read_text()); a = data['argv']
    assert a[a.index('--mode')+1] == 'factcheck' and a[a.index('--model')+1] == 'custom'
    assert a[a.index('--effort')+1] == 'high' and data['stdin'] == 'THE BRIEF' and data['cwd'] == str(tmp_path)
    assert 'stdout must stay private' not in read_log(log) and ('not tokens' not in read_log(log))


@pytest.mark.parametrize('code,needle', [(0, 'no answer'), (3, 'unavailable'), (7, 'command exit 7')])
def test_command_failures_remove_stale(tmp_path, env, code, needle):
    m = load(env); path = command_script(tmp_path, f'raise SystemExit({code})')
    out = tmp_path / 'out'; out.write_text('stale'); log = open(tmp_path / 'command.log', 'w+')
    assert m.call_command(dict(command=[path], model='m'), 'brief', out, log, 2)[0] == 'error'
    assert needle in read_log(log) and not out.exists()


def test_command_timeout_kills_descendant(tmp_path, env):
    m = load(env); pidfile = tmp_path / 'pid'
    path = command_script(tmp_path, "import subprocess,time\nsubprocess.Popen([" + repr(sys.executable) + ", '-c', "
        + repr("import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);open(" + repr(str(pidfile)) + ",'w').write(str(os.getpid()));time.sleep(60)") + "])\ntime.sleep(60)")
    log = open(tmp_path / 'command.log', 'w+')
    try:
        assert m.call_command(dict(command=[path], model='m'), 'brief', tmp_path / 'out', log, 1)[0] == 'error'
        assert 'TIMEOUT after 1s' in read_log(log) and not alive(wait_file(pidfile))
    finally:
        if pidfile.exists():
            force_kill(int(pidfile.read_text()))


@pytest.mark.parametrize('status,want', [(None, True), (0, True), (1, False)])
def test_substitutes(tmp_path, env, status, want):
    h = dict(channel='command', model='m', command=[sys.executable], replaces='sol')
    if status is not None: h['status'] = [sys.executable, '-c', f'raise SystemExit({status})']
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'replacement': h}}))
    p = cli(env, 'substitutes')
    assert p.returncode == 0 and p.stdout == ('sol\treplacement\n' if want else '')


def test_agy_answer_hang_guard_runner(tmp_path, env):
    agy_env(tmp_path, env, 'sleep 60')
    env['THINKTANK_AGY_GRACE'] = '1'
    start = time.monotonic(); p = run(tmp_path, env, 'gemini:1', args=['--timeout', '10'])
    assert p.returncode == 0 and time.monotonic() - start < 8, p.stdout + p.stderr
    assert 'agy printed its answer but did not exit; stopped after 1s' in (tmp_path / 'run/log/gemini-1.log').read_text()


def test_agy_no_answer_times_out(tmp_path, env):
    m = load(env); log = io.StringIO()
    pgid = tmp_path / 'pgid'; os.environ['THINKTANK_PGID'] = str(pgid)
    try:
        rc, raw = m.run_agy([sys.executable, '-c', 'import time;print("waiting",flush=True);time.sleep(60)'], .3, log, str(tmp_path))
        assert rc == -1 and raw == 'waiting\n' and 'TIMEOUT' in log.getvalue()
        assert not (tmp_path / 'pgid.child').exists()
    finally: os.environ.pop('THINKTANK_PGID', None)


def test_runner_command_head(tmp_path, env):
    path = command_script(tmp_path, "import sys\na=sys.argv\nassert a[a.index('--mode')+1]=='thinktank'\nopen(a[a.index('--out')+1],'w').write(sys.stdin.read())\nprint('8 2 - -')")
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'cmd': dict(channel='command', model='m', command=[path])}}))
    p = run(tmp_path, env, 'cmd')
    assert p.returncode == 0 and 'THINKTANK DONE ok=1 error=0' in p.stdout, p.stdout + p.stderr
    assert meta(tmp_path, 'cmd')['channel'] == 'command' and meta(tmp_path, 'cmd')['prompt_tok'] == 8


def test_runner_local_queue_budget(tmp_path, env):
    import shlex
    # Exercise Bash 3.2 wiring without opening a network connection.
    body = '''if [ "$2" = call ]; then
  case " $* " in *" --queue-timeout 6 "*) ;; *) exit 8;; esac
  echo answer > "$5"; echo '8 2 - -'; exit 0
fi
exec ''' + shlex.quote(sys.executable) + ' "$@"'
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'python3', body))
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'loc': dict(channel='local', model='m', backend='ollama')}}))
    p = run(tmp_path, env, 'loc', args=['--timeout', '2'])
    assert p.returncode == 0 and meta(tmp_path, 'loc')['channel'] == 'local', p.stdout + p.stderr


def test_agy_exited_wrapper_cleans_pipe_holder(tmp_path, env):
    m = load(env); pidfile = tmp_path / 'pid'
    code = ("import subprocess,json\nsubprocess.Popen([" + repr(sys.executable) + ",'-c',"
            + repr("import os,time;open(" + repr(str(pidfile)) + ",'w').write(str(os.getpid()));time.sleep(60)")
            + "])\nprint(json.dumps({'response':'answer'}),flush=True)")
    try:
        rc, raw = m.run_agy([sys.executable, '-c', code], 3, io.StringIO(), str(tmp_path), grace=.3)
        assert rc == 0 and json.loads(raw)['response'] == 'answer'
        assert not alive(wait_file(pidfile))
    finally:
        if pidfile.exists():
            force_kill(int(pidfile.read_text()))


def test_codex_head_runs_without_the_users_notify_hook(tmp_path, env):
    # The Codex desktop app sets `notify` to its Computer Use helper; run from a head, it makes macOS ask the user
    # to let "claude" control "Codex Computer Use".
    log = tmp_path / 'argv'
    env['ARGV_LOG'] = str(log)
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex',
        'printf "%s\\n" "$@" > "$ARGV_LOG"; while [ $# -gt 0 ]; do [ "$1" = -o ] && OUT="$2"; shift; done; echo answer > "$OUT"'))
    p = run(tmp_path, env)
    assert p.returncode == 0, p.stdout + p.stderr
    argv = log.read_text().splitlines()
    assert argv[0] == 'exec' and any(a == '-c' and b == 'notify=[]' for a, b in zip(argv, argv[1:]))


STREAM_AGY = r'''
import json, os, re, sys, time
from pathlib import Path

a = sys.argv[1:]
models = ('gemini-4-neon-high', 'gemini-4-hydrogen-high', 'gemini-3.8-flash-high')
if a == ['models']:
    print(os.getenv('CATALOGUE', '\n'.join(models)), flush=True)
    if os.getenv('CATALOGUE_HANG'):
        time.sleep(10)
    sys.exit(int(os.getenv('CATALOGUE_EXIT', '0')))
if a == ['--help']:
    print('--input-format', file=sys.stderr)
    sys.exit()
assert a[:2] == ['--project', 'thinktank']
assert a[2:] == ['--model', a[3], '--input-format', 'stream-json',
                  '--output-format', 'stream-json', '--print-timeout', a[-2], '-p=']
with open('calls', 'a') as f:
    print(a[3], file=f)
lines = [json.loads(line) for line in sys.stdin]
recovered = []
for i, event in enumerate(lines, 1):
    assert event['event'] == 'user' and event['message']['role'] == 'user'
    s = event['message']['content']
    if len(lines) > 1:
        header, s = s.split('\n\n', 1)
        assert header.startswith(f'[Part {i} of {len(lines)} of one document. ')
        if i < len(lines):
            assert header.endswith('More parts follow. Do not answer yet: reply with the single word OK.]')
        else:
            assert header.endswith('This is the last part. Now answer the document as a whole.]')
    assert len(s.encode('utf-8')) <= 150000
    recovered.append(s)
Path('received').write_bytes(''.join(recovered).encode('utf-8'))
def event(name, **data):
    print(json.dumps(dict(event=name, **data)), flush=True)
event('init', private='private init quota')
event('step_update', step_update={'text_delta': 'private delta quota'})
mode = os.getenv('MODE', '')
if mode.startswith('step-'):
    step_type = 'agent_response' if mode == 'step-response' else 'tool_call'
    text = 'no output produced' if mode == 'step-empty' else 'auto-denied'
    event('step_update', step_update={'step_type': step_type, 'text_delta': 'private ' + text})
if mode == 'quota-all' or (mode in ('quota', 'missing-model', 'other') and a[3] == models[0]):
    error = {'quota': 'Individual quota reached.', 'quota-all': 'Individual quota reached.',
             'missing-model': 'Invalid model selection', 'other': 'Unexpected disconnect'}[mode]
    event('result', result={'status':'ERROR', 'response':'', 'error':error, 'usage':{'input_tokens':7}})
    sys.exit(1)
if mode == 'stderr':
    print('auto-denied by project policy', file=sys.stderr)
for i in range(len(lines) - (mode == 'short')):
    response = 'auto-denied in the answer' if i == len(lines)-1 else 'OK'
    if mode == 'ack':
        response = os.environ['ACK']
    result = {'status':'SUCCESS', 'response':response, 'usage':{'input_tokens':i+10, 'output_tokens':3, 'thinking_tokens':2}}
    if mode == 'usage-absent':
        del result['usage']
    elif mode == 'usage-null':
        result['usage'] = None
    elif mode == 'usage-invalid':
        result['usage'] = []
    event('result', result=result)
    if i == 0 and len(lines) > 1 and mode == 'hang':
        time.sleep(.5)
if mode == 'hang':
    time.sleep(60)
'''


def stream_agy(tmp_path, env):
    import shlex
    (tmp_path / '.gemini/config/projects').mkdir(parents=True)
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'agy', 'exec ' + shlex.quote(sys.executable)
                                              + ' -c ' + shlex.quote(STREAM_AGY) + ' "$@"'))
    return tmp_path / 'run/tmp/gemini-1'


@pytest.mark.parametrize('prompt', ['abc\n' * 45000, 'абв🙂\r\n' * 33333 + 'tail'], ids=['180k', '400k-multibyte'])
def test_agy_stream_preserves_large_brief(tmp_path, env, prompt):
    scratch = stream_agy(tmp_path, env)
    result = run(tmp_path, env, 'gemini', prompt)
    assert result.returncode == 0, result.stdout + result.stderr
    expected = prompt.replace('\r\n', '\n').encode()
    received = (scratch / 'received').read_bytes()
    assert len(received) == len(expected) and received == expected, 'brief changed on the way'   # no diff of 400 KB
    data = meta(tmp_path, 'gemini')
    assert data['prompt_tok'] == 9 + (len(expected) + 149999) // 150000
    assert data['completion_tok'] == 3 and data['reasoning_tok'] == 2
    assert (tmp_path / 'run/out/gemini-1.md').read_text() == 'auto-denied in the answer\n'
    log = (tmp_path / 'run/log/gemini-1.log').read_text()
    assert 'private init' not in log and 'private delta' not in log and 'auto-denied in the answer' not in log


@pytest.mark.parametrize('mode', ['short', 'stderr', 'hang'])
def test_agy_stream_result_handling(tmp_path, env, mode):
    stream_agy(tmp_path, env)
    env.update(MODE=mode, THINKTANK_AGY_GRACE='0.2')
    result = run(tmp_path, env, 'gemini', 'x' * 180000, ['--timeout', '4'])
    want = 0 if mode == 'hang' else 1
    assert result.returncode == want, result.stdout + result.stderr
    log = (tmp_path / 'run/log/gemini-1.log').read_text()
    if mode == 'hang':
        assert 'stopped after 0.2s' in log
    elif mode == 'stderr':
        assert 'auto-denied by project policy' in log
    assert (tmp_path / 'run/out/gemini-1.md').exists() == (want == 0)


@pytest.mark.parametrize('mode,count,want,reason', [('quota', 2, 0, 'quota'), ('other', 1, 1, None),
    ('quota-all', 3, 1, 'quota'), ('missing-model', 2, 0, 'missing_model')])
def test_runner_fallback(tmp_path, env, mode, count, want, reason):
    scratch = stream_agy(tmp_path, env)
    env['MODE'] = mode
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == want, result.stdout + result.stderr
    calls = (scratch / 'calls').read_text().splitlines()
    assert len(calls) == count
    data = meta(tmp_path, 'gemini')
    assert data['model'] == calls[-1] and data['channel'] == 'agy'
    attempt = tmp_path / 'run/log/gemini-1.attempt1.log'
    if count == 1:
        assert 'requested_head' not in data and not attempt.exists()
    else:
        name = 'gemini-hydrogen' if count == 2 else 'gemini-flash'
        assert data['requested_head'] == 'gemini' and data['requested_model'] == calls[0]
        assert data['fallback_reason'] == reason and data['attempts'] == count
        assert ('Individual quota reached.' if reason == 'quota' else 'Invalid model selection') in attempt.read_text()
        if want == 0:
            assert data['answered_by'] == name
            assert f'(fallback: {name}, {reason})' in result.stdout
        else:
            logs = tmp_path / 'run/log'
            assert 'answered_by' not in data
            assert sorted(p.name for p in logs.glob('gemini-1.attempt*.log')) == [
                f'gemini-1.attempt{i}.log' for i in range(1, count)]
            assert 'Individual quota reached.' in (logs / 'gemini-1.log').read_text()
            assert data['prompt_tok'] == 7


@pytest.mark.parametrize('offered,want', [('gemini-3.8-flash-high', 0), ('unrelated', 3)])
def test_runner_fallback_catalogue(tmp_path, env, offered, want):
    scratch = stream_agy(tmp_path, env)
    env['CATALOGUE'] = offered
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == want, result.stdout + result.stderr
    if want == 3:
        assert not (tmp_path / 'run').exists()
        assert all(v in result.stderr for v in ('gemini', 'gemini-4-neon-high', 'gemini-4-hydrogen-high', 'gemini-3.8-flash-high', offered))
    else:
        assert sum(line.startswith('NOTE:') for line in result.stderr.splitlines()) == 1
        assert (scratch / 'calls').read_text().splitlines() == [offered]
        data = meta(tmp_path, 'gemini')
        assert data['fallback_reason'] == 'missing_model' and data['attempts'] == 3


@pytest.mark.parametrize('channel,value', [('agy', ['bad']), ('agy', ['sol', 'sol']),
    ('agy', ['a', 'b', 'c', 'd']), ('agy', 'sol'), ('agy', []), ('agy', ['INVALID']), ('agy', [123]),
    ('agent', ['sol']), ('command', ['sol'])])
def test_invalid_fallback_registry(tmp_path, env, channel, value):
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {
        'bad': {'channel': channel, 'model': 'm', 'fallback': value, **({'command': [sys.executable]} if channel == 'command' else {})}}}))
    p = cli(env, 'model', 'bad')
    assert p.returncode == 2 and 'fallback' in p.stderr


def test_fallback_registry_round_trip(tmp_path, env):
    m = load(env)
    defaults = m.registry()
    assert defaults['gemini']['fallback'] == ['gemini-hydrogen', 'gemini-flash']
    for h in defaults.values():
        assert all(defaults[t]['channel'] == h['channel'] for t in h.get('fallback', []))
    assert cli(env, 'set', 'gemini', '{"fallback": ["gemini-flash"]}').returncode == 0
    assert m.registry()['gemini']['fallback'] == ['gemini-flash']
    registry = tmp_path / 'heads.json'
    data = json.loads(registry.read_text())
    data['heads']['cmd'] = dict(channel='command', model='m', command=[sys.executable])
    registry.write_text(json.dumps(data))
    p = cli(env, 'set', 'gemini', '{"fallback": ["unknown", "opus", "cmd"]}')
    assert p.returncode == 0
    assert p.stderr.splitlines() == [
        f"warning: fallback '{name}' of 'gemini' is not a usable head and will be skipped"
        for name in ('unknown', 'opus', 'cmd')]
    assert m.registry()['gemini']['fallback'] == ['unknown', 'opus', 'cmd']
    assert cli(env, 'fallback', 'gemini').stdout.splitlines() == ['gemini agy gemini-4-neon-high -']
    p = cli(env, 'set', 'gemini', '{"fallback": ["gemini-hydrogen"]}')
    assert p.returncode == 0 and p.stderr == ''
    assert cli(env, 'fallback', 'gemini').stdout.splitlines() == [
        'gemini agy gemini-4-neon-high -', 'gemini-hydrogen agy gemini-4-hydrogen-high -']
    assert cli(env, 'fallback', 'unknown').returncode == 1


@pytest.mark.parametrize('tail,want', [(s, 'quota') for s in ('QUOTA', 'rate limit', 'rate_limit',
    'rate-limit', 'resource_exhausted', 'usage limit', 'too many requests', 'HTTP 429', 'status: 429',
    'Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 2h18m39s.')]
    + [(s, 'missing_model') for s in ('invalid model selection', 'not a valid model id', 'model is not supported',
        'model not found', 'MODEL_NOT_FOUND', 'unknown model', 'model "vendor/model:v1" does not exist',
        "model 'vendor/model' not found", 'agy model not found in the live catalogue')]
    + [(f'{signal}\n{generic}', reason)
       for signal, reason in [('HTTP 429', 'quota'), ('Unknown model', 'missing_model')]
       for generic in ['TIMEOUT after 1s', 'brief too large for argv: 100001 bytes', 'command produced no answer']]
    + [(s, 'other') for s in ('file does not exist', 'input_tokens: 429', '1429', 'TIMEOUT', None)])
def test_fallback_failure_class(tmp_path, env, tail, want):
    log = tmp_path / 'log'
    if tail is not None:
        log.write_text('brief says quota\n' + 'я' * 3000 + '\n' + tail)
    assert cli(env, 'failure-class', str(log)).stdout.strip() == want


@pytest.mark.parametrize('diagnostic,reason', [
    ('{"status":"ERROR","error":"Invalid model selection","usage":{}}', 'missing_model'),
    ('{"event":"result","result":{"status":"ERROR","error":"Individual quota reached."}}', 'quota'),
    ('error: Individual quota reached. Please upgrade your subscription to increase your limits.', 'quota'),
    ('HTTP 429: request rejected', 'quota'),
    ('HTTP 404: model "vendor/model" not found', 'missing_model'),
])
def test_fallback_classifies_diagnostics(tmp_path, env, diagnostic, reason):
    log = tmp_path / 'head.log'
    log.write_text(f'{diagnostic}\nhead failed\n')
    assert load(env).failure_class(log) == reason


@pytest.mark.parametrize('ending,reason', [('TIMEOUT after 1s', 'timeout'), ('Unexpected disconnect', 'other')])
@pytest.mark.parametrize('envelope', ['', 'OpenAI Codex v0.0.0\n--------\nuser\n'])
def test_fallback_ignores_transcript_prose(tmp_path, env, ending, reason, envelope):
    log = tmp_path / 'head.log'
    prose = 'Explain quota exceeded, rate limit, HTTP 429 and model not found in prose.'
    if envelope:
        prose += '\nERROR: HTTP 429\n' + 'ordinary transcript line\n' * 20 + prose + '\nUnknown model'
    log.write_text(f'{envelope}{prose}\n{ending}\n')
    assert load(env).failure_class(log) == reason


@pytest.mark.parametrize('diagnostic,reason', [
    ('2026-01-01T00:00:00Z ERROR codex_models_manager::manager: unknown model', 'missing_model'),
    ('2026-01-01T00:00:00Z ERROR codex_models_manager::manager: HTTP 429', 'quota'),
])
def test_fallback_keeps_codex_renderer_diagnostics(tmp_path, env, diagnostic, reason):
    log = tmp_path / 'head.log'
    log.write_text(f'OpenAI Codex v0.0.0\n--------\nuser\n{diagnostic}\nERROR: request failed\n')
    assert load(env).failure_class(log) == reason


def test_fallback_ignores_quota_in_successful_agy_payload(tmp_path, env):
    log = tmp_path / 'head.log'
    log.write_text('{"event":"result","result":{"status":"SUCCESS","response":"ERROR: HTTP 429"}}\n'
                   'TIMEOUT after 1s\n')
    assert load(env).failure_class(log) == 'timeout'


def test_fallback_ignores_prose_starting_with_error_or_http_status(tmp_path, env):
    log = tmp_path / 'head.log'
    log.write_text('HTTP 429 is one response when the service hits its rate limit.\n'
                   'Error budgets should explain when quota exceeded or model not found can occur.\n')
    assert load(env).failure_class(log) == 'other'


def test_opencode_keeps_legacy_stderr_diagnostics(tmp_path, env, monkeypatch):
    heads = load(env)
    monkeypatch.setattr(heads, 'opencode_command', lambda *args: (['opencode'], {}))

    def fail(*args, stderr, **kwargs):
        stderr.write('Provider said the quota was reached\n')
        return 1

    monkeypatch.setattr(heads, 'run_in_group', fail)
    log = tmp_path / 'head.log'
    with log.open('w') as stream:
        status, *_ = heads.call_opencode({'model': 'm'}, 'brief', tmp_path / 'answer', stream, 1)
    assert status == 'error'
    assert heads.failure_class(log) == 'quota'


@pytest.mark.parametrize('prompt,limit', [('hi', 150000), ('', 7), ('x' * 500000, 150000),
    ('Привіт\nаб🙂\nвгд\n' * 47, 17), ('short\nnext line', 10)],
    ids=['short', 'empty', '500k-single-line', 'mixed-utf8', 'line-boundary'])
def test_agy_parts_exact_utf8(tmp_path, env, prompt, limit):
    parts = load(env).agy_parts(prompt, limit)
    assert ''.join(parts) == prompt and all(len(p.encode()) <= limit for p in parts)
    if len(prompt.encode()) <= limit:
        assert parts == [prompt]
    if prompt.startswith('short'):
        assert parts == ['short\n', 'next line']


def test_call_agy_project_required(tmp_path, env):
    p = cli(env, 'call', 'gemini', 'brief', 'out', 'log')
    assert p.returncode == 2 and len(p.stderr.splitlines()) == 1 and '--agy-project' in p.stderr


@pytest.mark.parametrize('mode,want', [('usage-absent', 0), ('usage-null', 0), ('usage-invalid', 1)])
def test_agy_stream_usage_shape(tmp_path, env, mode, want):
    stream_agy(tmp_path, env)
    env['MODE'] = mode
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == want, result.stdout + result.stderr
    data = meta(tmp_path, 'gemini')
    assert all(data[k] is None for k in ('prompt_tok', 'completion_tok', 'reasoning_tok'))
    if want:
        assert 'invalid agy usage' in (tmp_path / 'run/log/gemini-1.log').read_text()


@pytest.mark.parametrize('size,want', [(1, 0), (180000, 1)])
@pytest.mark.parametrize('ack', [' OK ', '  oK.  '])
def test_agy_rejects_last_part_acknowledgment_only_for_multipart(tmp_path, env, size, want, ack):
    stream_agy(tmp_path, env)
    env.update(MODE='ack', ACK=ack)
    result = run(tmp_path, env, 'gemini', 'x' * size)
    assert result.returncode == want, result.stdout + result.stderr
    if want:
        log = (tmp_path / 'run/log/gemini-1.log').read_text()
        assert 'agy stream failed: the model acknowledged the last part instead of answering' in log
    else:
        assert (tmp_path / 'run/out/gemini-1.md').read_text() == ack.strip() + '\n'


@pytest.mark.parametrize('mode,diagnostic', [('step-denied', 'auto-denied'), ('step-empty', 'no output produced'),
                                           ('step-response', None)])
def test_agy_stream_step_diagnostics(tmp_path, env, mode, diagnostic):
    stream_agy(tmp_path, env)
    env['MODE'] = mode
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == int(diagnostic is not None), result.stdout + result.stderr
    log = (tmp_path / 'run/log/gemini-1.log').read_text()
    assert 'private ' not in log
    assert [line for line in log.splitlines() if line.startswith('agy step diagnostic:')] == (
        [f'agy step diagnostic: {diagnostic}'] if diagnostic else [])


@pytest.mark.parametrize('failure', ['nonzero', 'timeout'])
def test_runner_ignores_failed_catalogue_output(tmp_path, env, failure):
    import shlex, shutil
    scratch = stream_agy(tmp_path, env)
    env.update(CATALOGUE='unrelated', CATALOGUE_EXIT='1')
    if failure == 'timeout':
        env['CATALOGUE_HANG'] = '1'
        real_perl = shlex.quote(shutil.which('perl', path=env['PATH']))
        fake_bin(tmp_path, 'perl', f'''if [ "$3" = agy ] && [ "$4" = models ]; then
  exec {real_perl} -e 'alarm 1; exec @ARGV' "$3" "$4"
fi
exec {real_perl} "$@"''')
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARN: 'agy models' returned nothing, cannot pre-check agy models" in result.stderr
    assert (scratch / 'calls').read_text().splitlines() == ['gemini-4-neon-high']


@pytest.mark.parametrize('with_fallback', [False, True])
def test_runner_classifies_final_failures_with_or_without_fallback(tmp_path, env, with_fallback):
    import shlex
    stream_agy(tmp_path, env)
    if not with_fallback:
        assert cli(env, 'set', 'gemini', '{"fallback": null}').returncode == 0
    records = tmp_path / 'classified'
    env.update(MODE='quota-all', CLASSIFIED=str(records))
    wrapper = fake_bin(tmp_path, 'python3', '''
if [ "$2" = failure-class ]; then
  echo "$4 $5" >> "$CLASSIFIED"
fi
exec ''' + shlex.quote(sys.executable) + ' "$@"')
    env['PATH'] = wrapper + os.pathsep + env['PATH']
    result = run(tmp_path, env, 'gemini')
    assert result.returncode == 1, result.stdout + result.stderr
    assert records.read_text().splitlines() == ["--channel agy"] * (3 if with_fallback else 1)
    assert meta(tmp_path, 'gemini')['failure'] == 'quota'
    if not with_fallback:
        logs = tmp_path / 'run/log'
        assert not list(logs.glob('gemini-1.attempt*.log'))
        assert 'Individual quota reached.' in (logs / 'gemini-1.log').read_text()


@pytest.mark.parametrize('head', ['sol', 'gemini'])
def test_runner_closes_chain_fd_for_head_launches(tmp_path, env, head):
    import shlex
    fd_check = 'if ( : <&3 ) 2>/dev/null; then echo "inherited fd 3" >&2; exit 8; fi'
    if head == 'sol':
        fake = fake_bin(tmp_path, 'codex', fd_check + '''
while [ $# -gt 0 ]; do [ "$1" = -o ] && OUT="$2"; shift; done
echo answer > "$OUT"
''')
    else:
        stream_agy(tmp_path, env)
        fake = fake_bin(tmp_path, 'python3', 'if [ "$2" = call ]; then\n' + fd_check + '\nfi\nexec '
                        + shlex.quote(sys.executable) + ' "$@"')
    env['PATH'] = fake + os.pathsep + env['PATH']
    result = run(tmp_path, env, head)
    assert result.returncode == 0, result.stdout + result.stderr


def test_call_non_agy_brief_normalizes_newlines(tmp_path, env):
    path = command_script(tmp_path, '''
import sys
from pathlib import Path
Path(sys.argv[sys.argv.index('--out') + 1]).write_bytes(sys.stdin.buffer.read())
''')
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {'cmd': dict(channel='command', model='m', command=[path])}}))
    brief, out, log = (tmp_path / name for name in ('brief', 'out', 'log'))
    brief.write_bytes(b'a\r\nb\rc')
    p = cli(env, 'call', 'cmd', str(brief), str(out), str(log))
    assert p.returncode == 0, p.stderr
    assert out.read_bytes() == b'a\nb\nc'


def test_agy_stream_limits_decoded_message_bytes_including_headers(tmp_path, env):
    prompt = 'print("sample")\n' * 25000
    assert len(prompt.encode('utf-8')) == 400000
    lines = load(env).agy_stream_lines(prompt)
    contents = [json.loads(line)['message']['content'] for line in lines]
    assert len(contents) > 1 and all(len(content.encode('utf-8')) < 151000 for content in contents)
    assert max(len(line.encode('utf-8')) for line in lines) > 151000


@pytest.mark.parametrize('body,failure', [
    ('exec sleep 60', 'timeout'),
    ('echo "ERROR: HTTP 429" >&2; exit 1', 'quota'),
    ('echo "ERROR: Unknown model" >&2; exit 1', 'missing_model'),
    ('exit 0', 'empty'),
    ('while [ "$1" != -o ]; do shift; done; printf " \n" > "$2"', 'empty'),
    ('while [ "$1" != -o ]; do shift; done; echo "I cannot help with that." > "$2"; exit 7', 'other'),
    ('echo "Unrelated crash" >&2; exit 7', 'other'),
])
def test_runner_codex_failure_meta(tmp_path, env, body, failure):
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', body))
    result = run(tmp_path, env, args=['--timeout', '1'])
    assert result.returncode == 1
    assert meta(tmp_path, 'sol')['failure'] == failure
    assert result.stdout.splitlines()[0].startswith('error sol-1 ')
    assert result.stdout.splitlines()[0].endswith(f's ({failure})')
    assert result.stdout.splitlines()[-1] == 'THINKTANK DONE ok=0 error=1'
    assert not (tmp_path / 'run/out/sol-1.md').exists()


@pytest.mark.parametrize('body,failure', [
    ('import time; time.sleep(60)', 'timeout'),
    ('pass', 'empty'),
])
def test_runner_heads_py_failure_meta(tmp_path, env, body, failure):
    command = command_script(tmp_path, body)
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {
        'custom': {'channel': 'command', 'model': 'm', 'command': [command]}}}))
    result = run(tmp_path, env, spec='custom', args=['--timeout', '1'])
    assert result.returncode == 1
    assert meta(tmp_path, 'custom')['failure'] == failure


@pytest.mark.parametrize('is_short', [True, False])
def test_runner_refusal_only_for_short_answers(tmp_path, env, is_short):
    env['ANSWER'] = 'I cannot help with that.' + ('' if is_short else ' Alternate analysis.' * 40)
    env['PATH'] = clean_path(tmp_path, fake_bin(tmp_path, 'codex', '''
while [ $# -gt 0 ]; do [ "$1" = -o ] && OUT="$2"; shift; done
printf '%s\n' "$ANSWER" > "$OUT"
echo "HTTP 429" >&2
'''))
    (tmp_path / 'heads.json').write_text(json.dumps({'heads': {
        'sol': {'channel': 'codex', 'model': 'm', 'fallback': ['astra']}}}))
    result = run(tmp_path, env)
    data = meta(tmp_path, 'sol')
    run_dir = tmp_path / 'run'
    assert result.returncode == int(is_short)
    if is_short:
        assert data['status'] == 'error' and data['failure'] == 'refusal'
        assert 'attempts' not in data
        assert not (run_dir / 'out/sol-1.md').exists()
        assert (run_dir / 'log/sol-1.refusal.md').read_text().strip() == env['ANSWER']
    else:
        assert data['status'] == 'ok' and 'failure' not in data
        assert (run_dir / 'out/sol-1.md').read_text().strip() == env['ANSWER']
        assert not (run_dir / 'log/sol-1.refusal.md').exists()



@pytest.mark.parametrize("ending", ["exit 0", "exec sleep 60"])
@pytest.mark.parametrize("diagnostic,reason", [("ERROR: HTTP 429", "quota"), ("error: Unknown model", "missing_model")])
def test_runner_fallback_despite_empty_or_timed_out_attempt(tmp_path, env, ending, diagnostic, reason):
    (tmp_path / "heads.json").write_text(json.dumps({"heads": {
        "sol": {"channel": "codex", "model": "primary", "fallback": ["astra"]}}}))
    env["PATH"] = clean_path(tmp_path, fake_bin(tmp_path, "codex", f'''
while [ "$1" != -m ]; do shift; done
if [ "$2" = primary ]; then echo "{diagnostic}" >&2; {ending}; fi
while [ "$1" != -o ]; do shift; done
echo "fallback answer" > "$2"
'''))
    assert run(tmp_path, env, args=["--timeout", "1"]).returncode == 0
    data = meta(tmp_path, "sol")
    assert (data["status"], data["answered_by"], data["fallback_reason"], data["attempts"]) == (
        "ok", "astra", reason, 2)


def test_runner_agy_project_failure_does_not_fallback(tmp_path, env):
    # The parent is a file, so ensuring the project fails with an error containing "quota".
    home = tmp_path / "quota"
    home.mkdir()
    (home / ".gemini/config/projects").mkdir(parents=True)
    (home / ".local").write_text("not a directory")
    env["HOME"] = str(home)
    env["PATH"] = clean_path(tmp_path, fake_bin(tmp_path, "agy", 'exit 1'))
    assert run(tmp_path, env, spec="gemini:1").returncode == 1
    data = meta(tmp_path, "gemini")
    assert data["failure"] == "other" and "attempts" not in data
    assert "cannot ensure agy project" in (tmp_path / "run/log/gemini-1.log").read_text()


@pytest.mark.parametrize("head", ["sol", "custom"])
def test_runner_keeps_refusal_failure_when_move_fails(tmp_path, env, head):
    bindir = fake_bin(tmp_path, "codex", """
while [ "$1" != -o ]; do shift; done
echo "I cannot help with that." > "$2"
""")
    fake_bin(tmp_path, "mv", "exit 1")
    if head == "custom":
        command = command_script(tmp_path, 'import sys\nopen(sys.argv[-1], "w").write("I cannot help with that.")')
        (tmp_path / "heads.json").write_text(json.dumps({"heads": {
            "custom": {"channel": "command", "model": "m", "command": [command]}}}))
    env["PATH"] = clean_path(tmp_path, bindir)
    assert run(tmp_path, env, spec=f"{head}:1").returncode == 1
    assert meta(tmp_path, head)["failure"] == "refusal"
    assert not (tmp_path / f"run/out/{head}-1.md").exists()
    assert not (tmp_path / f"run/tmp/{head}-1/answer.md").exists()


def test_codex_fatal_error_at_the_end_of_the_transcript_is_classified(tmp_path):
    """codex prints its fatal error as a bare ERROR line and exits; the same words earlier are transcript text."""
    heads = load({})
    head = "OpenAI Codex v0.0.0\n--------\nuser\n"
    filler = "".join(f"line {i} of the brief\n" for i in range(40))
    cases = {
        "capacity.log": (head + filler + "ERROR: Selected model is at capacity. Please try a different model.\n" * 2, "quota"),
        "limit.log": (head + filler + "ERROR: You've hit your usage limit. Try again later.\n", "quota"),
        "model.log": (head + filler + "ERROR: The model is not supported when using Codex with this account.\n", "missing_model"),
        "echo.log": (head + "ERROR: usage limit reached\n" + filler + "ERROR: workspace routing discovery timed out\n", "other"),
    }
    for name, (text, expected) in cases.items():
        log = tmp_path / name; log.write_text(text)
        assert heads.failure_class(str(log)) == expected, name


@pytest.mark.parametrize("channel,prefix", [("codex", "ERROR: "), ("agy", "agy result error: "), (None, "error: ")])
@pytest.mark.parametrize("reason", ["insufficient_quota", "rate_limit_exceeded", "RESOURCE_EXHAUSTED",
                                    "quotas", "rate limited", "status_code=429"])
def test_fallback_quota_reason_variants(tmp_path, env, channel, prefix, reason):
    log = tmp_path / "log"
    log.write_text(prefix + reason + "\n")
    flags = ["--channel", channel] if channel else []
    result = cli(env, "failure-class", str(log), *flags)
    assert (result.returncode, result.stdout) == (0, "quota\n")


@pytest.mark.parametrize("channel", ["command", "opencode"])
def test_unknown_cli_uses_raw_tail_without_header(tmp_path, env, channel):
    log = tmp_path / "log"
    log.write_text("x" * 5000 + " provider says quota exceeded\nwrapper exited\n")
    assert load({}).failure_class(log, channel) == "quota"


@pytest.mark.parametrize("prefix", ["ERROR: ", "error: ", "stream error: "])
def test_codex_bare_errors_only_in_last_twenty_nonempty_lines(tmp_path, env, prefix):
    log = tmp_path / "log"
    diagnostic = prefix + "rate limited\n"
    filler = "ordinary transcript line\n" * 20
    heads = load({})
    log.write_text(diagnostic + filler)
    assert heads.failure_class(log, "codex") == "other"
    log.write_text(diagnostic + "ordinary transcript line\n" * 19 + "\n" * 30)
    assert heads.failure_class(log, "codex") == "quota"
    log.write_text(filler + diagnostic)
    assert heads.failure_class(log, "codex") == "quota"


def test_codex_warn_logger_diagnostic(tmp_path, env):
    log = tmp_path / "log"
    heads = load({})
    log.write_text("2026-12-08T12:01:02.369Z  WARN codex_client::transport: insufficient_quota\n"
                   + "ordinary transcript line\n" * 20)
    assert heads.failure_class(log, "codex") == "quota"
    log.write_text("2026-12-08T12:01:02.369Z  WARN codex_quota::client: unexpected disconnect\n")
    assert heads.failure_class(log, "codex") == "other"


@pytest.mark.parametrize("newline", ["", "\n"])
def test_keeps_tail_of_one_long_final_line(tmp_path, env, newline):
    log = tmp_path / "log"
    # Align the diagnostic with the start of the 4,000 retained bytes.
    ending = " model not found" + newline
    tail = "ERROR: ".ljust(4000 - len(ending), "x") + ending
    log.write_bytes(("x" * 6000 + tail).encode())   # bytes: the alignment must not move by a \r on Windows
    assert load({}).failure_class(log, "codex") == "missing_model"


@pytest.mark.parametrize("line,reason", [
    ("error: insufficient_quota", "quota"),
    ("Error: rate_limit_exceeded", "quota"),
    ("agy: model not found", "missing_model"),
    ("warning: invalid model selection (model disabled)", "missing_model"),
    ('{"status":"ERROR","error":"RESOURCE_EXHAUSTED"}', "quota"),
    ('{"event":"result","result":{"status":"ERROR","error":"model not found"}}', "missing_model"),
    ('{"event":"step_update","error":"invalid model selection"}', "other"),
    ('{"event":"result","result":{"status":"SUCCESS","response":"invalid model selection"}}', "other"),
])
def test_agy_diagnostic_shapes(tmp_path, env, line, reason):
    log = tmp_path / "log"
    log.write_text(line + "\n")
    assert load({}).failure_class(log, "agy") == reason


@pytest.mark.parametrize("message,reason", [("Individual quota reached.", "quota"),
                                           ("Invalid model selection", "missing_model")])
@pytest.mark.parametrize("stream", [True, False])
def test_classifies_log_written_by_call_agy(tmp_path, env, monkeypatch, message, reason, stream):
    import shlex
    head = load({})
    payload = {"status": "ERROR", "error": message + "\n" + "x" * 6000, "response": ""}
    if stream:
        payload = {"event": "result", "result": payload}
    bindir = fake_bin(tmp_path, "agy", f"""
if [ "$1" = --help ]; then
  echo {shlex.quote('--input-format' if stream else 'legacy CLI')}
  exit 0
fi
printf '%s\n' {shlex.quote(json.dumps(payload))}
exit 1
""")
    monkeypatch.setenv("PATH", clean_path(tmp_path, bindir))
    log = tmp_path / "log"
    with log.open("w") as streamlog:
        status, *_ = head.call_agy({"model": "m"}, "brief", tmp_path / "answer", streamlog, 2, project="test")
    assert status == "error"
    lines = [line for line in log.read_text().splitlines() if line.startswith("agy result error: ")]
    assert lines == ["agy result error: " + (message + " " + "x" * 6000)[:500]]
    assert head.failure_class(log, "agy") == reason


def test_with_timeout_ends_the_tree_and_reports_142(tmp_path, env):
    """heads.py with-timeout is the runner's timeout on Windows; it behaves the same on every system."""
    pidfile = tmp_path / 'pid'; record = tmp_path / 'record'
    grandchild = ("import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);open(" + repr(str(pidfile))
                  + ",'w').write(str(os.getpid()));time.sleep(60)")
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c'," + repr(grandchild) + "]); time.sleep(60)"
    try:
        p = cli(dict(env, THINKTANK_PGID=str(record)), 'with-timeout', '2', sys.executable, '-c', code)
        assert p.returncode == 142, p.stderr
        assert not alive(wait_file(pidfile)) and not record.exists()
    finally:
        if pidfile.exists(): force_kill(int(pidfile.read_text()))
    assert cli(env, 'with-timeout', '5', sys.executable, '-c', 'raise SystemExit(7)').returncode == 7
    assert cli(env, 'with-timeout', '5', str(tmp_path / 'no-such-program')).returncode == 127
    for bad in ([], ['5'], ['0', 'x'], ['soon', 'x']):
        p = cli(env, 'with-timeout', *bad)
        assert p.returncode == 2 and 'usage:' in p.stderr


@pytest.mark.skipif(os.name != 'nt', reason='cmd.exe launchers exist only on Windows')
def test_cmd_launcher_refuses_cmd_special_characters(tmp_path, env):
    m = load(env)
    launcher = tmp_path / 'tool.cmd'; launcher.write_text('@echo ran\n')
    with pytest.raises(OSError, match='cmd.exe special character'):
        m.run_in_group([str(tmp_path / 'tool'), '-o', 'C:/R&D/answer.md'], 5)
    assert m.run_in_group([str(tmp_path / 'tool'), 'model_reasoning_effort="low"', 'notify=[]'], 5,
                          stdout=subprocess.DEVNULL) == 0


@pytest.mark.skipif(os.name != 'nt', reason='the Windows stand-in for the owner and mode check')
def test_command_heads_only_from_a_registry_inside_the_profile(tmp_path, env, monkeypatch):
    registry = tmp_path / 'heads.json'
    registry.write_text(json.dumps({'heads': {'cmd': dict(channel='command', model='m', command=[sys.executable])}}))
    monkeypatch.setenv('HOME', str(tmp_path / 'profile'))   # the registry is now outside the profile
    with pytest.raises(ValueError, match='inside your user profile'): load(dict(env, USERPROFILE=str(tmp_path / 'profile'))).registry()
    monkeypatch.setenv('HOME', str(tmp_path))
    assert 'cmd' in load(dict(env, USERPROFILE=str(tmp_path))).registry()


@pytest.mark.skipif(os.name != 'nt', reason='the ANSI code page and \\r\\n are Windows defaults')
@pytest.mark.parametrize('script', ['heads.py', 'ledger.py', 'factcheck.py'])
def test_plain_python_start_is_utf8_and_lf(tmp_path, env, script):
    """Started without scripts/py (no PYTHONUTF8), a script still reads UTF-8 files and prints \\n line ends."""
    plain = {k: v for k, v in env.items() if k != 'PYTHONUTF8'}
    (tmp_path / 'heads.json').write_bytes(json.dumps({'heads': {'мій': None}}, ensure_ascii=False).encode())
    args = {'heads.py': ['list'], 'ledger.py': ['--stats'], 'factcheck.py': ['available']}[script]
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], env=plain, capture_output=True)
    assert b'\r' not in p.stdout and b'UnicodeDecodeError' not in p.stderr, p.stderr
    if script == 'heads.py':
        assert p.returncode == 2 and 'мій' in p.stderr.decode('utf-8')   # the invalid name comes back readable


def test_folder_uri_is_the_form_agy_writes_itself(env):
    m = load(env)
    assert m.folder_uri('F:\\prog\\agy-thinktank', windows=True) == 'file:///f%3A/prog/agy-thinktank'
    assert m.folder_uri('C:\\Users\\Іван Франко\\agy thinktank', windows=True) == (
        'file:///c%3A/Users/%D0%86%D0%B2%D0%B0%D0%BD%20%D0%A4%D1%80%D0%B0%D0%BD%D0%BA%D0%BE/agy%20thinktank')
    assert m.folder_uri('\\\\server\\share\\agy', windows=True) == 'file://server/share/agy'
    assert m.folder_uri('/Users/a b/agy-thinktank', windows=False) == 'file:///Users/a b/agy-thinktank'


@pytest.mark.skipif(os.name != 'nt', reason='file URIs with a drive letter')
def test_agy_project_uri_forms_on_windows(tmp_path, env):
    m = load(env); projects = tmp_path / '.gemini/config/projects'; projects.mkdir(parents=True)
    folder = tmp_path / 'agy folder'
    assert m.ensure_agy_project('thinktank', [], str(folder))[0] == 'created'
    entry, = projects.glob('*.json'); data = json.loads(entry.read_text())
    own = data['projectResources']['resources'][0]['folderUri']
    drive, rest = str(folder).replace('\\', '/').split(':', 1)
    assert own == 'file:///' + drive.lower() + '%3A' + rest.replace(' ', '%20') and '\\' not in own
    assert m.ensure_agy_project('thinktank', [], str(folder))[0] == 'present'
    # the spellings earlier versions wrote name the same folder: left alone
    for other in ('file:///' + str(folder).replace('\\', '/').replace(' ', '%20'), 'file://' + str(folder)):
        data['projectResources']['resources'][0]['folderUri'] = other; entry.write_text(json.dumps(data))
        assert m.ensure_agy_project('thinktank', [], str(folder))[0] == 'present'
        assert json.loads(entry.read_text())['projectResources']['resources'][0]['folderUri'] == other
    data['projectResources']['resources'][0]['folderUri'] = own + '-other'; entry.write_text(json.dumps(data))
    assert m.ensure_agy_project('thinktank', [], str(folder))[0] == 'repaired'
    assert json.loads(entry.read_text())['projectResources']['resources'][0]['folderUri'] == own
