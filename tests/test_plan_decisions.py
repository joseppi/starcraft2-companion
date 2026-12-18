"""Use synthetic IDs and an isolated decision store, never actual Codex conversations."""

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from tools import plan_decisions as plans

SOURCE = ("source-conversation", "original-proposal", "last-material-change")


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    path = tmp_path / "test folder" / "decisions.sqlite"
    monkeypatch.setattr(plans, "DATABASE", path)
    return path


def test_scan_and_deferral_do_not_create_state(database):
    assert plans.decide("status", *SOURCE) == "pending"
    assert not database.parent.exists()


@pytest.mark.parametrize("action", ["complete", "release", "restore"])
def test_invalid_first_decision_leaves_status_readable(action):
    with pytest.raises(ValueError, match="pending"):
        plans.decide(action, *SOURCE)
    assert plans.decide("status", *SOURCE) == "pending"
    assert plans.decide("discard", *SOURCE) == "discarded"


def test_discard_is_private_scoped_and_reversible(database):
    assert plans.decide("discard", *SOURCE) == "discarded"
    assert plans.decide("status", *SOURCE) == "discarded"
    assert plans.decide("status", *SOURCE, part=2) == "pending"
    for index in range(3):
        changed = list(SOURCE)
        changed[index] = "another-item"
        assert plans.decide("status", *changed) == "pending"
    assert all(value.encode() not in database.read_bytes() for value in SOURCE)
    with pytest.raises(ValueError, match="discarded"):
        plans.decide("start", *SOURCE)
    assert plans.decide("restore", *SOURCE) == "pending"
    assert plans.decide("status", *SOURCE) == "pending"


def test_revised_scope_during_implementation_and_retry():
    new = (*SOURCE[:2], "revised")
    original = plans.decide("start", *SOURCE)
    assert plans.decide("status", *SOURCE) == "in_progress"
    assert plans.decide("status", *new) == "other_revision_in_progress"
    for action in ("complete", "release", "start", "discard"):
        with pytest.raises(ValueError, match="other_revision_in_progress"):
            plans.decide(action, *new)
    assert plans.decide("release", *SOURCE, claim=original) == "pending"
    updated = plans.decide("start", *new)
    assert plans.decide("complete", *new, claim=updated) == "completed"
    assert plans.decide("status", *new) == "completed"
    assert plans.decide("status", *SOURCE) == "pending"
    assert plans.decide("restore", *new) == "pending"


def test_stale_coordinator_cannot_end_a_restarted_run(database):
    old = plans.decide("start", *SOURCE)
    assert plans.decide("release", *SOURCE, claim=old) == "pending"
    active = plans.decide("start", *SOURCE)
    assert old != active
    assert active.encode() not in database.read_bytes()
    for action in ("complete", "release"):
        for token in (None, old):
            with pytest.raises(ValueError, match="--claim"):
                plans.decide(action, *SOURCE, claim=token)
    assert plans.decide("status", *SOURCE) == "in_progress"
    assert plans.decide("complete", *SOURCE, claim=active) == "completed"


@pytest.mark.parametrize("revisions", [("v1", "v2"), ("v1", "v1")])
def test_parallel_coordinators_cannot_claim_the_same_plan_twice(revisions):
    start = Barrier(2)

    def claim(revision):
        start.wait(timeout=5)
        try:
            plans.decide("start", *SOURCE[:2], revision)
            return "started"
        except ValueError as exc:
            assert "in_progress" in str(exc)
            return "busy"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, revisions)) == ["busy", "started"]


def test_cli_persists_across_sessions_and_fails_closed(tmp_path):
    tools = tmp_path / "project" / "tools"
    tools.mkdir(parents=True)
    helper = shutil.copyfile(plans.__file__, tools / "plan_decisions.py")

    def run(action, *args):
        return subprocess.run(
            [sys.executable, "-B", str(helper), action, *SOURCE, *args],
            cwd=tmp_path,
            check=False,
            capture_output=True,
            text=True,
        )

    assert run("discard", "--part", "0").returncode
    assert run("status").stdout.strip() == "pending"
    assert run("discard").stdout.strip() == "discarded"
    assert run("status").stdout.strip() == "discarded"
    assert run("start").returncode
    assert run("restore").stdout.strip() == "pending"
    started = run("start")
    assert started.stdout.startswith("in_progress")
    claim = started.stdout.split("--claim ")[1].strip()
    assert run("complete").returncode
    assert run("release", "--claim", "wrong").returncode
    assert run("complete", "--claim", claim).stdout.strip() == "completed"
    data = tools.parent / "local" / "sc2-coordinator" / "decisions.sqlite"
    data.write_bytes(b"bad database")
    assert run("status").returncode
    assert data.read_bytes() == b"bad database"
