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


def carbon(env, offered='gemini-4-carbon-high', ready=True):
    if ready:
        (Path(env['HOME']) / '.gemini/config/projects').mkdir(parents=True, exist_ok=True)
    install(env, 'agy', '''
if [ "$1" = models ]; then echo "''' + offered + '''"; exit; fi
if [ "$1" = --help ]; then echo "legacy agy"; exit; fi
if [ "$1" != --project ] || [ "$2" != thinktank ]; then exit 1; fi
while [ $# -gt 0 ]; do
    if [ "$1" = --model ]; then echo "$2" >> "$HOME/agy.seen"; fi
    shift
done
echo '{"response":"Carbon answer","usage":{"input_tokens":3,"output_tokens":2}}'
''')


def test_deep_is_opt_in_shared_and_separate_from_normal_panels(host, tmp_path):
    claude(host)
    carbon(host)
    assert heads(host, 'deep', 'status').stdout.strip() == 'deep: off'
    assert not (tmp_path / '.config/thinktank').exists()
    assert heads(host, 'deep', 'on').stdout.strip() == 'deep: on'
    assert heads(host, 'reminder', 'off').returncode == 0
    assert heads(host, 'deep', 'status').stdout.strip() == 'deep: on'
    assert heads(host, 'default-panel').stdout.strip() == 'opus:1,sonnet:1,gemini:1'
    assert heads(host, 'default-panel', '--web', 'money').stdout.strip() == 'opus:2,sonnet:1'
    assert heads(host, 'default-panel', '--deep', '--web', 'money').returncode == 2
    assert 'carbon' not in heads(host, 'fallback', 'gemini').stdout
    host['THINKTANK_HOST'] = 'claude'
    assert heads(host, 'deep', 'status').stdout.strip() == 'deep: on'
    assert heads(host, 'deep', 'off').stdout.strip() == 'deep: off'
    assert heads(host, 'default-panel').stdout.strip() == 'sol:3'
    assert heads(host, 'reminder', 'status').stdout.strip() == 'reminder: off'
    assert heads(host, 'deep', 'invalid').returncode == 2
    assert not (tmp_path / 'user.json').exists()


def test_deep_runner_both_models_no_extra_gpt_or_paid_pins(host, tmp_path):
    claude(host)
    carbon(host)
    install(host, 'codex', 'echo wrong > "$HOME/codex.seen"')
    (tmp_path / 'user.json').write_text(json.dumps({'heads': {
        'sol': {'channel':'codex','model':'paid','panel':1},
        'gemini-carbon': {'channel':'agy','model':'gemini-4-carbon-high','family':'google','web':True}}}))
    assert heads(host, 'default-panel', '--deep').stdout.strip() == 'fable:1,gemini-carbon:1,opus:1'
    assert run(host, '--deep', '--heads', 'sol').returncode == 2
    assert not (tmp_path / 'run').exists()
    result = run(host, '--deep')
    assert result.returncode == 0 and 'ok=3 error=0' in result.stdout, result.stderr + result.stdout
    assert not (tmp_path / 'codex.seen').exists()
    for name, effort in [('fable', 'high'), ('opus','low')]:
        seen = read(tmp_path / (name+'-1.seen'))
        args = seen['argv']
        assert args[args.index('--effort')+1] == effort
        assert args[args.index('--tools')+1] == ''
        assert seen['input'] == (tmp_path / 'input.md').read_text()
        meta = read(tmp_path / ('run/out/'+name+'-1.meta.json'))
        assert meta['resolved_model'] == 'claude-'+name+'-test' and meta['effort'] == effort
    assert (tmp_path / 'agy.seen').read_text() == 'gemini-4-carbon-high\n'
    ledger = invoke(host, sys.executable, os.path.join(SCRIPTS, 'ledger.py'), 'run', '--topic', 'test')
    assert ledger.returncode == 0
    panel = read(tmp_path / 'run/summary.json')
    assert not panel['single_family'] and not panel['below_minimum']
    assert next(h['effort'] for h in panel['heads'] if h['head']=='fable-1') == 'high'
    assert run(host, '--deep').stdout.count('skip ') == 3
    assert (tmp_path / 'agy.seen').read_text() == 'gemini-4-carbon-high\n'
    assert run(host, '--heads', 'fable').returncode == 2


