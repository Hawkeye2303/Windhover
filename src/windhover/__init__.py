"""Windhover: a local-first Path of Exile 2 overlay (see CLAUDE.md)."""

APP_NAME = "Windhover"
"""The name the user sees: window titles, tray, About, reads page, Task Manager's Startup tab,
the User-Agent's product token and the taskbar's AppUserModelID. Rename the app here only.
Internal identifiers (package, pipe and lock names, userdata paths, settings keys)
deliberately don't follow it."""

REPOSITORY_URL = "https://github.com/Hawkeye2303/Windhover"
"""Where the project lives (one place: if the repository moves, change it here)."""
PROFILE_CONTACT = REPOSITORY_URL.removeprefix("https://").rsplit("/", 1)[0]
"""The default contact in the User-Agent (Settings → League and price checks: Contact): the
repository owner's GitHub profile, "github.com/<owner>" (v0.71.2, the maintainer's prompt of
2026-12-10: the repository was private then, so its issues page opened for no one else)."""
UPDATE_REPOSITORY = REPOSITORY_URL
"""Where the app looks for updates (its GitHub releases, v0.75.0): since 1.0.2 the public
source repository's own releases (the maintainer's decision of 2026-12-16; docs/installer.md
"Releasing"); About can override it (`update_repository`)."""
OLD_UPDATE_REPOSITORY = REPOSITORY_URL + "-releases"
"""Where 1.0.0 to 1.0.1 look for updates: the releases repository, which holds no code. 1.0.2
is published there too, so those installs find it and move to UPDATE_REPOSITORY; later
releases go to UPDATE_REPOSITORY only. A saved `update_repository` naming it is read as the
built-in one (ui/app.py `update_repository`)."""
ISSUES_URL = REPOSITORY_URL + "/issues"
"""The default contact from v0.61.1 to v0.71.1; a saved one follows PROFILE_CONTACT
(migration.update_settings)."""

APP_VERSION = "1.0.18.24"
"""The one place for the version (pyproject.toml reads it). Bump it with each change: patch
for fixes and small changes (0.7.1), minor for new features (0.8.0); never a new major
(1.0.0) unless the user says so (CLAUDE.md section 6)."""

_commit: str | None = None


def git_commit(root=None) -> str:
    """The short hash of the checked-out commit, read from .git's files (no git process, so
    no console window flashes); "" when it can't be determined. Read once, then cached."""
    global _commit
    if _commit is not None and root is None:
        return _commit
    import sys
    from pathlib import Path
    if root is None and getattr(sys, "frozen", False):
        # the installed exe (v0.73.0): the build wrote the hash beside the bundled data
        try:
            text = (Path(getattr(sys, "_MEIPASS", ".")) / "build_commit.txt").read_text(
                encoding="utf-8").strip()
        except OSError:
            text = ""
        _commit = text if len(text) == 7 and all(c in "0123456789abcdef" for c in text) else ""
        return _commit
    git = Path(root or Path(__file__).resolve().parents[2]) / ".git"
    found = ""
    try:
        common = git
        if git.is_file():   # a worktree (v0.75.1): "gitdir: <its folder>", refs in the main one
            git = Path(git.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip())
            common = git
            if (git / "commondir").is_file():
                common = git / (git / "commondir").read_text(encoding="utf-8").strip()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:].strip()
            ref_file = common / ref
            if ref_file.is_file():
                head = ref_file.read_text(encoding="utf-8").strip()
            else:   # packed refs: "<hash> <ref>" lines
                head = next((line.split()[0] for line
                             in (common / "packed-refs").read_text(encoding="utf-8").splitlines()
                             if line.endswith(" " + ref)), "")
        if len(head) >= 7 and all(c in "0123456789abcdef" for c in head.lower()):
            found = head[:7].lower()
    except OSError:
        found = ""
    if root is None:
        _commit = found
    return found


def app_version() -> str:
    """"0.7.0 · 96dc3a5", or just the version when the commit can't be determined."""
    commit = git_commit()
    return f"{APP_VERSION} · {commit}" if commit else APP_VERSION
