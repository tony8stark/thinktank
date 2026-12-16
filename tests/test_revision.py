import json, os, pathlib, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = HERE / "scripts/revision.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo(tmp_path):
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "src/a.py").write_text("one\ntwo\nthree\n")
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first")
    return repo, git(repo, "rev-parse", "HEAD")


def revision(*args):
    return subprocess.run([sys.executable, SCRIPT, *map(str, args)], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True)


def test_clean_repo_writes_source_and_prints_block(tmp_path):
    repo, sha = make_repo(tmp_path)
    run = tmp_path / "run"
    r = revision(run, repo)
    assert r.returncode == 0, r.stderr
    assert json.loads((run / "source.json").read_text()) == {
        "repo": "proj", "commit": sha, "branch": "main", "dirty": False, "dirty_files": 0}
    assert r.stdout.splitlines()[0] == f"Revision: {sha} (repository proj, branch main, clean)"
    assert "path:line" in r.stdout
    assert str(tmp_path) not in r.stdout + (run / "source.json").read_text()


def test_dirty_repo_is_flagged(tmp_path):
    repo, sha = make_repo(tmp_path)
    (repo / "b.txt").write_text("changed\n")
    (repo / "new.txt").write_text("n\n")
    run = tmp_path / "run"
    r = revision(run, repo)
    assert r.returncode == 0, r.stderr
    source = json.loads((run / "source.json").read_text())
    assert source["dirty"] is True and source["dirty_files"] == 2 and source["commit"] == sha
    assert "2 uncommitted files" in r.stdout.splitlines()[0]


def test_subdirectory_resolves_to_the_repository(tmp_path):
    repo, sha = make_repo(tmp_path)
    r = revision(tmp_path / "run", repo / "src")
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "run/source.json").read_text())["repo"] == "proj"


def test_cat_prints_committed_files_with_line_numbers(tmp_path):
    repo, sha = make_repo(tmp_path)
    (repo / "src/a.py").write_text("edited\n")   # the working tree differs: the commit is what is printed
    r = revision(tmp_path / "run", repo, "--cat", "src/a.py", "b.txt")
    assert r.returncode == 0, r.stderr
    body = r.stdout
    assert f"## src/a.py @ {sha[:12]}" in body and "## b.txt @" in body
    assert "     1\tone\n     2\ttwo\n     3\tthree\n" in body and "edited" not in body
    assert "src/a.py" in r.stderr and "uncommitted" in r.stderr


def test_cat_unknown_path_fails_and_writes_nothing(tmp_path):
    repo, _ = make_repo(tmp_path)
    r = revision(tmp_path / "run", repo, "--cat", "missing.py")
    assert r.returncode == 1
    assert "missing.py" in r.stderr and not (tmp_path / "run/source.json").exists()


def test_not_a_repository_fails(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = revision(tmp_path / "run", plain)
    assert r.returncode == 1 and "not a git repository" in r.stderr
    assert not (tmp_path / "run").exists()
