# This lint checks flags in explicit calls against the subcommand or mode.
# No heads.py subcommand needs a script-wide fallback. Detached flags are
# checked only per script. It does not validate values, positional arguments,
# argparse abbreviations, or prose claims about behaviour.
"""Offline checks for literal interfaces shared by the plugin docs and code."""
import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("skills/thinktank/SKILL.md", "skills/factcheck/SKILL.md")
DOCS = (*SKILLS, "README.md", "AGENTS.md", *sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "skills").glob("*/brief-*.md")
))

SCRIPTS = ("heads.py", "factcheck.py", "thinktank.sh", "ledger.py")
SCRIPT_REF = re.compile(r'(?<![\w.-])(?P<script>heads\.py|factcheck\.py|thinktank\.sh|ledger\.py|\$FC)(?![\w./-])')
SUBCOMMAND = re.compile(r"\s+([a-zA-Z0-9_-]+)(?![\w./-])")
FLAG = re.compile(r"(?<![\w-])--[a-zA-Z0-9][\w-]*")
SPAN = re.compile(r"`([^`]+)`")
SEPARATOR = re.compile(r"""'[^']*'|"[^"]*"|[;&|]+""")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
SHELL_FENCES = {"", "sh", "shell", "bash", "zsh", "fish", "ksh", "dash", "csh", "tcsh"}
REPO_PATH = re.compile(
    r"(?<![\w./~-])(?:(?:\$\w+|\$\{\w+\}|<root>)/)?"
    r"((?:scripts|hooks|agents|skills|\.github|tests)/(?:[\w.*-]+/)*[\w.*-]*)"
)

# Runner plumbing. These do not need instructions for a skill author to call directly.
INTERNAL_HEADS = {
    "call", "agy-run", "agy-project", "model", "failure-class", "resolved-model", "fallback",
    "answer-check",  # Runner check for an empty answer or refusal.
    "with-timeout",  # thinktank.sh on Windows: timeout and process-tree kill.
    "available",  # Wrapped by thinktank.sh --available and factcheck.py available.
}
# Every FactCheck dispatcher entry is a user-facing workflow step or diagnostic.
INTERNAL_FACTCHECK = set()

# Detached spans can describe a child CLI. Only these options are shared with
# that prose. In explicit calls, only options of the named parser count.
CHILD_FLAGS = {
    "heads.py": {
        "--input-format", "--output-format", "--print-timeout", "--project",  # agy
        "--plugin-dir",  # claude, when discussing loading the plugin
    },
    "factcheck.py": {"--skip-git-repo-check"},  # codex exec
    "thinktank.sh": {"--skip-git-repo-check"},  # codex exec
}


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def lines(paths=DOCS):
    for path in paths:
        for number, line in enumerate(read(path).splitlines(), 1):
            yield path, number, line


def code_lines():
    """Keep source locations and fence context, without treating ordinary prose as shell."""
    for path in DOCS:
        fence = None
        shell = False
        for number, line in enumerate(read(path).splitlines(), 1):
            marker = FENCE.match(line)
            if fence is None and marker:
                fence = marker[1]
                info = marker[2].lower().split()
                shell = (info[0] if info else "") in SHELL_FENCES
                continue
            if fence and marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = None
                continue
            yield path, number, line, ([line] if shell else []) if fence else SPAN.findall(line)
        assert fence is None, f"{path}: unclosed code fence"


def references(fragment):
    """Yield (script, optional subcommand, flags) for each explicit script reference."""
    refs = list(SCRIPT_REF.finditer(fragment))
    for index, ref in enumerate(refs):
        script = "factcheck.py" if ref["script"] == "$FC" else ref["script"]
        end = refs[index + 1].start() if index + 1 < len(refs) else len(fragment)
        args = fragment[ref.end():end]
        # Drop the closing quote on a quoted script path before scanning the arguments.
        if args.startswith(("'", '"')):
            args = args[1:]
        args = next((args[:m.start()] for m in SEPARATOR.finditer(args) if m[0][0] in ";&|"), args)
        command = SUBCOMMAND.match(args) if script in {"heads.py", "factcheck.py"} else None
        command = command[1] if command else None
        if command == "agy-run":
            args = re.split(r"\s--(?=\s|$)", args, maxsplit=1)[0]
        flags = FLAG.findall(args)
        if flags and script == "ledger.py":
            command = "stats" if "--stats" in flags else "record"
        if flags and script == "thinktank.sh":
            command = "available" if re.match(r"\s+--available(?:\s|$)", args) else "run"
        yield script, command, flags


