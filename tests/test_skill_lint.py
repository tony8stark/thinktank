# This lint does not validate flags per subcommand (only per script), or
# verify prose claims about behaviour.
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
    "available",  # Wrapped by thinktank.sh --available and factcheck.py available.
}
# Every FactCheck dispatcher entry is a user-facing workflow step or diagnostic.
INTERNAL_FACTCHECK = set()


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
        yield script, command[1] if command else None, FLAG.findall(args)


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


def dispatched(script):
    path = f"scripts/{script}"
    tree = ast.parse(read(path))
    if script == "heads.py":
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_main")
        commands = {}
        for branch in (n for n in ast.walk(main) if isinstance(n, ast.If)):
            test = branch.test
            if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                    and test.left.id == "cmd" and len(test.ops) == 1):
                continue
            op, = test.ops
            value, = test.comparators
            if isinstance(op, ast.Eq) and isinstance(value, ast.Constant):
                commands[value.value] = value.lineno
            if isinstance(op, ast.In) and isinstance(value, (ast.Set, ast.Tuple, ast.List)):
                commands.update({item.value: item.lineno for item in value.elts})
        return commands
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    mapping = next(n.value for n in main.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "cmds" for t in n.targets))
    return {key.value: key.lineno for key in mapping.keys}


def assert_clean(errors):
    assert not errors, "\n".join(errors)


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


def test_documented_flags_exist_in_their_script():
    flags = {name: set(FLAG.findall(read(f"scripts/{name}"))) for name in SCRIPTS}
    errors = []
    for path, number, refs in documented_interfaces():
        for name, command, mentioned in refs:
            for flag in mentioned:
                if flag not in flags[name]:
                    target = f"{name} {command}" if command else name
                    errors.append(f"{path}:{number}: {flag} not found in scripts/{target}")
    assert_clean(errors)


def test_flag_extraction_keeps_each_command_its_own_flags():
    assert list(references(
        'python3 "$TT/scripts/heads.py" agy-project --grant read_url; '
        '$FC init "$RUN" --context "passport; site" --from "$OLD"'
    )) == [("heads.py", "agy-project", ["--grant"]), ("factcheck.py", "init", ["--context", "--from"])]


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
