#!/usr/bin/env python3
"""Pin a ThinkTank run to the git revision its material comes from.

Usage:
  revision.py <run-dir> [repo-dir] [--cat PATH ...]

Writes run-dir/source.json (repository name, commit, branch, dirty flag) and
prints a block for the brief's Material section. With --cat it also prints each
named file as it is in that commit, with line numbers, so a head can cite
path:line that exists. Nothing is written when the directory is not a git
repository or a named path is not in the commit.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


class RevisionError(Exception):
    pass


def git(repo, *args, text=True):
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=text)
    except OSError as e:
        raise RevisionError(f"cannot run git: {e}")
    if r.returncode != 0:
        raise RevisionError((r.stderr if text else r.stderr.decode("utf-8", "replace")).strip() or "git failed")
    return r.stdout


def read_source(repo_dir):
    try:
        top = git(repo_dir, "rev-parse", "--show-toplevel").strip()
        commit = git(top, "rev-parse", "--verify", "HEAD").strip()
    except RevisionError:
        raise RevisionError(f"not a git repository with a commit: {repo_dir}")
    branch = git(top, "rev-parse", "--abbrev-ref", "HEAD").strip()
    dirty = [line[3:] for line in git(top, "status", "--porcelain", "--untracked-files=all").splitlines() if line]
    source = {"repo": os.path.basename(top), "commit": commit, "branch": None if branch == "HEAD" else branch,
              "dirty": bool(dirty), "dirty_files": len(dirty)}
    return top, source, dirty


def numbered(top, commit, paths):
    parts = []
    for path in paths:
        try:
            raw = git(top, "show", f"{commit}:{path}", text=False)
        except RevisionError:
            raise RevisionError(f"{path} is not a file in commit {commit[:12]}")
        lines = raw.decode("utf-8", "replace").splitlines()
        body = "".join(f"{number:6d}\t{line}\n" for number, line in enumerate(lines, 1))
        parts.append(f"## {path} @ {commit[:12]}\n```\n{body}```\n")
    return "\n".join(parts)


def block(source):
    state = "clean"
    if source["dirty"]:
        state = (f"{source['dirty_files']} uncommitted files: the working tree differs from this commit, "
                 "review the commit and do not cite the uncommitted state")
    where = f"repository {source['repo']}, " + (f"branch {source['branch']}" if source["branch"] else "detached HEAD")
    return (f"Revision: {source['commit']} ({where}, {state})\n"
            "Cite every place in the code as path:line in this revision, from the numbered material below. "
            "Do not cite a line you cannot see.\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("run_dir")
    parser.add_argument("repo_dir", nargs="?", default=".")
    parser.add_argument("--cat", nargs="+", default=[], metavar="PATH")
    args = parser.parse_args(argv)
    try:
        top, source, dirty = read_source(args.repo_dir)
        files = numbered(top, source["commit"], args.cat)
    except RevisionError as e:
        print(f"revision.py: {e}", file=sys.stderr)
        return 1
    changed = [path for path in args.cat if path in dirty]
    if changed:
        print(f"warning: {', '.join(changed)} have uncommitted changes; the committed text is printed", file=sys.stderr)
    run = Path(args.run_dir)
    run.mkdir(parents=True, exist_ok=True)
    (run / "source.json").write_text(json.dumps(source, indent=1) + "\n", encoding="utf-8")
    sys.stdout.write(block(source) + ("\n" + files if files else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