def documented_interfaces():
    """Associate detached flag spans only with an unambiguous script on that line.

    A flag-only "Add ..." line can also extend the immediately preceding example.
    In mixed-script prose, flags inside commands still count, but detached flags
    have no unambiguous owner.
    """
    prior = None
    for path, number, line, fragments in code_lines():
        refs = [ref for part in fragments for ref in references(part)]
        owners = {script for script, _, _ in refs}
        if not owners and line.lstrip().startswith("Add ") and prior and prior[0] == path:
            owners = prior[1]
        if len(owners) == 1:
            owner, = owners
            for part in fragments:
                if part.lstrip().startswith("--"):
                    refs.append((owner, None, FLAG.findall(part)))
        yield path, number, refs
        if line.strip():
            prior = path, {script for script, _, _ in refs}


def functions(tree):
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def scope_nodes(node):
    """Walk one function's scope, including branches and exception handlers."""
    yield node
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            yield from scope_nodes(child)


def required_function(defs, name, script):
    assert name in defs, f"{script}: expected a top-level {name} function"
    return defs[name]


def heads_branches(main):
    for branch in (n for n in scope_nodes(main) if isinstance(n, ast.If)):
        test = branch.test
        if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == "cmd" and len(test.ops) == 1):
            continue
        op, = test.ops
        value, = test.comparators
        if isinstance(op, ast.Eq):
            keys = [value]
        elif isinstance(op, ast.In) and isinstance(value, (ast.Set, ast.Tuple, ast.List)):
            keys = value.elts
        else:
            # Only positive dispatch guards are supported.
            if isinstance(op, (ast.In, ast.Eq)):
                raise AssertionError(f"heads.py:{branch.lineno}: unsupported cmd comparison in dispatch")
            continue
        for key in keys:
            assert isinstance(key, ast.Constant) and isinstance(key.value, str), (
                f"heads.py:{branch.lineno}: expected literal cmd names in dispatch")
            yield key, branch


def factcheck_dispatch(main):
    mapping = next((n.value for n in scope_nodes(main) if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "cmds" for t in n.targets)), None)
    assert isinstance(mapping, ast.Dict) and mapping.keys, "factcheck.py: expected a nonempty literal cmds mapping"
    for key, handler in zip(mapping.keys, mapping.values):
        assert isinstance(key, ast.Constant) and isinstance(key.value, str) and isinstance(handler, ast.Name), (
            f"factcheck.py:{mapping.lineno}: expected literal command names mapped to handler names")
        yield key, handler


def dispatch_nodes(script, defs):
    if script == "heads.py":
        commands = list(heads_branches(required_function(defs, "_main", script)))
        assert commands, "heads.py: expected literal cmd dispatch branches in _main"
    else:
        commands = list(factcheck_dispatch(required_function(defs, "main", script)))
    return commands


def dispatched(script):
    defs = functions(ast.parse(read(f"scripts/{script}")))
    return {key.value: key.lineno for key, _ in dispatch_nodes(script, defs)}


def assert_clean(errors):
    if errors:
        raise AssertionError("\n".join(errors))


@pytest.mark.parametrize(("script", "internal"), [
    ("heads.py", INTERNAL_HEADS), ("factcheck.py", INTERNAL_FACTCHECK),
])
def test_documented_subcommands_match_dispatch(script, internal):
    actual = dispatched(script)
    mentioned, errors = set(), []
    for path, number, refs in documented_interfaces():
        for name, command, _ in refs:
            if name != script or command is None:
                continue
            mentioned.add(command)
            if command not in actual:
                errors.append(f"{path}:{number}: {script} {command} is not dispatched")
    for command in sorted(actual.keys() - mentioned - internal):
        errors.append(f"scripts/{script}:{actual[command]}: {command} is not mentioned in the checked docs")
    for command in sorted(internal - actual.keys()):
        errors.append(f"scripts/{script}: internal allowlist entry {command} is no longer dispatched")
    assert_clean(errors)


