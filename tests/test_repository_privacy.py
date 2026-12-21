"""Exercise Git's own ignore rules using synthetic names and no credentials."""

import os
import shutil
import subprocess

import pytest

from tools.notices import ROOT

PRIVATE = {
    ".env",
    ".env.production.local",
    ".git-credentials",
    ".aws/credentials",
    ".ssh/id_ed25519",
    ".codex/settings.json",
    ".agents/notes.md",
    ".agents/skills/another-skill/SKILL.md",
    ".agents/skills/sc2-product-owner/board.json",
    ".agents/skills/sc2-product-owner/board.html",
    ".agents/skills/sc2-product-owner/references/notes.md",
    ".agents/skills/sc2-coordinator/.env",
    ".agents/skills/sc2-coordinator/review.mp4",
    ".agents/skills/sc2-coordinator/agents/settings.yaml",
    ".agents/skills/sc2-coordinator/references/notes.md",
    "local/sc2-coordinator/decisions.sqlite",
    "local/sc2-coordinator/decisions.sqlite-journal",
    "tokens.json",
    "github-token.txt",
    "client_secret.json",
    "keys/internal.p12",
    "private/key.pem",
    "local.settings.json",
    "api.token",
    "api.port",
    "icons.local",
    "updates.ini",
    "library.sqlite",
    "discover/catalog.sqlite-wal",
    "replays/example.SC2Replay",
    "dist/SC2Companion-Windows-x64.zip",
    "previews/test.png",
    "docs/images/profile.png",
    "docs/architecture/index.html",
    "docs/architecture/01-context.svg",
    "docs/architecture/plantuml.jar",
    "docs/architecture/private.puml",
    "companion/loading-preview.png",
    "companion/overlay-preview.jpg",
    "companion/personal.jsonl.gz",
    "companion/nested/openings.jsonl.gz",
    "docs/private_notes.txt",
    "docs/PrivateNotes.md",
    "companion/PrivateKey.pem",
    "companion/.env.py",
    "companion/.hidden/config.py",
    "companion/settings.env.py",
    "companion/local_settings.py",
    "companion/config_local.py",
    "companion/access_key.py",
    "companion/AwsAccessKey.py",
    "companion/credentials.py",
    "companion/nested/ACCESS_TOKEN.py",
    "companion/private/data.py",
    "tools/service-account.py",
    "tools/GitHubToken.py",
    "tools/access.local.py",
    "tools/unreviewed.py",
    "tests/SecretValues.py",
    ".github/workflows/passwords.yml",
    "docs/Api_Keys.md",
}

PUBLIC = {
    "AGENTS.md",
    "CONTEXT.md",
    ".agents/skills/sc2-coordinator/SKILL.md",
    ".agents/skills/sc2-product-owner/SKILL.md",
    ".agents/skills/sc2-product-owner/agents/openai.yaml",
    ".agents/skills/sc2-product-owner/board.ps1",
    ".agents/skills/sc2-product-owner/references/interview.md",
    ".agents/skills/sc2-product-owner/references/operations.md",
    ".agents/skills/sc2-coordinator/agents/openai.yaml",
    ".agents/skills/sc2-coordinator/references/feature-research.md",
    ".agents/skills/sc2-coordinator/references/project-plans.md",
    ".agents/skills/sc2-coordinator/references/visual-review.md",
    ".gitignore",
    ".gitattributes",
    "LICENSE",
    "README.md",
    "Run Companion.vbs",
    "pyproject.toml",
    "uv.lock",
    "launch.pyw",
    "package.ps1",
    "release.ps1",
    "companion/starters.json",
    "companion/openings.jsonl.gz",
    "companion/loading-space.png",
    "companion/loading-arena.png",
    "companion/loading-portraits.png",
    "companion/loading_preview.py",
    "companion/planning/production.py",
    "companion/updates.py",
    "tools/bot_worker.py",
    "tools/bot_worker/requirements.txt",
    "tools/bot_worker/opening/config.yml",
    "tools/bundle.py",
    "tools/check_map_depot.py",
    "tools/codebase_index.py",
    "tools/export_discover.py",
    "tools/plan_decisions.py",
    "tools/check_version.ps1",
    "tools/check_ci.ps1",
    "tools/notices.py",
    "tools/verify_standalone.py",
    "tests/test_release_workflow.py",
    "tests/test_repository_privacy.py",
    ".github/workflows/windows.yml",
    ".github/workflows/release.yml",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    "docs/images/library.png",
    "docs/images/visualizer.png",
    "docs/images/overlay.png",
    "docs/images/download.svg",
    "docs/releases.md",
    "docs/loading-art.md",
    "docs/codebase-map.md",
    "docs/codebase-index.md",
    "docs/adr/0001-single-process-qt-and-local-service.md",
    "docs/architecture/README.md",
    "docs/architecture/01-context.puml",
    "docs/architecture/style.iuml",
    "docs/architecture/render.py",
    "licenses/LGPL-3.0-only.txt",
}


@pytest.mark.parametrize("ignorecase", ["true", "false"])
def test_ignore_rules_keep_local_files_out_of_source(tmp_path, ignorecase):
    if not shutil.which("git"):
        pytest.skip("Git is required to exercise ignore rules.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    shutil.copyfile(ROOT / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "--quiet", "--template="], cwd=tmp_path, env=env, check=True)
    result = subprocess.run(
        [
            "git",
            "-c",
            f"core.ignorecase={ignorecase}",
            "check-ignore",
            "--no-index",
            "-z",
            "--stdin",
        ],
        input=b"".join(os.fsencode(p) + b"\0" for p in (PUBLIC | PRIVATE)),
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        check=True,
    )
    assert set(os.fsdecode(result.stdout).rstrip("\0").split("\0")) == PRIVATE


def test_tracked_files_obey_repository_ignore_rules():
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("No Git index in this source copy.")
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-per-directory=.gitignore", "-z"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        check=True,
    )
    if result.stdout:
        pytest.fail("A tracked path matches repository ignore rules. Review the index locally.")
