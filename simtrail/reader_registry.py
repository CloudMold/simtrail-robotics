"""Record the selected trial protocol on the station before collecting evidence."""

import hashlib
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .intake import parse_input

APPLICATION_ID = int.from_bytes(b"STRB", "big")
VERSION = 1


@contextmanager
def _connection(path, write=False):
    p = Path(path).resolve()
    if write:
        p.parent.mkdir(parents=True, exist_ok=True)
    elif not p.is_file():
        raise ValueError("No local batch registration registry exists.")
    try:
        with closing(
            sqlite3.connect(
                p.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                uri=True,
                isolation_level=None,
                timeout=15,
            )
        ) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            app = db.execute("PRAGMA application_id").fetchone()[0]
            if (
                write
                and app == 0
                and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            ):
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={VERSION}")
                db.execute("""CREATE TABLE registrations (
                    source TEXT NOT NULL, unit_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    raw BLOB NOT NULL, sha256 TEXT NOT NULL, registered_at TEXT NOT NULL,
                    receipt_sha256 TEXT NOT NULL, PRIMARY KEY(source,unit_id,run_id))""")
            elif (
                app != APPLICATION_ID
                or db.execute("PRAGMA user_version").fetchone()[0] != VERSION
            ):
                raise ValueError("Unrecognized batch registration registry.")
            yield db
            db.commit()
    except sqlite3.Error as exc:
        raise ValueError(f"Cannot access local batch registry: {exc}") from exc


def _receipt_hash(digest, registered_at):
    return hashlib.sha256((digest + "\n" + registered_at).encode()).hexdigest()


def _get(db, key):
    from .reader_batch import validate_registration

    row = db.execute(
        """SELECT raw, sha256, registered_at, receipt_sha256 FROM registrations
                        WHERE source=? AND unit_id=? AND run_id=?""",
        key,
    ).fetchone()
    if row is None:
        return None
    raw, digest, registered_at, receipt = row
    if (
        not isinstance(raw, bytes)
        or not isinstance(registered_at, str)
        or hashlib.sha256(raw).hexdigest() != digest
        or _receipt_hash(digest, registered_at) != receipt
    ):
        raise ValueError("Stored batch registration failed its integrity check.")
    registration = parse_input(raw)
    validate_registration(registration)
    if tuple(registration[k] for k in ("source", "unit_id", "run_id")) != key:
        raise ValueError("Stored batch identity does not match its registry entry.")
    return {
        "schema": "simtrail.batch-registration-receipt/1",
        "registration_sha256": digest,
        "registered_at": registered_at,
        "receipt_sha256": receipt,
        "registration": registration,
    }


def register(db_path, raw):
    from .reader_batch import validate_registration

    registration = parse_input(raw)
    validate_registration(registration)
    key = tuple(registration[k] for k in ("source", "unit_id", "run_id"))
    digest = hashlib.sha256(raw).hexdigest()
    with _connection(db_path, True) as db:
        previous = _get(db, key)
        if previous:
            if previous["registration_sha256"] != digest:
                raise ValueError(
                    "This source, unit and run already have a different frozen registration."
                )
            return previous
        stamp = datetime.now(UTC).isoformat(timespec="microseconds")
        db.execute(
            "INSERT INTO registrations VALUES (?,?,?,?,?,?,?)",
            (*key, raw, digest, stamp, _receipt_hash(digest, stamp)),
        )
        return _get(db, key)


def validate_store(db_path):
    """Check that a workstation selected the intended SQLite schema before starting."""
    with _connection(db_path):
        pass


def lookup(db_path, source, unit_id, run_id):
    if db_path is None:
        raise ValueError(
            "Select the station's batch registry independently of the evidence files."
        )
    with _connection(db_path) as db:
        entry = _get(db, (source, unit_id, run_id))
        if entry is None:
            raise ValueError("No preregistration for this source, unit and run.")
        return entry