def is_flag(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and FLAG.fullmatch(node.value)


def literal(node, shape):
    try:
        return ast.literal_eval(node)
    except (TypeError, ValueError) as exc:
        raise AssertionError(f"line {node.lineno}: unsupported {shape}") from exc


def parser_flags(block, constants=None):
    """Read literal argparse registrations and one-variable option loops."""
    flags = set()

    def visit(node, variables):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.For) and any(
                is_call(child, "add_argument") for stmt in node.body for child in scope_nodes(stmt)):
            assert isinstance(node.target, ast.Name), f"line {node.lineno}: unsupported argparse option loop target"
            values = ((constants or {}).get(node.iter.id) if isinstance(node.iter, ast.Name)
                      else literal(node.iter, "argparse option loop iterable"))
            assert isinstance(values, (tuple, list, set)) and values and all(isinstance(v, str) for v in values), (
                f"line {node.lineno}: expected a nonempty argparse option loop of string literals")
            for value in values:
                for stmt in node.body:
                    visit(stmt, {**variables, node.target.id: value})
            for stmt in node.orelse:
                visit(stmt, variables)
            return
        if is_call(node, "add_argument"):
            assert node.args, f"line {node.lineno}: expected positional names in argparse add_argument"
            for arg in node.args:
                value = argument_name(arg, variables)
                if FLAG.fullmatch(value):
                    flags.add(value)
        if is_call(node, "ArgumentParser"):
            help_kw = next((kw.value for kw in node.keywords if kw.arg == "add_help"), None)
            if help_kw is None or literal(help_kw, "ArgumentParser add_help"):
                flags.add("--help")
        for child in ast.iter_child_nodes(node):
            visit(child, variables)

    for stmt in block:
        visit(stmt, {})
    return flags


def is_call(node, name):
    return isinstance(node, ast.Call) and (
        isinstance(node.func, ast.Attribute) and node.func.attr == name
        or isinstance(node.func, ast.Name) and node.func.id == name
    )


def argument_name(arg, variables):
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    if isinstance(arg, ast.Name) and arg.id in variables:
        return variables[arg.id]
    # ledger: "--" + key.replace("_", "-")
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
        call = arg.right
        if (is_call(call, "replace") and isinstance(call.func, ast.Attribute) and not call.keywords
                and isinstance(call.func.value, ast.Name) and call.func.value.id in variables
                and isinstance(arg.left, ast.Constant) and isinstance(arg.left.value, str)):
            return arg.left.value + variables[call.func.value.id].replace(
                *[literal(value, "argparse option name replacement") for value in call.args])
    raise AssertionError(f"line {arg.lineno}: unsupported argparse option name expression")


def factcheck_flags(handler):
    flags = parser_flags(handler.body)
    for node in scope_nodes(handler):
        if is_call(node, "opt"):
            assert len(node.args) >= 2 and is_flag(node.args[1]), (
                f"factcheck.py:{node.lineno}: expected opt(args, '--flag', ...) shape")
            flags.add(node.args[1].value)
        if (isinstance(node, ast.Compare) and is_flag(node.left) and len(node.ops) == 1
                and isinstance(node.ops[0], (ast.In, ast.NotIn)) and isinstance(node.comparators[0], ast.Name)
                and node.comparators[0].id == "args"):
            flags.add(node.left.value)
    return flags


