"""Verify the publication boundary offline. The shell can only see a simulated GitHub CLI."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from companion.play.bot_runtime import BOT_ZIP_NAME
from companion.version import REPOSITORY, ZIP_NAME
from tools.notices import ROOT

WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
WINDOWS = (WORKFLOWS / "windows.yml").read_text(encoding="utf-8")
COMMIT = "e8" * 20


def test_windows_plans_prs_and_pins_full_nightly_and_main_runs():
    assert "  push:\n    branches: [main]" in WINDOWS
    assert "  pull_request:\n    branches: [develop]" in WINDOWS
    assert "pull_request_target:" not in WINDOWS
    assert "group: windows-${{ github.event.pull_request.number || github.run_id }}" in WINDOWS
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in WINDOWS
    assert "cron: '17 2 * * *'" in WINDOWS
    plan, jobs = WINDOWS.split("\n  tests:\n")
    tests, jobs = jobs.split("\n  package:\n")
    package, gate = jobs.split("\n  verify:\n")
    assert "github.event_name == 'schedule' && 'develop' || github.sha" in plan
    assert "sha: ${{ steps.source.outputs.commit }}" in plan
    assert "format('verify develop {0}', needs.plan.outputs.sha)" in gate
    assert "needs.plan.outputs.unchanged != 'true'" in tests
    assert "needs.plan.outputs.unchanged != 'true'" in package
    assert "github.event.pull_request.base.sha" in plan
    assert "args=(--full)" in plan and '== pull_request && -n "$BASE"' in plan
    for command in (
        "ruff check",
        "ruff format --check",
        "codebase_index.py check",
        "tools.test_impact",
    ):
        assert command in plan
    for job in (tests, package):
        assert "needs: plan" in job and "ref: ${{ needs.plan.outputs.sha" in job
        assert "uv sync --locked --python 3.12" in job
    assert ".mode != 'docs'" in tests and "pytest -q --cov=companion" in tests
    assert "pytest -q -- @targets" in tests
    assert ".smoke" in package and "tools.check_map_depot" in package
    assert "needs: [plan, tests, package]" in gate and "if: always()" in gate
    assert "github.event_name == 'workflow_dispatch' ||" in package
    steps = package.split("\n      - ")[1:]
    for action in ("Validate release request", "Pass verified files to the release job"):
        step = next(s for s in steps if s.startswith(f"name: {action}"))
        assert "if: github.event_name == 'workflow_dispatch'" in step
    pkg_step = next(s for s in steps if "./package.ps1" in s and "tools.bot_worker" in s)
    assert "\n        if:" not in pkg_step
    assert "pull-requests:" not in WINDOWS + RELEASE


@pytest.mark.parametrize(
    "previous,verified,skip",
    [
        ("123", COMMIT, True),
        ("123", "ab" * 20, False),
        ("", COMMIT, False),
        ("error", COMMIT, False),
        ("123", "error", False),
    ],
)
def test_nightly_requires_matching_successful_develop_commit(tmp_path, previous, verified, skip):
    bash = shutil.which("bash")
    if os.name == "nt":
        git = shutil.which("git")
        bash = shutil.which("bash.exe", path=str(Path(git).parents[1] / "bin")) if git else None
    if not bash:
        pytest.skip("Bash unavailable")
    script = dedent(WINDOWS.split("shell: bash\n        run: |\n")[1].split("\n      - uses:")[0])
    stub = r"""
    gh() {
      case "$2" in
        */windows.yml/runs?event=schedule\&status=success\&per_page=1)
          [[ "$PREVIOUS" != error ]] || return 1
          echo "$PREVIOUS" ;;
        */runs/123/jobs)
          [[ "$VERIFIED" != error ]] || return 1
          echo "verify develop $VERIFIED" ;;
        *) return 1 ;;
      esac
    }
    """
    env = os.environ.copy()
    env.update(
        PREVIOUS=previous,
        VERIFIED=verified,
        DEVELOP_SHA=COMMIT,
        GITHUB_OUTPUT="out",
        GITHUB_REPOSITORY=REPOSITORY,
    )
    subprocess.run(
        [bash, "-eo", "pipefail", "-c", stub + script], cwd=tmp_path, env=env, check=True
    )
    out = tmp_path / "out"
    assert (out.exists() and out.read_text().strip() == "unchanged=true") == skip


@pytest.mark.parametrize(
    "event,mode,smoke,plan,tests,package,ok",
    [
        ("pull_request", "docs", False, "success", "skipped", "skipped", True),
        ("pull_request", "selected", False, "success", "success", "skipped", True),
        ("pull_request", "selected", True, "success", "success", "skipped", False),
        ("pull_request", "selected", True, "success", "failure", "success", False),
        ("pull_request", "full", True, "failure", "skipped", "skipped", False),
        ("schedule", "docs", False, "success", "skipped", "skipped", False),
        ("schedule", "full", True, "success", "success", "success", True),
        ("schedule", "unchanged", False, "success", "skipped", "skipped", True),
        ("schedule", "unchanged", False, "failure", "skipped", "skipped", False),
        ("push", "unchanged", False, "success", "skipped", "skipped", False),
        ("push", "full", True, "success", "success", "cancelled", False),
        ("workflow_dispatch", "", False, "skipped", "skipped", "success", True),
        ("workflow_dispatch", "", False, "skipped", "skipped", "failure", False),
    ],
)
def test_required_gate(event, mode, smoke, plan, tests, package, ok):
    script = dedent(WINDOWS.split("shell: python\n        run: |\n")[1])
    env = os.environ.copy()
    env.update(
        GITHUB_EVENT_NAME=event,
        PLAN=plan,
        UNCHANGED="true" if mode == "unchanged" else "",
        TESTS=tests,
        PACKAGE=package,
        SELECTION=json.dumps({"mode": mode, "smoke": smoke}),
    )
    result = subprocess.run([sys.executable, "-c", script], env=env, check=False)
    assert (result.returncode == 0) == ok


def test_only_successful_manual_main_builds_can_publish():
    before, publish = RELEASE.split("\n  publish:\n")
    assert "workflow_dispatch:" in before
    assert "uses: ./.github/workflows/windows.yml" in before
    assert "contents: write" not in before + WINDOWS
    assert "contents: write" in publish
    assert "needs: verify" in publish and "needs.verify.result == 'success'" in publish
    assert "inputs.reviewed_changes && inputs.reviewed_files &&" in publish
    for key in ("reviewed_changes", "reviewed_files"):
        assert f"{key}: ${{{{ inputs.{key} }}}}" in before
        assert f"{key.upper()}: ${{{{ inputs.{key} }}}}" in WINDOWS
        declaration = before.split(f"      {key}:\n", 1)[1].splitlines()[:3]
        assert [line.strip() for line in declaration[1:]] == ["type: boolean", "default: false"]
    assert f"github.repository == '{REPOSITORY}'" in publish
    assert "github.ref == 'refs/heads/main'" in publish
    assert "continue-on-error" not in RELEASE + WINDOWS
    assert (
        WINDOWS.index("pytest -q")
        < WINDOWS.index("./package.ps1")
        < WINDOWS.index("upload-artifact")
    )
    assert "actions/checkout" not in publish


@pytest.mark.parametrize(
    ("changes", "files", "conclusion"),
    [
        ("", "", "success"),
        ("true", "false", "success"),
        ("false", "true", "success"),
        ("invalid", "true", "success"),
        ("true", "true", ""),
        ("true", "true", "failure"),
        ("true", "true", "success"),
    ],
)
def test_release_requires_both_reviews_and_a_passing_main_push(
    tmp_path, changes, files, conclusion
):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    validation = WINDOWS.split("id: version", 1)[1].split("        run: |\n", 1)[1]
    validation = validation.split("\n      - uses:", 1)[0]
    script = """
    $ErrorActionPreference = 'Stop'
    $env:PATH = ''
    function git { $global:LASTEXITCODE = 0 }
    function gh {
        $global:LASTEXITCODE = 0
        if ($args[1] -like '*/windows.yml/runs*') {
            if ($args[1] -notlike "*branch=main&event=push&head_sha=$env:GITHUB_SHA&*") {
                throw 'Expected a main push for the exact release commit.'
            }
            return $env:CONCLUSION
        }
        'v1.9.9'
    }
    """ + dedent(validation)
    output = tmp_path / "workflow-output"
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "WINDIR")}
    env.update(
        GITHUB_REPOSITORY=REPOSITORY,
        GITHUB_REF="refs/heads/main",
        GITHUB_SHA=COMMIT,
        EXPECTED_SHA=COMMIT,
        RELEASE_VERSION="1.10.0",
        GITHUB_OUTPUT=str(output),
        REVIEWED_CHANGES=changes,
        REVIEWED_FILES=files,
        CONCLUSION=conclusion,
    )
    run = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=15,
        check=False,
    )
    ready = changes == files == "true" and conclusion == "success"
    assert (run.returncode == 0) == ready, run.stderr
    assert output.exists() == ready
    assert (b"::warning::Review" in run.stdout) == (changes != "true")
    assert (b"::warning::Check" in run.stdout) == (files != "true")


FAKE_GITHUB = r"""
$ErrorActionPreference = 'Stop'
$env:PATH = ''
function gh {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'api' -and $args[1] -eq '--paginate') {
        if ($env:REMOTE_TAGS) { $env:REMOTE_TAGS -split "\n" }
    } elseif ($args[1] -like '*/git/matching-refs/tags/v*') {
        return
    } elseif ($args[1] -eq '--method') {
        if (!(Test-Path request.txt)) { throw 'Premature branch write' }
        ($args -join ' ') | Add-Content branches.txt -Encoding utf8
    } elseif ($args[1] -like '*/git/matching-refs/heads/release') {
        if ($env:PREVIOUS) { 'refs/heads/release' }
        if ($env:REMOTE_HEAD -eq 'collision') { "refs/heads/release-v$env:VERSION" }
    } elseif ($args[1] -like '*/commits/refs/tags/v*') {
        if ($env:REMOTE_HEAD -eq 'mismatch') { 'wrong' } else { $env:REMOTE_HEAD }
    } elseif ($args[1] -like '*/git/ref/heads/main') {
        if ($env:REMOTE_HEAD -in 'collision','mismatch') { return 'abc' }
        $env:REMOTE_HEAD
    } elseif ($args[0] -eq 'release' -and $args[1] -eq 'create') {
        $args | Set-Content -LiteralPath 'request.txt' -Encoding utf8
    } else {
        throw 'Unexpected call'
    }
}
"""


@pytest.mark.parametrize(
    ("previous", "version", "head", "tags", "corrupt", "ok"),
    [
        ("", "0.1.0", "abc", "", "", True),
        ("v1.10.0", "1.11.0", "abc", "v1.10.0\nv2.0.0-rc\nv1.9.9", "", True),
        ("", "1.0.0", "other", "", "", False),
        ("", "1.0.0", "collision", "", "", False),
        ("", "1.0.0", "mismatch", "", "", False),
        ("v1.9.0", "1.10.0", "abc", "v1.9.0\nv1.10.0", "", False),
        ("", "1.0.0", "abc", "", "app", False),
        ("", "1.0.0", "abc", "", "bot", False),
        ("", "1.0.0", "abc", "", "missing-bot", False),
        ("", "1.0.0;echo", "abc", "", "", False),
    ],
)
def test_publish_step(tmp_path, previous, version, head, tags, corrupt, ok):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    script = dedent(RELEASE.split("        run: |\n")[-1])
    assert script.startswith("$ErrorActionPreference")
    data = b"sample release"
    for name, tag in ((ZIP_NAME, "app"), (BOT_ZIP_NAME, "bot")):
        if corrupt == "missing-bot" and tag == "bot":
            continue
        (tmp_path / name).write_bytes(data + (b"tamper" if corrupt == tag else b""))
        (tmp_path / f"{name}.sha256").write_text(
            f"{hashlib.sha256(data).hexdigest()}  {name}\n", encoding="ascii", newline="\n"
        )
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "WINDIR")}
    env.update(
        GITHUB_REPOSITORY=REPOSITORY,
        GITHUB_SHA="abc",
        REMOTE_HEAD=head,
        REMOTE_TAGS=tags,
        PREVIOUS=previous,
        VERSION=version,
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", FAKE_GITHUB + script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    request = tmp_path / "request.txt"
    assert request.exists() == (ok or head == "mismatch")
    branches = tmp_path / "branches.txt"
    assert branches.exists() == ok
    if ok:
        refs = f"repos/{REPOSITORY}/git/refs"
        create = f"api --method POST {refs} -f ref=refs/heads/release"
        assert branches.read_text(encoding="utf-8-sig").splitlines() == [
            f"{create}-v{version} -f sha=abc --silent",
            f"api --method PATCH {refs}/heads/release -f sha=abc -F force=false --silent"
            if previous
            else f"{create} -f sha=abc --silent",
        ]
        args = request.read_text(encoding="utf-8-sig").splitlines()
        assert args[:7] == [
            "release",
            "create",
            "v" + version,
            ZIP_NAME,
            ZIP_NAME + ".sha256",
            BOT_ZIP_NAME,
            BOT_ZIP_NAME + ".sha256",
        ]
        assert "--generate-notes" in args and "--latest" in args
        assert args[args.index("--target") + 1] == "abc"
        assert ("--notes-start-tag" in args) == bool(previous)
        if previous:
            assert args[args.index("--notes-start-tag") + 1] == previous


FAKE_CHECKOUT = r"""
$ErrorActionPreference = 'Stop'
$env:PATH = ''
function Get-Command { if ($args[0] -eq 'gh') { 'simulated' } }
function git {
    $global:LASTEXITCODE = 0
    switch ($args[0]) {
        'tag' { if ($env:CASE -ne 'preview') { throw 'Real dispatch used stale local tags.' } }
        'branch' { 'main' }
        'status' { if ($env:CASE -eq 'dirty') { ' M README.md' } }
        'ls-files' {
            if ($env:CASE -eq 'tracked-private') { 'private/settings.ini' }
            if ($env:CASE -eq 'scan-error') { $global:LASTEXITCODE = 1 }
        }
        'rev-parse' { $env:COMMIT }
        'config' { 'https://github.com/joseppi/starcraft2-companion.git' }
        default { throw 'Unexpected Git operation.' }
    }
}
function gh {
    $global:LASTEXITCODE = 0
    if ($env:CASE -in 'preview','dirty','neither','changes-only','files-only','changed','tracked-private','scan-error') {
        throw 'Unexpected network request.'
    }
    if ($args[0] -eq 'api' -and $args[1] -eq '--method') {
        $args | Set-Content -LiteralPath $env:REQUEST -Encoding utf8
        '5872'
    } elseif ($args[0] -eq 'api' -and $args[1] -eq '--paginate') {
        if ($args[2] -notlike '*/releases?per_page=100' -or
            $args[4] -ne '.[] | select(.draft == false and .prerelease == false) | .tag_name') {
            throw 'Invalid official release query'
        }
        if ($env:CASE -eq 'empty') { return }
        'v1.0.0'
        if ($env:CASE -eq 'duplicate') { 'v1.1.0' }
    } elseif ($args[0] -eq 'api') {
        if ($env:CASE -eq 'stale') { 'newer-commit' } else { $env:COMMIT }
    } else {
        throw 'Unexpected GitHub operation.'
    }
}
switch ($env:CASE) {
    'inspect' { & ./release.ps1 -Inspect }
    'empty' { & ./release.ps1 -Inspect }
    'preview' { & ./release.ps1 -Version $env:VERSION -DryRun }
    'bump' { & ./release.ps1 -Bump minor -ReviewedChanges -ReviewedFiles }
    'neither' { & ./release.ps1 -Bump minor }
    'changes-only' { & ./release.ps1 -Version $env:VERSION -ReviewedChanges }
    'files-only' { & ./release.ps1 -Version $env:VERSION -ReviewedFiles }
    'changed' { & ./release.ps1 -Version $env:VERSION -ExpectedSha 'different-sha' -ReviewedChanges -ReviewedFiles }
    default { & ./release.ps1 -ReviewedChanges -ReviewedFiles -Version $env:VERSION -ExpectedSha $env:COMMIT }
}
"""


@pytest.mark.parametrize(
    "case",
    [
        "preview",
        "inspect",
        "empty",
        "dispatch",
        "bump",
        "dirty",
        "tracked-private",
        "scan-error",
        "stale",
        "changed",
        "duplicate",
        "neither",
        "changes-only",
        "files-only",
    ],
)
def test_release_command_uses_remote_history_without_fetching_or_pushing(tmp_path, case):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    request = tmp_path / "request.txt"
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "WINDIR")}
    env.update(
        CASE=case,
        REQUEST=str(request),
        COMMIT=COMMIT,
        VERSION="0.1.0" if case == "preview" else "1.1.0",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", FAKE_CHECKOUT],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=15,
        check=False,
    )
    sent = case in {"dispatch", "bump"}
    assert (result.returncode == 0) == (sent or case in {"preview", "inspect", "empty"}), (
        result.stderr
    )
    assert request.exists() == sent
    if case in {"tracked-private", "scan-error"}:
        assert b".gitignore" in result.stdout
        assert b"private/settings.ini" not in result.stdout + result.stderr
    if case in {"neither", "files-only", "changes-only"}:
        assert b"Release checklist incomplete" in result.stderr
        assert (b"-ReviewedChanges" in result.stdout) == (case != "changes-only")
        assert (b"-ReviewedFiles" in result.stdout) == (case != "files-only")
    if case == "empty":
        proposal = json.loads(result.stdout)
        assert proposal["officialReleaseCount"] == 0
        assert proposal["options"] == {"First release": "0.1.0"}
    if case == "inspect":
        proposal = json.loads(result.stdout)
        assert proposal["officialReleaseCount"] == 1
        assert proposal["head"] == COMMIT and not proposal["problems"]
        assert proposal["checks"] == dict.fromkeys(("main", "clean", "origin", "cli", "sync"), "")
        assert proposal["source"] == "GitHub" and proposal["previous"] == "1.0.0"
        assert proposal["options"] == {"Patch": "1.0.1", "Minor": "1.1.0", "Major": "2.0.0"}
    if sent:
        assert b"/actions/runs/5872" in result.stdout
        assert request.read_text(encoding="utf-8-sig").splitlines() == [
            "api",
            "--method",
            "POST",
            "-H",
            "X-GitHub-Api-Version: 2026-03-10",
            f"repos/{REPOSITORY}/actions/workflows/release.yml/dispatches",
            "-f",
            "ref=main",
            "-f",
            "inputs[version]=1.1.0",
            "-f",
            f"inputs[expected_sha]={COMMIT}",
            "-F",
            "inputs[reviewed_changes]=true",
            "-F",
            "inputs[reviewed_files]=true",
            "--jq",
            ".workflow_run_id",
        ]
