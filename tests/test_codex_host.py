"""Offline Codex host tests: real shell runner, no CLI or plan required."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from test_heads import ROOT, RUNNER, SCRIPTS, clean_path, fake_bin


@pytest.fixture(scope="module")
def base_path(tmp_path_factory):
    return clean_path(tmp_path_factory.mktemp("cli"))


@pytest.fixture
def host(tmp_path, base_path):
    return dict(os.environ, HOME=str(tmp_path), THINKTANK_HEADS=str(tmp_path / 'user.json'),
                THINKTANK_HOST='codex', PATH=base_path, OPENROUTER_API_KEY='no-paid-default',
                ANTHROPIC_API_KEY='not-a-plan', ANTHROPIC_BASE_URL='https://invalid.example')


def invoke(env, *args):
    return subprocess.run(args, env=env, cwd=env['HOME'], capture_output=True, text=True, timeout=120)


def heads(env, *args):
    return invoke(env, sys.executable, os.path.join(SCRIPTS, 'heads.py'), *args)


def fc(env, action, *args):
    return invoke(env, sys.executable, os.path.join(SCRIPTS, 'factcheck.py'), action, 'fc', *args)


def install(env, name, body):
    temp = Path(env['HOME'])
    bindir = fake_bin(temp, name, body)
    if bindir not in env['PATH'].split(os.pathsep): env['PATH'] = bindir + os.pathsep + env['PATH']


def claude(env, mutate='', auth='claude.ai'):
    install(env, 'claude', '''
if [ "$1" = auth ]; then
  echo '{"loggedIn":true,"apiProvider":"firstParty","authMethod":"''' + auth + '''","email":"PRIVATE"}'
  exit
fi
exec python3 -c '
import json, os, sys
from pathlib import Path
a=sys.argv[1:]
def val(flag): return a[a.index(flag)+1]
model = "claude-" + val("--model") + "-test"
tools = val("--tools").split(",") if val("--tools") else []
data = {"argv":a, "input":sys.stdin.read(), "cwd":os.getcwd(), "env":list(os.environ)}
(Path.home() / (Path.cwd().name+".seen")).write_text(json.dumps(data))
init = {"type":"system","subtype":"init","tools":tools,"mcp_servers":[],"model":model}
reply = {"type":"assistant","message":{"model":model,"content":[]}}
result = {"type":"result","subtype":"success","is_error":False,"session_id":"session",
          "usage":{"input_tokens":5,"cache_read_input_tokens":3,"cache_creation_input_tokens":7,"output_tokens":4},
          "total_cost_usd":9,"modelUsage":{model:{}},"result":"PRIVATE answer"}
print("PRIVATE stderr",file=sys.stderr)
''' + mutate + '''
for event in (init, reply, result): print(json.dumps(event))
' "$@"''')


def run(env, *args):
    brief = Path(env['HOME']) / 'input.md'
    brief.write_text('A private synthetic brief.\n')
    return invoke(env, 'bash', RUNNER, 'run', str(brief), *args)


def read(p):
    return json.loads(p.read_text())


def test_host_selection_is_explicit_or_inferred(host):
    host.update(CODEX_THREAD_ID='t', CLAUDECODE='1')
    assert heads(host, 'model', 'opus').stdout == 'claude opus low\n'
    del host['THINKTANK_HOST']
    assert heads(host, 'model', 'opus').stdout == 'agent opus low\n'
    del host['CLAUDECODE']
    assert heads(host, 'model', 'opus').stdout == 'claude opus low\n'
    host['THINKTANK_HOST'] = 'claude'
    assert heads(host, 'model', 'opus').stdout == 'agent opus low\n'
    assert heads(host, 'default-panel').stdout.strip() == 'sol:3'


def test_host_never_silently_runs_gpt_or_paid_default(host, tmp_path):
    install(host, 'codex', 'echo oops > "$HOME/launched"')
    assert 'agent' not in heads(host, 'available').stdout.split()
    assert 'missing' in heads(host, 'list').stdout.split('opus\t', 1)[1].splitlines()[0]
    p = run(host)
    assert p.returncode == 2 and 'explicit' in p.stderr
    assert not (tmp_path / 'launched').exists() and not (tmp_path / 'run').exists()


def test_default_panel_and_web_tiers(host):
    install(host, 'agy', 'exit 0')
    assert heads(host, 'default-panel').stdout.strip() == 'gemini:3'
    assert heads(host, 'default-panel', '--web', 'quick').returncode == 2
    claude(host)
    assert heads(host, 'default-panel').stdout.strip() == 'opus:1,sonnet:1,gemini:1'
    for tier, expected in [('quick','sonnet:2'), ('standard','opus:1,sonnet:1'), ('money','opus:2,sonnet:1')]:
        assert heads(host, 'default-panel', '--web', tier).stdout.strip() == expected


def test_override_cannot_turn_default_into_paid_or_gpt_request(host, tmp_path):
    claude(host)
    install(host, 'agy', 'exit 0')
    (tmp_path / 'user.json').write_text(json.dumps({'heads': {
        'sonnet': None, 'opus': {'channel':'openrouter','model':'paid/model','web':True},
        'gemini': {'channel':'agy','model':'alias','fallback':['sol']}}}))
    assert heads(host, 'default-panel').returncode == 2
    assert heads(host, 'default-panel', '--web', 'money').returncode == 2


def test_claude_runs_all_jobs_without_agent_tool(host, tmp_path):
    claude(host)
    p = run(host)
    assert p.returncode == 0 and 'ok=3 error=0' in p.stdout
    assert 'claude' in heads(host, 'available').stdout.split()
    for job in ['opus-1','opus-2','sonnet-1']:
        name = job.split('-')[0]
        seen = read(tmp_path / (job+'.seen'))
        assert seen['input'] == (tmp_path / 'input.md').read_text()
        assert Path(seen['cwd']).parent == (tmp_path / 'run/tmp').resolve()
        assert not any(k.startswith(('ANTHROPIC_', 'OPENROUTER_', 'CODEX_')) for k in seen['env'])
        argv = seen['argv']
        assert '--safe-mode' in argv and '--restricted' in argv and '--no-session-persistence' in argv
        assert '--strict-mcp-config' in argv and '--disable-slash-commands' in argv
        assert argv[argv.index('--tools')+1] == '' and 'dontAsk' in argv
        assert 'PRIVATE' not in (tmp_path / ('run/log/'+job+'.log')).read_text()
        m = read(tmp_path / ('run/out/'+job+'.meta.json'))
        assert m['channel'] == 'claude' and m['resolved_model'] == 'claude-'+name+'-test'
        assert m['prompt_tok'] == 15 and m['completion_tok'] == 4 and m['cost_usd'] is None
    p = invoke(host, sys.executable, os.path.join(SCRIPTS, 'ledger.py'), 'run', '--topic', 'example')
    assert p.returncode == 0 and 'claude: 3/3' in p.stdout
    s = read(tmp_path / 'run/summary.json')
    assert s['single_family'] and s['heads'][0]['resolved_model'] == 'claude-opus-test'


@pytest.mark.parametrize('auth', ['api_key','unknown'])
def test_non_plan_login_stops_before_sending_brief(host, tmp_path, auth):
    claude(host, auth=auth)
    assert heads(host, 'default-panel').returncode == 2
    assert run(host, '--heads', 'opus').returncode == 1
    assert not list(tmp_path.glob('*.seen'))
    assert 'PRIVATE' not in (tmp_path / 'run/log/opus-1.log').read_text()


@pytest.mark.parametrize('change,kind', [
    ('init["tools"] = ["Bash"]', 'other'), ('init["mcp_servers"] = [{}]', 'other'),
    ('result["result"] = " "', 'empty'), ('result["result"] = "I cannot help with that."', 'refusal'),
    ('result["is_error"]=True; result["result"]="PRIVATE usage limit"', 'quota'),
    ('result["subtype"]="error_max_turns"', 'other'), ('result["result"]=[]', 'other'),
    ('print("PRIVATE invalid"); sys.exit(1)', 'other'), ('result["usage"]=None', 'other'),
    ('result["result"]="PRIVATE model not found"; result["is_error"]=True; result["subtype"]="error"', 'missing_model')
])
def test_claude_invalid_result_fails_closed(host, tmp_path, change, kind):
    claude(host, change)
    if kind == 'other':
        # Exercise the CLI directly for malformed streams. The shell path and
        # failure classification are covered once per specific failure below.
        (tmp_path / 'brief').write_text('Example')
        p = heads(host, 'call', 'opus', 'brief', 'answer.md', 'head.log')
        assert p.returncode == 1 and p.stdout.strip() == '- - - -'
        assert not (tmp_path / 'answer.md').exists()
        assert heads(host, 'failure-class', 'head.log', '--channel', 'claude').stdout.strip() == kind
        log = tmp_path / 'head.log'
    else:
        p = run(host, '--heads', 'opus')
        assert p.returncode == 1 and 'error=1' in p.stdout
        assert read(tmp_path / 'run/out/opus-1.meta.json')['failure'] == kind
        assert not (tmp_path / 'run/out/opus-1.md').exists()
        log = tmp_path / 'run/log/opus-1.log'
    assert 'PRIVATE' not in log.read_text()+p.stderr+p.stdout


def test_factcheck_cli_only_web_and_collect(host, tmp_path):
    claude(host, 'result["result"] = json.dumps({"claims":[{"id":"C1","verdict":"unverifiable"}]})')
    (tmp_path / 'text').write_text('Sample fact.')
    assert fc(host, 'init', 'text').returncode == 0
    (tmp_path / 'fc/claims.json').write_text('[{"id":"C1","span":"Sample fact.","claim":"Sample fact."}]')
    p = fc(host, 'prep','--heads','opus:1,sonnet:1')
    assert p.returncode == 0 and 'Agent heads' not in p.stdout
    p = fc(host, 'run')
    assert p.returncode == 0 and 'ok=2' in p.stdout
    for name in ('opus','sonnet'):
        s = read(tmp_path / (name+'-1.seen'))
        a = s['argv']
        for flag in ('--allowedTools','--tools'):
            assert set(a[a.index(flag)+1].split(',')) == {'WebSearch','WebFetch'}
        assert 'Read for the brief' not in s['input'] and 'WebFetch' in s['input']
        assert read(tmp_path / ('fc/out/'+name+'-1.meta.json'))['resolved_model'] == 'claude-'+name+'-test'
    assert fc(host, 'collect', '--no-fetch').returncode == 0
    assert 'opus-1' in (tmp_path / 'fc/matrix.md').read_text()


def test_codex_manifest_and_hook(host):
    root = Path(ROOT)
    shared = read(root / '.claude-plugin/plugin.json')
    assert (root / '.codex-plugin/plugin.json').is_file()
    manifest = read(root / '.codex-plugin/plugin.json')
    assert manifest['name'] == shared['name'] and manifest['version'] == shared['version']
    assert manifest['skills'] == './skills/'
    hook = invoke({**host,'PLUGIN_ROOT':ROOT}, root / 'hooks/thinktank-check.sh')
    assert 'ThinkTank' in hook.stdout and '/thinktank:' not in hook.stdout