def shell_flags(source):
    # Remove shell comments without treating a quoted hash or $# as a comment.
    comment = re.compile(r"""'[^'\n]*'|"[^"\n]*"|(?<![^\s;|&()])#[^\n]*""", re.M)
    source = comment.sub(lambda m: "" if m[0].startswith("#") else m[0], source)
    loop = re.search(
        r'^\s*while\s+\[ \$# -gt 0 \];\s*do\s+case "\$1"\s+in\s*'
        r'(.*?)\besac(?:\s*;\s*|\s+)done\b', source, re.M | re.S)
    assert loop, 'thinktank.sh: expected while/do case "$1" in ... esac/done option dispatch'
    available = re.search(r'^\[ "\$\{1:-\}" = "(--[\w-]+)" \] && exec ', source, re.M)
    assert available, "thinktank.sh: expected a standalone option that execs the available command"
    run = set()
    for arm in re.finditer(r"(?:^|;;)\s*(?:\(\s*)?([^()\n]+)\)", loop[1], re.M):
        for word in arm[1].strip().split("|"):
            flag = word.strip()
            if FLAG.fullmatch(flag):
                run.add(flag)
            elif flag.startswith("--"):
                raise AssertionError(f"thinktank.sh: unsupported option case arm {arm[1]!r}")
    assert run, "thinktank.sh: no literal long flags found in option case arms"
    return {"run": run, "available": {available[1]}}


def accepted_flags(script):
    source = read(f"scripts/{script}")
    if script == "thinktank.sh":
        return shell_flags(source)
    tree = ast.parse(source)
    defs = functions(tree)
    if script == "heads.py":
        return {key.value: parser_flags(branch.body) for key, branch in dispatch_nodes(script, defs)}
    if script == "factcheck.py":
        return {key.value: factcheck_flags(required_function(defs, handler.id, script))
                for key, handler in dispatch_nodes(script, defs)}
    main = required_function(defs, "main", script)
    constants = {n.targets[0].id: literal(n.value, "ledger finding counts") for n in tree.body
                 if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                 and n.targets[0].id == "FINDING_COUNTS"}
    all_flags = parser_flags(main.body, constants)
    # Only flags read by print_stats affect that mode. Record-only flags
    # there are silently ignored.
    stats_call = next((n for n in scope_nodes(main) if is_call(n, "print_stats")), None)
    assert stats_call, "ledger.py: expected a print_stats call in main"
    args = [*stats_call.args, *(kw.value for kw in stats_call.keywords)]
    assert args and all(isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name)
                        and arg.value.id == "args" for arg in args), (
        "ledger.py: expected args.<option> as the print_stats arguments")
    mode_flags = {"--stats", *("--" + arg.attr.replace("_", "-") for arg in args)}
    assert mode_flags <= all_flags, f"ledger.py: unregistered print_stats flags {mode_flags - all_flags}"
    return {"record": all_flags - mode_flags, "stats": mode_flags | (all_flags & {"--help"})}


def test_documented_flags_exist_in_their_script():
    flags = {name: accepted_flags(name) for name in SCRIPTS}
    script_flags = {name: set().union(*commands.values(), CHILD_FLAGS.get(name, ()))
                    for name, commands in flags.items()}
    errors = []
    for path, number, refs in documented_interfaces():
        for name, command, mentioned in refs:
            for flag in mentioned:
                accepted = script_flags[name] if command is None else flags[name].get(command, set())
                if flag not in accepted:
                    target = f"{name} {command}" if command else name
                    errors.append(f"{path}:{number}: {flag} not found in scripts/{target}")
    assert_clean(errors)


def test_flag_extraction_keeps_each_command_its_own_flags():
    assert list(references(
        'python3 "$TT/scripts/heads.py" agy-project --grant read_url; '
        '$FC init "$RUN" --context "passport; site" --from "$OLD"'
    )) == [("heads.py", "agy-project", ["--grant"]), ("factcheck.py", "init", ["--context", "--from"])]


