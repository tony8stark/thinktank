"""Windows support for the suite. Nothing here runs on macOS or Linux.

The tests were written for POSIX: fake CLIs are scripts with a shebang, runners are started as `bash <script>`, a
temp HOME isolates the user's files. On Windows (CI: windows-latest, with Git for Windows) the same tests run through
four adapters, so that their bodies stay the same on every system:
- `bash` and `/bin/bash` as a program name mean Git Bash, never C:\\Windows\\System32\\bash.exe (WSL);
- an environment with HOME also gets USERPROFILE, which is what Python's expanduser reads there;
- making a shebang script executable (Path.chmod with an x bit) also writes `<name>.cmd` next to it, which is what
  Windows can start and what shutil.which finds;
- PYTHONUTF8 is set for child processes, as scripts/python.sh sets it for real runs.
A test that checks POSIX-only behaviour (signals, process groups, file modes, symlinks) is skipped with its reason
in WINDOWS_SKIPS below."""
import os, pathlib, shutil, subprocess, sys

import pytest

WINDOWS = os.name == "nt"


def git_bash():
    git = shutil.which("git")
    roots = [os.path.dirname(os.path.dirname(git))] if git else []
    roots += [os.path.join(os.environ.get(v, ""), "Git") for v in ("ProgramFiles", "ProgramW6432", "LOCALAPPDATA")]
    for root in roots:
        exe = os.path.join(root, "bin", "bash.exe")
        if os.path.isfile(exe): return exe
    raise RuntimeError("Git for Windows (Git Bash) not found")


# test id fragment -> why it cannot hold on Windows
MODES = "POSIX owner and mode bits; on Windows the registry file is guarded by the ACL of the user's profile"
FAKE_PYTHON = "puts a bash wrapper named python3 on PATH to watch the runner's calls; on Windows the runner starts the interpreter by its path"
WINDOWS_SKIPS = {
    "test_runner_local_queue_budget": FAKE_PYTHON,
    "test_runner_classifies_final_failures_with_or_without_fallback": FAKE_PYTHON,
    "test_runner_term_kills_child": "POSIX signals sent to the runner; what a stopped run leaves behind is on the manual checklist",
    "test_weekly_check": ".github/models-check.sh runs only in the Linux workflow",
    "test_set_create_replace_preserve_mode_order_and_model": MODES,
    "test_set_symlink_survives": MODES,
    "test_command_registry_security": MODES,
    "test_set_will_not_launder_an_untrusted_command_file": MODES,
}

if WINDOWS:
    GIT_BASH = git_bash()
    SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "win_shim.py")
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "heads_for_conftest", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "heads.py"))
    HEADS = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(HEADS)
    os.environ["PYTHONUTF8"] = "1"
    os.environ.setdefault("HOME", os.path.expanduser("~"))

    class Popen(subprocess.Popen):
        def __init__(self, args, *a, **kw):
            if isinstance(args, (list, tuple)) and args and str(args[0]) in ("bash", "/bin/bash"):
                args = [GIT_BASH, *args[1:]]
            env = kw.get("env")
            if env is not None and "HOME" in env:
                kw["env"] = {**env, "USERPROFILE": env["HOME"]}
            super().__init__(args, *a, **kw)
            # A test that gives up on a child (subprocess.run timeout, p.kill()) must end the child's whole tree:
            # a surviving grandchild keeps the pipes open and the test would wait for it forever.
            self.thinktank_job = HEADS.win_job(self)

        def kill(self):
            # one pass only: a test may replace subprocess.Popen, and kill_tree itself starts taskkill
            if getattr(self, "thinktank_job", None) and not getattr(self, "thinktank_killing", False):
                self.thinktank_killing = True
                HEADS.kill_tree(self)
            else: super().kill()
    subprocess.Popen = Popen

    _chmod = pathlib.Path.chmod
    def chmod(self, mode, **kw):
        if mode & 0o111 and self.is_file():
            with open(self, "rb") as f: first = f.readline().decode("utf-8", "replace").strip()
            if first.startswith("#!"):
                # A bash fake is started through Python: cmd.exe hands %* over as raw text, and Git Bash reads
                # \"low\" in raw text differently from the C runtime every real CLI uses, so Python re-quotes it.
                if first.endswith(("bash", "sh")): runner = f'"{sys.executable}" "{SHIM}" "{GIT_BASH}"'
                else: runner = f'"{first[2:].strip()}"'
                self.with_name(self.name + ".cmd").write_text(f'@{runner} "%~dp0{self.name}" %*\n')
        return _chmod(self, mode, **kw)
    pathlib.Path.chmod = chmod

    _setenv = pytest.MonkeyPatch.setenv
    def setenv(self, name, value, prepend=None):
        if name == "HOME": _setenv(self, "USERPROFILE", value)
        return _setenv(self, name, value, prepend)
    pytest.MonkeyPatch.setenv = setenv


def pytest_collection_modifyitems(config, items):
    if not WINDOWS: return
    for item in items:
        for fragment, reason in WINDOWS_SKIPS.items():
            if fragment in item.nodeid:
                item.add_marker(pytest.mark.skip(reason="Windows: " + reason)); break


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """A failed test shows the head logs it left in its temp directory: CI is the only place Windows runs."""
    outcome = yield
    report = outcome.get_result()
    tmp = item.funcargs.get("tmp_path") if hasattr(item, "funcargs") else None
    if report.when != "call" or not report.failed or tmp is None: return
    parts = []
    for path in sorted(tmp.rglob("*.log"))[:12]:
        try: parts.append(f"--- {path.relative_to(tmp)}\n" + path.read_bytes()[-1500:].decode("utf-8", "replace"))
        except OSError: pass
    if parts: report.sections.append(("logs in tmp_path", "\n".join(parts)))
