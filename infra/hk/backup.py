"""Back up live SQLite and check stable business identities after cutover."""
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

def read_only(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def attempt_directory(live, attempt):
    if not re.fullmatch(r"[0-9a-f]{40}-[0-9]+-[0-9]+", attempt):
        raise ValueError("Invalid backup attempt")
    return live.parent / (".before-release-" + attempt)


def backup_identity(saved):
    directory, file = saved.parent.stat(), saved.lstat()
    return f"{directory.st_dev}:{directory.st_ino}:{file.st_dev}:{file.st_ino}:{file.st_ctime_ns}"


def discard_backup(live, attempt, saved, identity):
    directory = attempt_directory(live, attempt)
    if (saved != directory / "before.sqlite3" or directory.resolve() != directory
            or saved.is_symlink() or not saved.is_file() or saved.stat().st_nlink != 1
            or list(directory.iterdir()) != [saved] or backup_identity(saved) != identity):
        raise ValueError("Cannot confirm attempt backup ownership; retained for inspection")
    saved.unlink()
    directory.rmdir()


def create_backup(live, attempt=None):
    if attempt is None:
        directory = Path(tempfile.mkdtemp(prefix=".before-release-", dir=live.parent))
    else:
        directory = attempt_directory(live, attempt)
        directory.mkdir(mode=0o700)  # Exclusive claim. Never reuse an existing backup.
    saved = directory / "before.sqlite3"
    try:
        with closing(read_only(live)) as src, closing(sqlite3.connect(saved)) as dst:
            src.backup(dst)
            if dst.execute("pragma integrity_check").fetchone() != ("ok",) or dst.execute("pragma foreign_key_check").fetchone():
                raise RuntimeError("Invalid backup")
    except BaseException:
        try:
            # The directory was created exclusively above. Leave unexpected files for inspection.
            if directory.resolve() != directory:
                raise ValueError("Backup directory changed")
            if saved.exists():
                if saved.is_symlink() or not saved.is_file() or saved.stat().st_nlink != 1 or list(directory.iterdir()) != [saved]:
                    raise ValueError("Unexpected partial backup contents")
                saved.unlink()
            directory.rmdir()
        except (OSError, ValueError) as error:
            print(f"Retained partial backup at {directory}: {error}", file=sys.stderr)
        raise
    return saved


def verify_history(live, saved):
    # Mutable fields such as nicknames, session status and pending report
    # content can legitimately change while the backup and deploy run.
    keys = {
        "accounts": "id, created_at",
        "child_profiles": "id, guardian_id, created_at",
        "reading_sessions": "id, profile_id, version_id, created_at",
        "interaction_events": ("id, session_id, version_id, page_no, event_type, created_at, "
                               "input_text, output_text, feedback, response_json"),
        "reading_reports": "session_id",
    }
    with closing(read_only(live)) as db:
        db.execute("attach database ? as prior", (saved.as_uri() + "?mode=ro",))
        db.execute("begin")
        for table, columns in keys.items():
            missing = db.execute(
                f"select {columns} from prior.{table} except select {columns} from main.{table} limit 1"
            ).fetchone()
            if missing is not None:
                raise RuntimeError(f"Pre-release record missing or reassigned in {table}")
        if db.execute("""
            SELECT id, status, current_page_no, json(visited_pages_json), revision, started_at, ended_at, end_reason
            FROM prior.reading_sessions WHERE status IN ('FINISHED', 'INTERRUPTED')
            EXCEPT
            SELECT id, status, current_page_no, json(visited_pages_json), revision, started_at, ended_at, end_reason
            FROM main.reading_sessions WHERE status IN ('FINISHED', 'INTERRUPTED')
            LIMIT 1
        """).fetchone() is not None:
            raise RuntimeError("Ended reading session changed after cutover")
        if db.execute("""
            SELECT session_id, summary, activities_json FROM prior.reading_reports WHERE status = 'READY'
            EXCEPT
            SELECT session_id, summary, activities_json FROM main.reading_reports WHERE status = 'READY'
            LIMIT 1
        """).fetchone() is not None:
            raise RuntimeError("Completed reading report changed after cutover")
        if db.execute("pragma main.foreign_key_check").fetchone():
            raise RuntimeError("Foreign key check failed after cutover")


if __name__ == "__main__":
    os.umask(0o077)
    live = Path(os.environ["ZHIYA_DB_PATH"]).resolve()
    if sys.argv[1:] == ["create"]:
        print(create_backup(live))
    elif len(sys.argv) == 3 and sys.argv[1] == "create":
        saved = create_backup(live, sys.argv[2])
        print(saved, backup_identity(saved), sep="\n")
    elif len(sys.argv) == 5 and sys.argv[1] == "discard":
        discard_backup(live, sys.argv[2], Path(sys.argv[3]), sys.argv[4])
    elif len(sys.argv) == 3 and sys.argv[1] == "verify":
        verify_history(live, Path(sys.argv[2]).resolve())
    else:
        sys.exit("expected create [attempt], discard <attempt> <backup> <identity>, or verify <backup>")