@pytest.mark.parametrize("invalid,valid,script,command,flag", [
    ("$FC init $RUN $SOURCE --deep", "$FC prep $RUN --deep", "factcheck.py", "init", "--deep"),
    ("$FC prep $RUN --since", "$FC misses --since", "factcheck.py", "prep", "--since"),
    ("heads.py models --timeout", "heads.py call sol brief out log --timeout", "heads.py", "models", "--timeout"),
    ("heads.py call sol brief out log --log", "heads.py agy-run --log", "heads.py", "call", "--log"),
    ("heads.py set sol null --grant", "heads.py agy-project proj folder --grant", "heads.py", "set", "--grant"),
    ("heads.py update-check --web", "heads.py call sol brief out log --web", "heads.py", "update-check", "--web"),
    ("ledger.py $RUN --last 5", "ledger.py --stats --last 5", "ledger.py", "record", "--last"),
    ("ledger.py --stats --hits sol-1=2", "ledger.py $RUN --hits sol-1=2", "ledger.py", "stats", "--hits"),
    ("thinktank.sh --available --heads sol:3", "thinktank.sh $RUN $BRIEF --heads sol:3",
     "thinktank.sh", "available", "--heads"),
])
def test_wrong_command_flag_is_reported(monkeypatch, invalid, valid, script, command, flag):
    monkeypatch.setattr(__import__(__name__), "code_lines",
                        lambda: iter([("README.md", 41, valid, [valid]), ("README.md", 42, invalid, [invalid])]))
    with pytest.raises(AssertionError) as error:
        test_documented_flags_exist_in_their_script()
    assert str(error.value) == f"README.md:42: {flag} not found in scripts/{script} {command}"


@pytest.mark.parametrize("script,inventory", [
    ("heads.py", {"models": set(), "call": {"--timeout", "--web"}, "agy-project": {"--grant"}}),
    ("factcheck.py", {"setup": set(), "prep": {"--heads", "--deep"}, "collect": {"--no-fetch"}}),
    ("ledger.py", {"record": {"--topic", "--hits"}, "stats": {"--since", "--last"}}),
    ("thinktank.sh", {"run": {"--heads", "--timeout"}, "available": {"--available"}}),
])
def test_parser_inventory_has_known_commands_and_flags(script, inventory):
    actual = accepted_flags(script)
    assert inventory.keys() <= actual.keys(), f"{script}: parser commands missing from {actual.keys()}"
    for command, flags in inventory.items():
        assert flags <= actual[command], f"{script} {command}: parser flags missing from {actual[command]}"
    if script in ("heads.py", "factcheck.py"):
        assert actual.keys() == dispatched(script).keys()


def test_heads_dispatch_walks_nested_try_with_and_elif():
    main, = ast.parse('''def _main(cmd):
    try:
        with open("path"):
            if cmd == "a":
                print("a")
            elif cmd == "b":
                print("b")
    except OSError:
        pass
''').body
    assert {key.value for key, _ in heads_branches(main)} == {"a", "b"}


@pytest.mark.parametrize("factory", ["argparse.ArgumentParser", "ArgumentParser"])
def test_argparse_constructor_shapes(factory):
    block = ast.parse(f'p = {factory}()\np.add_argument("--known")').body
    assert parser_flags(block) == {"--known", "--help"}


def test_ledger_stats_keyword_arguments(monkeypatch):
    original = read
    monkeypatch.setattr(__import__(__name__), "read", lambda path: original(path).replace(
        "print_stats(args.since, args.last)", "print_stats(since=args.since, last=args.last)"))
    assert accepted_flags("ledger.py")["stats"] == {"--help", "--stats", "--since", "--last"}


def test_shell_parser_accepts_comments_and_multiline_arms(monkeypatch):
    original = read
    monkeypatch.setattr(__import__(__name__), "read", lambda path: original(path).replace(
        'shift 2;; --timeout)', 'shift 2;;# --bogus) is just commentary\n  --timeout)')
        .replace('case "$1" in\n', 'case "$1" in # --bogus)\n # --also-bogus)\n', 1)
        .replace(';; esac; done', ';; # final arm\n esac\n done', 1))
    assert accepted_flags("thinktank.sh")["run"] == {"--heads", "--timeout"}


