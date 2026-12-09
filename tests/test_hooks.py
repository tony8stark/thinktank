import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks/thinktank-check.sh"
REMINDER = (
    "thinktank-check: code review / audit / brainstorm / architecture / conclusion from data -> "
    "run /thinktank:thinktank (unless the user said off this session). Text with factual claims "
    "(tax, legal, forms, deadlines, prices, entry rules) going to publication or a final review -> "
    "/thinktank:factcheck. Single answer / code edit / prose / translation / mechanical step -> do not.\n"
)


def test_registered_hook_is_executable():
    config = json.loads((ROOT / "hooks/hooks.json").read_text())
    hook, = config["hooks"]["UserPromptSubmit"][0]["hooks"]
    # `bash <script>`: Claude Code on Windows runs hook commands in Git Bash, where the executable bit and the
    # shebang of a checked-out file are not something to rely on
    assert hook == {"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/thinktank-check.sh"'}
    assert HOOK.is_file() and (os.name == "nt" or os.access(HOOK, os.X_OK))


@pytest.mark.parametrize("xdg", [None, "", "config dir"])
def test_reminder_round_trip(tmp_path, xdg):
    env = {**os.environ, "HOME": str(tmp_path / "home")}
    env.pop("XDG_CONFIG_HOME", None)
    if xdg is not None:
        env["XDG_CONFIG_HOME"] = str(tmp_path / xdg) if xdg else ""
    switch = tmp_path / "home/.config/thinktank/reminder-off"   # XDG_CONFIG_HOME is ignored, like the registry path

    def command(*args):
        return subprocess.run([sys.executable, ROOT / "scripts/heads.py", "reminder", *args],
                              env=env, capture_output=True, text=True, timeout=5)

    def check_hook(expected):
        for stdin in (subprocess.DEVNULL, subprocess.PIPE):
            with subprocess.Popen(["bash", HOOK], env=env, stdin=stdin,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as p:
                try:
                    assert p.wait(timeout=3) == 0
                    assert p.stdout.read() == expected and p.stderr.read() == ""
                finally:
                    if p.poll() is None:
                        p.kill()

    check_hook(REMINDER)   # on by default: no file, the line prints
    for args, expected in [(("status",), "on"), (("on",), "on"), (("off",), "off"),
                           (("off",), "off"), (("status",), "off"), (("on",), "on"),
                           (("status",), "on")]:
        p = command(*args)
        assert (p.returncode, p.stdout, p.stderr) == (0, f"reminder: {expected}\n", "")
        assert switch.exists() == (expected == "off")
        check_hook(REMINDER if expected == "on" else "")
    for args in [(), ("bad",), ("on", "extra")]:
        p = command(*args)
        assert p.returncode == 2 and not p.stdout and "usage:" in p.stderr


def test_old_switch_file_is_ignored_and_removed(tmp_path):
    """The 1.7 and 1.8 switch file `reminder` no longer decides anything; any reminder command removes it."""
    env = {**os.environ, "HOME": str(tmp_path)}
    old = tmp_path / ".config/thinktank/reminder"
    old.parent.mkdir(parents=True); old.write_text("")
    p = subprocess.run(["bash", HOOK], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    assert (p.returncode, p.stdout) == (0, REMINDER)
    p = subprocess.run([sys.executable, ROOT / "scripts/heads.py", "reminder", "off"],
                       env=env, capture_output=True, text=True, timeout=5)
    assert p.stdout == "reminder: off\n" and not old.exists()
    p = subprocess.run(["bash", HOOK], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    assert (p.returncode, p.stdout) == (0, "")
