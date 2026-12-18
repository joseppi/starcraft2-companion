# Windows releases

Each Alpha release (`v0.x.y`, starting with `v0.1.0 (Alpha)`) uses a two-archive model:

- **`SC2Companion-Windows-x64.zip`** (+ `.sha256`) — the portable desktop app (MIT + LGPLv3 Qt). Replay visualization, Library, Overlay, Game Plan, and **Play vs Built-in AI** work out of the box.
- **`SC2Companion-BotWorker-Windows-x64.zip`** (+ `.sha256`) — optional experimental bot runtime (containing GPLv3 `SC2MapAnalysis` / `cython-extensions-sc2` isolated in a child process). Users can download it with one click inside **Play** into `%LOCALAPPDATA%\SC2 Companion\bot-worker\`.

## Verify a download

Download both assets from the [same official release](https://github.com/joseppi/starcraft2-companion/releases/latest).
In PowerShell, open the folder containing the two files and compare the checksum.

```powershell
$zip = 'SC2Companion-Windows-x64.zip'
$expected = (Get-Content -LiteralPath "$zip.sha256" -Raw).Split(' ')[0]
$actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
if ($actual -ne $expected) { throw 'Checksum mismatch. Do not use this download.' }
'Checksum matches.'
```

A matching hash confirms that the ZIP matches the published checksum. These builds do not carry a Windows code signature. Obtain both files from the official repository.

## Release checklist

`-Inspect` reports `officialReleaseCount`. It starts at zero in the initial checkout without a commit or remote. Once initialized, the count comes from GitHub Releases and is unknown offline. Drafts, prereleases and standalone tags do not count. Use the latest published version for version increments and the count to track how many official releases exist.

Run `.\release.ps1 -Inspect` to check the current branch and commit, working tree, GitHub remote, CLI and published releases. A release request also validates the chosen version. GitHub builds the tested commit on `main` from a clean checkout. Local ZIPs stay on your machine.

Complete both manual checks for this release.

- **I reviewed the version and changes** — make sure the version fits the changes in the selected commit.
- **I checked the files for sharing** — check for personal data, credentials and assets you lack permission to distribute.

The command reports missing items and stops before dispatch. GitHub requires the same reviews when you start the workflow directly. The tests, clean ZIP launch, commit, tag and checksum checks must all pass before publication. Local ZIP builds remain available with any valid version.

## Build locally

Quit the running development build. From the project root on Windows x64, run the following in PowerShell.

```powershell
uv sync --locked --python 3.12
.\package.ps1 -Version 0.1.0
```

This creates `dist\SC2Companion\SC2Companion.exe`, the ZIP and its checksum.
**Share only the ZIP and checksum.** The script never packages a previous `dist` directory.
Use `-ZipOnly` to leave the unpacked development copy alone.

[The builder](../tools/bundle.py) uses a temporary PyInstaller directory, adds the reviewed starter data, offline Discovery catalogue and generated version file, collects notices and validates every archive path. It renders the 512×512 PNGs from the [original designs](../companion/artwork.py) in a fresh folder. Personal icon folders are never used as build inputs. It checks the Windows file version, extracts into a path containing spaces and exercises a new temporary profile with Python and the virtual environment removed from PATH. The final files appear only after this succeeds.

File order and ZIP entry dates are fixed. Native tools, interpreter builds and PE timestamps may still differ between builds. Compare a download against its own release's checksum.

## One-time repository setup

The owner of `joseppi/starcraft2-companion` completes these steps once before publication.

1. [Review the files Git will include](../CONTRIBUTING.md#check-what-git-will-include), the [MIT license](../LICENSE), the [third-party notices](../THIRD_PARTY_NOTICES.md) and access to the matching Qt sources. Exclude credentials, profile folders, third-party art, raw replay files, downloaded archives and development binaries. The release command blocks tracked files that match repository ignore rules. New release assets come from a clean checkout.
2. Create the public repository, set the remote named `origin` and publish the reviewed initial commit on `main`. These are separate maintainer actions. The release script never stages, commits or pushes changes.
3. In repository **Settings → General → Releases**, select [Enable release immutability](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes) **before** the first release. Leave normal Actions permissions read-only. Only the publish job requests `contents: write`. Protect changes to the workflows and allow releases only after Windows checks pass on the exact commit on `main`.
4. To publish from PowerShell, install [GitHub CLI](https://cli.github.com/) and authenticate with `gh auth login`. The Actions button also works without a local CLI.

## Publish from main

First, verify locally on `develop` (including full `pytest` and the clean-profile standalone check `uv run --locked python -m tools.verify_standalone`), then promote verified `develop` into `main`: merge (or fast-forward) `develop` into `main`, push `origin main`, and wait for [Windows CI](../.github/workflows/windows.yml) to pass on that exact commit.

After the first reviewed commit has been pushed, preview the checks. Only include the two review switches once you have completed [both reviews](#release-checklist).

```powershell
.\release.ps1 -Version 0.1.0 -DryRun
.\release.ps1 -Version 0.1.0 -ReviewedChanges -ReviewedFiles
```

After the first publication, you can have the tool calculate the next version from the latest official GitHub release. Choose one command per release.

| Command | Given v1.9.9 | Use |
| --- | --- | --- |
| `.\release.ps1 -Bump Patch -ReviewedChanges -ReviewedFiles` | 1.9.10 | Fixes |
| `.\release.ps1 -Bump Minor -ReviewedChanges -ReviewedFiles` | 1.10.0 | Compatible features |
| `.\release.ps1 -Bump Major -ReviewedChanges -ReviewedFiles` | 2.0.0 | Breaking changes |

Add `-DryRun` for an offline preview, or use `.\release.ps1 -Inspect` to print the checks and version suggestions. With no published releases, all three bump options use the development version in `pyproject.toml`. An explicit `-Version` always selects the requested number.

Alternatively, open **Actions → Release → Run workflow**, select **main**, enter the version without `v`, confirm both reviews and leave the optional commit blank. An unchecked review stops the workflow with a warning.
The command uses [GitHub CLI](https://cli.github.com/manual/gh_api) to [dispatch that workflow](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) with the local commit ID. A successful dispatch only means the job was requested. Follow the returned run link or check [Actions](https://github.com/joseppi/starcraft2-companion/actions/workflows/release.yml) to see the result.

- The offline dry run checks local tags and reports missing prerequisites. If it reports a missing first release, refresh your local tags with `git fetch --tags origin`. A real request checks GitHub's published releases directly, even when your local tags are stale. It requires a clean working tree on `main`, the intended GitHub remote and the exact published commit.
- Use three decimal components between 0 and 65535 with no leading zeroes, suffixes or build metadata. The first release must match the development version. After that, choose a version newer than every official release and use an unused tag. The input stamps both the executable and in-app version. Source runs use the development version in `pyproject.toml`. No version-bump commit is generated.
- [Windows](../.github/workflows/windows.yml) runs Ruff, pytest, Blizzard map depot verification, PyInstaller packaging/smoke (`SC2Companion-Windows-x64.zip`), and relocatable BotWorker packaging/smoke (`SC2Companion-BotWorker-Windows-x64.zip`) on pushes to `main`. Release requests require a successful Windows push run for the exact commit being published, rebuild versioned release ZIPs, and upload both archives with checksums.
- [Release](../.github/workflows/release.yml) waits for success. Its publishing job downloads the verified assets, compares both checksums, and checks that neither the latest official release nor the tested main commit changed. [GitHub CLI](https://cli.github.com/manual/gh_release_create) creates the tag at the tested SHA, generates notes since the previous release, attaches both ZIPs and their `.sha256` files, and publishes the latest stable version. Release runs are serialized.
- Confirm the release is marked immutable and the [permanent download](https://github.com/joseppi/starcraft2-companion/releases/latest/download/SC2Companion-Windows-x64.zip) works. Test **Settings → App & updates → Check for updates** from an older installation. The app reads [GitHub's latest release metadata](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) and requires both uploaded assets.

## Release branches

After publication, Actions checks that the tag resolves to the tested commit, creates a permanent branch named `release-v<version>` there and creates or fast-forwards `release` to that commit. The hyphen lets both branch names coexist. The ZIP gets its version from the workflow input. To rebuild from a snapshot, pass the matching version to `package.ps1`.

Reserve these branches for Actions. Configure GitHub rules to prevent updates and deletions on `release-v*` while allowing creation. Keep `release` writable by Actions and block force pushes and deletion. Release fixes go through `main` with a new version.

## If something fails

Publication and branch updates are separate operations. If publication succeeded but a branch update failed, verify the release tag against the tested SHA in the run. Create only the missing snapshot at that SHA and fast-forward `release` only if this is still the latest stable version. Investigate any divergence. Never force an update or rerun publication for an existing release.

A failed verification skips publishing. If the publish step fails, inspect the run, tags and any draft before retrying. Do not retarget a published tag or silently replace a binary. Publish a higher patch version with the correction. If a newer app upgraded the profile, an older app may refuse it. Use [a separate recovery profile](architecture.md#schema-upgrades) and keep the original safe.