def test_missing_shell_case_patterns_report_shape(monkeypatch):
    original = read
    monkeypatch.setattr(__import__(__name__), "read", lambda path: original(path).replace(
        "--heads)", "heads)", 1).replace("--timeout)", "timeout)", 1))
    with pytest.raises(AssertionError, match=r"thinktank\.sh:.*case arm"):
        accepted_flags("thinktank.sh")


def test_detached_flags_allow_child_cli_but_not_other_source_strings(monkeypatch):
    def examples():
        yield "README.md", 42, "", ["heads.py", "--input-format", "--plugin-dir", "--timeout", "--protocol"]
        yield "README.md", 43, "", ["factcheck.py", "--skip-git-repo-check", "--headless"]
        yield "README.md", 44, "", ["thinktank.sh", "--skip-git-repo-check"]
        yield "README.md", 45, "", ["thinktank.sh $RUN $BRIEF --skip-git-repo-check"]
    monkeypatch.setattr(__import__(__name__), "code_lines", examples)
    with pytest.raises(AssertionError) as error:
        test_documented_flags_exist_in_their_script()
    assert str(error.value).splitlines() == [
        "README.md:42: --protocol not found in scripts/heads.py",
        "README.md:43: --headless not found in scripts/factcheck.py",
        "README.md:45: --skip-git-repo-check not found in scripts/thinktank.sh run",
    ]


NAMED_HEAD = re.compile(r"`([\w-]+)`\s+\((codex|agy),\s*([\w./~-]+)(?=[,):])")
SPEC = re.compile(r"[\w-]+(?:@[\w-]+)?:\d+(?:,[\w-]+(?:@[\w-]+)?:\d+)*")


def test_shipped_heads_and_model_ids_match_registry():
    registry = json.loads(read("scripts/heads.json"))["heads"]
    errors = []
    for path, number, line in lines((*SKILLS, "README.md")):
        names = list(NAMED_HEAD.findall(line))
        if line.lstrip().startswith("|"):
            for span in SPAN.findall(line):
                if SPEC.fullmatch(span):
                    names.extend((spec.split(":")[0].split("@")[0], "", "") for spec in span.split(","))
        for name, channel, model in names:
            if name not in registry:
                errors.append(f"{path}:{number}: shipped head {name} missing in scripts/heads.json")
                continue
            entry = registry[name]
            if channel and channel != entry["channel"]:
                errors.append(f"{path}:{number}: {name} channel {channel}, registry has {entry['channel']}")
            ids = {entry["model"]}
            if entry["channel"] == "agy" and entry.get("effort", "-") != "-":
                ids.add(f"{entry['model']}-{entry['effort']}")
            if model and model not in ids:
                errors.append(f"{path}:{number}: {name} model {model}, registry has {', '.join(sorted(ids))}")
    assert_clean(errors)


def test_documented_plugin_agent_types_match_frontmatter():
    skill_names = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
    agent_ref = re.compile(r"(?<![/\w])thinktank:([\w-]+)")
    named_in_skills, errors = set(), []
    for path, number, line in lines():
        if path in SKILLS:
            named_in_skills.update(m[1] for m in re.finditer(r"\bagents/([\w-]+)\.md\b", line))
        for name in agent_ref.findall(line):
            if name in skill_names:
                continue
            if path in SKILLS:
                named_in_skills.add(name)
            agent = f"agents/{name}.md"
            if not (ROOT / agent).is_file():
                errors.append(f"{path}:{number}: thinktank:{name} has no {agent}")
                continue
            frontmatter = read(agent).split("---", 2)
            if (len(frontmatter) != 3 or frontmatter[0].strip()
                    or not re.search(rf"^name:\s*{re.escape(name)}[ \t]*$", frontmatter[1], re.M)):
                errors.append(f"{path}:{number}: thinktank:{name} does not match {agent} frontmatter name")
    for path in sorted((ROOT / "agents").glob("*.md")):
        if path.stem not in named_in_skills:
            errors.append(f"agents/{path.name}: thinktank:{path.stem} not mentioned in either SKILL.md")
    assert_clean(errors)


