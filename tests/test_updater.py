import io
import json
import zipfile

import pytest

from options_analyst import updater

SHA1 = "a" * 40
SHA2 = "b" * 40


def make_zip(files: dict[str, str], top: str = "options-analyst-main") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{top}/", "")
        for name, body in files.items():
            zf.writestr(f"{top}/{name}", body)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("TORC_NO_UPDATE", raising=False)


def run(root, sha, files):
    return updater.update(root, fetch_sha=lambda: sha, fetch_zip=lambda s: make_zip(files))


def test_update_keeps_keys_and_data(tmp_path):
    (tmp_path / ".env").write_text("TRADIER_SANDBOX_TOKEN=secret")
    (tmp_path / "var" / "journal").mkdir(parents=True)
    (tmp_path / "var" / "journal" / "Master.xlsx").write_text("my trades")
    (tmp_path / "var" / "options_analyst.db").write_text("db")
    (tmp_path / "my-notes.txt").write_text("mine")
    (tmp_path / "app.py").write_text("old")

    files = {"app.py": "new", ".env": "EVIL=1", "var/options_analyst.db": "wiped",
             ".env.example": "TRADIER_SANDBOX_TOKEN=", ".venv/x": "x", ".env.local": "x"}
    assert run(tmp_path, SHA1, files) == "updated"

    assert (tmp_path / "app.py").read_text() == "new"
    assert (tmp_path / ".env.example").read_text() == "TRADIER_SANDBOX_TOKEN="
    assert (tmp_path / ".env").read_text() == "TRADIER_SANDBOX_TOKEN=secret"
    assert (tmp_path / "var" / "journal" / "Master.xlsx").read_text() == "my trades"
    assert (tmp_path / "var" / "options_analyst.db").read_text() == "db"
    assert (tmp_path / "my-notes.txt").read_text() == "mine"
    assert not (tmp_path / ".venv").exists()
    assert not (tmp_path / ".env.local").exists()
    state = json.loads((tmp_path / "var" / "update-state.json").read_text())
    assert state["sha"] == SHA1 and "app.py" in state["files"]


def test_same_version_downloads_nothing(tmp_path):
    run(tmp_path, SHA1, {"app.py": "v1"})

    def boom(sha):
        raise AssertionError("should not download")

    assert updater.update(tmp_path, fetch_sha=lambda: SHA1, fetch_zip=boom) == "current"


def test_files_dropped_upstream_are_removed_but_user_files_stay(tmp_path):
    run(tmp_path, SHA1, {"app.py": "v1", "old/gone.py": "x"})
    (tmp_path / "old" / "mine.txt").write_text("mine")
    (tmp_path / "extra.txt").write_text("mine")
    assert run(tmp_path, SHA2, {"app.py": "v2"}) == "updated"
    assert not (tmp_path / "old" / "gone.py").exists()
    assert (tmp_path / "old" / "mine.txt").exists()
    assert (tmp_path / "extra.txt").exists()
    assert (tmp_path / "app.py").read_text() == "v2"


def test_empty_folders_left_by_removed_files_are_cleaned(tmp_path):
    run(tmp_path, SHA1, {"app.py": "v1", "old/sub/gone.py": "x"})
    run(tmp_path, SHA2, {"app.py": "v2"})
    assert not (tmp_path / "old").exists()


def test_unsafe_paths_in_zip_are_ignored(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("top/../../escape.txt", "bad")
        zf.writestr("top/ok.txt", "ok")
    files, changed, removed = updater.apply_zip(root, buf.getvalue(), ["../outside.txt"])
    assert files == ["ok.txt"]
    assert not (tmp_path / "escape.txt").exists()


def test_offline_still_starts(tmp_path):
    def offline():
        raise OSError("no internet")

    (tmp_path / "app.py").write_text("old")
    assert updater.update(tmp_path, fetch_sha=offline) == "failed"
    assert (tmp_path / "app.py").read_text() == "old"


def test_failed_write_is_retried_next_start(tmp_path, monkeypatch):
    real_replace = updater.os.replace

    def flaky(src, dst):
        if str(dst).endswith("app.py"):
            raise PermissionError("file in use")
        return real_replace(src, dst)

    monkeypatch.setattr(updater.os, "replace", flaky)
    assert run(tmp_path, SHA1, {"app.py": "v1"}) == "failed"
    assert not (tmp_path / "var" / "update-state.json").exists()
    monkeypatch.setattr(updater.os, "replace", real_replace)
    assert run(tmp_path, SHA1, {"app.py": "v1"}) == "updated"


def test_switched_off_and_git_copies_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("TORC_NO_UPDATE", "1")
    assert updater.update(tmp_path, fetch_sha=lambda: SHA1) == "disabled"
    monkeypatch.delenv("TORC_NO_UPDATE")
    (tmp_path / ".git").mkdir()
    assert updater.update(tmp_path, fetch_sha=lambda: SHA1) == "git"


def test_updates_from_main_of_this_repo():
    assert updater.BRANCH == "main"
    assert updater.REPO == "tommybellcamp3003/options-analyst"


def test_temp_files_are_unique_per_process(tmp_path, monkeypatch):
    seen = []
    real_replace = updater.os.replace

    def spy(src, dst):
        seen.append(str(src))
        return real_replace(src, dst)

    monkeypatch.setattr(updater.os, "replace", spy)
    run(tmp_path, SHA1, {"app.py": "v1"})
    assert any(f".{updater.os.getpid()}.torc-new" in s for s in seen)


def test_failed_swap_puts_every_file_back(tmp_path, monkeypatch):
    run(tmp_path, SHA1, {"a.py": "a1", "b.py": "b1"})
    real_replace = updater.os.replace

    def flaky(src, dst):
        if str(src).endswith("b.py.%d.torc-new" % updater.os.getpid()):
            raise PermissionError("file in use")
        return real_replace(src, dst)

    monkeypatch.setattr(updater.os, "replace", flaky)
    assert run(tmp_path, SHA2, {"a.py": "a2", "b.py": "b2", "c.py": "c2"}) == "failed"
    assert (tmp_path / "a.py").read_text() == "a1"
    assert (tmp_path / "b.py").read_text() == "b1"
    assert not (tmp_path / "c.py").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.py", "b.py", "var"]