def test_deep_on_claude_host_keeps_claude_heads_in_agent_tool(host, tmp_path):
    host['THINKTANK_HOST'] = 'claude'
    carbon(host)
    install(host, 'claude', 'echo wrong > "$HOME/claude.seen"')
    assert heads(host, 'default-panel', '--deep').stdout.strip() == 'fable:1,gemini-carbon:1,opus:1'
    result = run(host, '--deep')
    assert result.returncode == 0 and 'ok=1 error=0' in result.stdout
    assert not (tmp_path / 'claude.seen').exists()
    assert (tmp_path / 'agy.seen').read_text() == 'gemini-4-carbon-high\n'
    assert (tmp_path / 'run/out/gemini-carbon-1.md').read_text().strip() == 'Carbon answer'
    assert not (tmp_path / 'run/out/fable-1.md').exists()


def test_deep_cannot_reuse_low_effort_answers(host, tmp_path):
    claude(host)
    carbon(host)
    assert run(host, '--heads', 'fable').returncode == 0
    assert read(tmp_path / 'run/out/fable-1.meta.json')['effort'] == 'low'
    assert run(host, '--deep').returncode == 2
    assert not (tmp_path / 'agy.seen').exists()


@pytest.mark.parametrize('override', [
    {'gemini-carbon': None}, {'fable': None}, {'opus': None},
    {'fable':{'channel':'codex','model':'fable'}},
    {'opus':{'channel':'openrouter','model':'paid/opus'}},
    {'gemini-carbon':{'channel':'agy','model':'gemini-4-neon-high'}},
    {'gemini-carbon':{'channel':'agy','model':'gemini-4-carbon-high','fallback':['or-gpt']}},
])
def test_deep_does_not_follow_replaced_heads(host, tmp_path, override):
    claude(host)
    carbon(host)
    (tmp_path / 'user.json').write_text(json.dumps({'heads': override}))
    p = heads(host, 'default-panel', '--deep')
    assert p.returncode == 2 and next(iter(override)) in p.stderr and not p.stdout


@pytest.mark.parametrize('offered,ready', [('gemini-4-neon-high', True), ('', True),
                                            ('gemini-4-carbon-high', False)])
def test_deep_missing_carbon_stops_before_sending_the_brief(host, tmp_path, offered, ready):
    claude(host)
    carbon(host, offered, ready)
    p = run(host, '--deep')
    assert p.returncode == 3 and 'Nothing was launched.' in p.stderr
    assert not list(tmp_path.glob('*.seen'))


def test_deep_requires_claude_plan_and_agy(host, tmp_path):
    claude(host)
    assert 'agy' in heads(host, 'default-panel', '--deep').stderr
    claude(host, auth='api_key')
    carbon(host)
    assert 'plan' in heads(host, 'default-panel', '--deep').stderr
    assert run(host, '--deep').returncode == 2
    assert not list(tmp_path.glob('*.seen'))


def test_fable_substitution_is_not_counted_as_fable(host, tmp_path):
    claude(host, 'reply["message"]["model"]="claude-opus-5-6"')
    result = run(host, '--heads','fable')
    assert result.returncode == 1 and 'ok=0 error=1' in result.stdout
    meta = read(tmp_path / 'run/out/fable-1.meta.json')
    assert meta['resolved_model'] == 'claude-opus-5-6' and meta['failure'] == 'missing_model'
    assert meta['prompt_tok'] == 15 and not (tmp_path / 'run/out/fable-1.md').exists()
    assert 'PRIVATE' not in (tmp_path / 'run/log/fable-1.log').read_text()


def test_factcheck_keeps_deep_out_of_web_work_and_records_fable_switch(host, tmp_path):
    claude(host, 'reply["message"]["model"]="claude-opus-5-6"')
    carbon(host)
    assert heads(host, 'deep', 'on').returncode == 0
    (tmp_path / 'text').write_text('Sample fact.')
    assert fc(host, 'init', 'text').returncode == 0
    (tmp_path / 'fc/claims.json').write_text('[{"id":"C1","span":"Sample fact.","claim":"Sample fact."}]')
    assert fc(host, 'prep', '--heads', 'gemini-carbon').returncode != 0
    assert fc(host, 'prep', '--heads', 'fable').returncode == 0
    fc(host, 'run')
    m = read(tmp_path / 'fc/out/fable-1.meta.json')
    assert m['status'] == 'error' and m['resolved_model'] == 'claude-opus-5-6'
    assert not (tmp_path / 'fc/out/fable-1.md').exists()
    assert not (tmp_path / 'agy.seen').exists()
