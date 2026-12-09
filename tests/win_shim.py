"""Windows only: start the program in argv[1] with the rest of the arguments. conftest.py puts this between a fake
CLI's `.cmd` file and Git Bash, so that the arguments reach the bash script as the caller wrote them."""
import subprocess, sys

sys.exit(subprocess.call(sys.argv[1:]))
