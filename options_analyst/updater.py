"""Self-update: fetch the newest version of the app from GitHub at start-up.

Run by the double-click start files before the app starts
(``python -m options_analyst.updater``). Uses only the standard library, so it
works even when the app's own dependencies are missing or out of date.

How it works:

1. Ask GitHub which commit is the newest on ``main``.
2. If it is the one installed last time, do nothing.
3. Otherwise download that version as a ZIP and copy its files over the app
   folder. Files that were part of the app last time but are gone from the new
   version are removed.

Never touched: ``.env`` (your keys), ``var/`` (database, journal workbooks,
pods, briefings, paper trades), ``.venv/`` (installed packages) and ``.git/``.
Anything else you added to the folder yourself is left alone too; only files
that came from GitHub are ever replaced or removed.

If there is no internet, or anything goes wrong, it says so and the app starts
with the version already on disk. Set ``TORC_NO_UPDATE=1`` to switch it off.
A folder made with ``git clone`` is skipped: update it with ``git pull``.
"""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO = "tommybellcamp3003/options-analyst"
BRANCH = "main"
SHA_URL = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/{{sha}}"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = Path("var") / "update-state.json"
USER_AGENT = "torc-updater"

# Top-level names that hold the user's own data or installs: never written or deleted.
PROTECTED_DIRS = {"var", ".venv", ".git"}


def is_protected(rel: str) -> bool:
    top = PurePosixPath(rel).parts[0]
    return top in PROTECTED_DIRS or top == ".env" or (top.startswith(".env.") and top != ".env.example")


def safe_rel(name: str) -> str | None:
    """Path inside the ZIP minus its top folder, or None if empty or unsafe."""
    parts = PurePosixPath(name).parts[1:]
    if not parts or any(p in ("", ".", "..") for p in parts) or ":" in parts[0] or "\\" in name:
        return None
    return "/".join(parts)


def latest_sha(timeout: float = 10.0) -> str:
    req = urllib.request.Request(SHA_URL, headers={"Accept": "application/vnd.github.sha",
                                                   "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        sha = r.read().decode("ascii").strip()
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("unexpected answer from GitHub")
    return sha


def download_zip(sha: str, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(ZIP_URL.format(sha=sha), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_state(root: Path) -> dict:
    try:
        return json.loads((root / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(root: Path, state: dict) -> None:
    p = root / STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def apply_zip(root: Path, data: bytes, old_files: list[str]) -> tuple[list[str], int, int]:
    """Copy the ZIP's files over ``root``. Returns (files in new version, changed, removed).

    Either every changed file is replaced or none is: if any file cannot be
    written, the old files are put back and OSError is raised, so the caller
    does not record the update and tries again next start.
    """
    new_files: list[str] = []
    staged: list[tuple[Path, Path]] = []  # (temp file, destination)
    tag = f"{os.getpid()}.torc"

    def discard(paths) -> None:
        for p in paths:
            try:
                p.unlink()
            except OSError:
                pass

    # Step 1: write every changed file next to its destination. Nothing the app
    # uses is touched yet, so a failure here leaves the installed version intact.
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = safe_rel(info.filename)
                if rel is None or is_protected(rel):
                    continue
                new_files.append(rel)
                body = zf.read(info)
                dest = root / rel
                if dest.is_file() and dest.read_bytes() == body:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(f"{dest.name}.{tag}-new")
                tmp.write_bytes(body)
                staged.append((tmp, dest))
                if (info.external_attr >> 16) & stat.S_IXUSR and os.name != "nt":
                    tmp.chmod(0o755)
    except OSError as e:
        discard(t for t, _ in staged)
        raise OSError(f"could not update: {e}") from e

    # Step 2: swap the files in, keeping the old ones until all swaps worked,
    # so a file that cannot be replaced (for example, open in another program)
    # puts every earlier file back and the old version still runs as a whole.
    done: list[tuple[Path, Path | None]] = []  # (destination, backup or None if it was new)
    try:
        for tmp, dest in staged:
            backup = None
            if dest.exists():
                backup = dest.with_name(f"{dest.name}.{tag}-old")
                os.replace(dest, backup)
            done.append((dest, backup))
            os.replace(tmp, dest)
    except OSError as e:
        for dest, backup in reversed(done):
            try:
                if backup is not None:
                    os.replace(backup, dest)
                elif dest.exists():
                    dest.unlink()
            except OSError:
                pass
        discard(t for t, _ in staged)
        raise OSError(f"could not update: {e}") from e
    discard(b for _, b in done if b is not None)
    changed = len(staged)
    errors: list[str] = []

    removed = 0
    keep = set(new_files)
    for rel in old_files:
        rel_ok = safe_rel("x/" + rel)
        if rel_ok is None or rel_ok in keep or is_protected(rel_ok):
            continue
        p = root / rel_ok
        try:
            if p.is_file():
                p.unlink()
                removed += 1
                parent = p.parent
                while parent != root and not any(parent.iterdir()):
                    parent.rmdir()
                    parent = parent.parent
        except OSError as e:
            errors.append(f"{rel_ok}: {e}")

    if errors:
        raise OSError("could not update: " + "; ".join(errors[:5]))
    return sorted(new_files), changed, removed


def update(root: Path = PROJECT_ROOT, fetch_sha=latest_sha, fetch_zip=download_zip) -> str:
    """Bring ``root`` up to date. Returns a short status word for tests and logs."""
    if os.environ.get("TORC_NO_UPDATE", "").strip() not in ("", "0"):
        print("Automatic updates are switched off (TORC_NO_UPDATE).")
        return "disabled"
    if (root / ".git").exists():
        print("This folder is a git copy: update it with 'git pull'.")
        return "git"

    print("Checking for a newer version...")
    try:
        sha = fetch_sha()
        state = load_state(root)
        if state.get("sha") == sha:
            print("You have the latest version.")
            return "current"
        print("Downloading the newest version...")
        files, changed, removed = apply_zip(root, fetch_zip(sha), state.get("files", []))
        save_state(root, {"sha": sha, "files": files})
    except Exception as e:  # never stop the app from starting
        print(f"Could not update right now ({e}).")
        print("Starting the version already on this computer.")
        return "failed"
    print(f"Updated to the newest version ({changed} files changed, {removed} removed).")
    print("Your keys (.env) and your data (var folder) were not touched.")
    return "updated"


def main() -> int:
    update()
    return 0


if __name__ == "__main__":
    sys.exit(main())
