"""Windows only: start Git Bash (argv[1]) on a script with the rest of the arguments. conftest.py puts this between a
fake CLI's `.cmd` file and Git Bash. Every argument is passed in double quotes: Git Bash reads a bare \\"low\\" in a
command line as the start of a quoted string (the C runtime of real CLIs does not), and subprocess leaves an
argument without spaces unquoted."""
import subprocess, sys


def quoted(arg):
    text = subprocess.list2cmdline([arg])
    return text if text.startswith('"') else '"' + text + '"'


sys.exit(subprocess.call(" ".join(quoted(a) for a in sys.argv[1:])))