def test_documented_repo_paths_exist():
    errors = []
    for path, number, line in lines():
        for span in SPAN.findall(line):
            for token in REPO_PATH.findall(span):
                # An ellipsis stands for files in the preceding directory.
                target = token.removesuffix("...") if token.endswith("/...") else token
                # Directory globs describe a set of files. At least one must exist.
                if not (any(ROOT.glob(target)) if "*" in target else (ROOT / target).exists()):
                    errors.append(f"{path}:{number}: repo path {token} not found")
    assert_clean(errors)


@pytest.mark.parametrize(("label", "text_pattern", "sources"), [
    ("agy part size", r"parts of ([\d,]+) bytes", (
        ("scripts/heads.py", r"^AGY_PART_BYTES\s*=\s*([\d_]+)"),
    )),
    ("OpenCode brief limit", r"OpenCode head[^.\n]*?(?:over|limit) ([\d,]+) bytes", (
        ("scripts/thinktank.sh", r'opencode.*?\$BRIEF_BYTES" -gt ([\d_]+)'),
        ("scripts/factcheck.py", r'ch == "opencode" and size > ([\d_]+)'),
    )),
    ("runner default timeout", r"--timeout SEC[^.\n]*?default ([\d,]+)", (
        ("scripts/thinktank.sh", r"\bTIMEOUT=([\d_]+)"),
    )),
])
def test_documented_numeric_limits_match_code(label, text_pattern, sources):
    stated = [(path, number, match[1]) for path, number, line in lines()
              for match in re.finditer(text_pattern, line, re.I)]
    assert stated, f"{', '.join(DOCS)}: no documented value for {label} matching {text_pattern}"
    errors = []
    for script, pattern in sources:
        source = read(script)
        value = re.search(pattern, source, re.M)
        assert value, f"{script}: could not locate {label} matching {pattern}"
        source_line = source.count("\n", 0, value.start()) + 1
        for path, number, token in stated:
            if int(token.replace(",", "")) != int(value[1].replace("_", "")):
                errors.append(f"{path}:{number}: {label} {token}, {script}:{source_line} has {value[1]}")
    assert_clean(errors)



def test_factcheck_short_form_requires_explicit_prefix(monkeypatch):
    def examples():
        yield SKILLS[1], 1, "", ["packet $RUN --bogus", "$FC collect $RUN --no-fetch"]
    monkeypatch.setattr(__import__(__name__), "code_lines", examples)
    assert list(documented_interfaces()) == [
        (SKILLS[1], 1, [("factcheck.py", "collect", ["--no-fetch"])])
    ]


def test_non_shell_fences_are_not_scanned(monkeypatch):
    monkeypatch.setattr(__import__(__name__), "read", lambda _: (
        '```json\n{"example":"`$FC bogus`"}\n```\n'
        '```mermaid\nheads.py bogus\n```\n'
        '```\n$FC collect\n```\n'
        '```bash\n$FC prep\n```\n'))
    fragments = [part for path, _, _, parts in code_lines() if path == DOCS[0] for part in parts]
    assert fragments == ["$FC collect", "$FC prep"]


def test_skill_invocations_without_slashes_are_not_agents(monkeypatch):
    original = read
    monkeypatch.setattr(__import__(__name__), "read", lambda path: original(path) + (
        "\n`thinktank:thinktank` and `thinktank:factcheck`\n" if path == "README.md" else ""))
    test_documented_plugin_agent_types_match_frontmatter()


def test_shipped_head_model_linted_in_readme(monkeypatch):
    original = read
    monkeypatch.setattr(__import__(__name__), "read", lambda path: original(path) + (
        "\n`sol` (codex, deliberately-wrong-model)\n" if path == "README.md" else ""))
    with pytest.raises(AssertionError, match=r"README\.md:.*deliberately-wrong-model"):
        test_shipped_heads_and_model_ids_match_registry()


def test_missing_numeric_limit_reports_file_and_phrase_pattern():
    pattern = r"numbers stated as ([0-9]+) widgets"
    with pytest.raises(AssertionError) as error:
        test_documented_numeric_limits_match_code("widget count", pattern, ())
    assert "README.md" in str(error.value) and pattern in str(error.value)
