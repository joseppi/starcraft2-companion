"""Local, revision-specific decisions for the SC2 Coordinator skill. No chat contents."""

import argparse
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

DATABASE = Path(__file__).resolve().parents[1] / "local" / "sc2-coordinator" / "decisions.sqlite"
TRANSITIONS = {
    "start": {"pending": "in_progress"},
    "complete": {"in_progress": "completed"},
    "release": {"in_progress": "pending"},
    "discard": {"pending": "discarded"},
    "restore": {"discarded": "pending", "completed": "pending"},
}


def digest(*values):
    return hashlib.sha256("\0".join(values).encode()).hexdigest()


def decide(action, thread, anchor, revision, part=1, claim=None):
    """Return a new claim ID on start, otherwise the revision's resulting status."""
    if part < 1 or not all(value.strip() for value in (thread, anchor, revision)):
        raise ValueError("Provide nonempty source IDs and a positive part number.")
    plan = digest(thread, anchor, str(part))
    version = digest(plan, revision)
    if action == "status":
        if not DATABASE.exists():
            return "pending"
        connection = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    else:
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(DATABASE)

    with closing(connection) as db, db:
        if action != "status":
            # Keep the schema even if the first requested transition is rejected.
            db.execute(
                "CREATE TABLE IF NOT EXISTS decisions (plan TEXT, version TEXT, state TEXT,"
                " claim TEXT, PRIMARY KEY(plan, version))"
            )
            # Serialize the check and claim across coordinator conversations.
            db.execute("BEGIN IMMEDIATE")
        states = dict(db.execute("SELECT version, state FROM decisions WHERE plan = ?", (plan,)))
        current = states.get(version, "pending")
        if current == "pending" and "in_progress" in states.values():
            current = "other_revision_in_progress"
        if action == "status":
            return current
        if current not in TRANSITIONS[action]:
            raise ValueError(f"Cannot {action} a plan with status {current}.")
        if current == "in_progress":
            (owner,) = db.execute(
                "SELECT claim FROM decisions WHERE plan = ? AND version = ?", (plan, version)
            ).fetchone()
            if not claim or digest(claim) != owner:
                raise ValueError("Use --claim with the ID printed by start for this exact run.")

        new = TRANSITIONS[action][current]
        run = uuid4().hex if action == "start" else None
        if new == "pending":
            db.execute("DELETE FROM decisions WHERE plan = ? AND version = ?", (plan, version))
        else:
            db.execute(
                "INSERT OR REPLACE INTO decisions VALUES (?, ?, ?, ?)",
                (plan, version, new, digest(run) if run else None),
            )
        return run or new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", *TRANSITIONS])
    parser.add_argument("thread", help="Source Codex thread ID")
    parser.add_argument("anchor", help="First item identifying this plan")
    parser.add_argument("revision", help="Latest item materially changing its scope")
    parser.add_argument("--part", type=int, default=1, help="Original one-based plan position")
    parser.add_argument("--claim", help="ID from start, required for complete or release")
    args = parser.parse_args()
    try:
        result = decide(**vars(args))
        if args.action == "start":
            print("in_progress")
            print(f"Keep this run ID. For complete or release, append --claim {result}")
        else:
            print(result)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Plan decisions: {error}\n")


if __name__ == "__main__":
    main()
