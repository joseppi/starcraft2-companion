# Local pre-PR (develop) and pre-promotion (main) gate.
# Default: static checks, missing-dependency tests, and replay/Play/Watch tests.
# -Full: adds full pytest coverage, map depot check, app packaging, bot worker ZIP, and standalone smoke.
# -LiveSC2: additionally runs opt-in live StarCraft II checks in an isolated temp profile.
[CmdletBinding()]
param(
    [switch]$Full,
    [switch]$LiveSC2,
    [string]$Replay = '',
    [string]$MapPath = ''
)
$ErrorActionPreference = 'Stop'
$previousHome = $env:SC2_COMPANION_HOME
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $env:SC2_COMPANION_HOME = Join-Path $env:TEMP ("SC2-premain-" + [guid]::NewGuid())
    Write-Host "Isolated profile $env:SC2_COMPANION_HOME"

    function Invoke-Gate {
        param([string]$Name, [scriptblock]$Body)
        Write-Host "==> $Name"
        & $Body
        if ($LASTEXITCODE -ne 0) { throw "Gate failed ($LASTEXITCODE): $Name" }
        Write-Host "PASS $Name"
    }

    Invoke-Gate 'Ruff lint' { uv run --locked ruff check }
    Invoke-Gate 'Ruff format' { uv run --locked ruff format --check }
    Invoke-Gate 'Codebase index' { uv run --locked python tools/codebase_index.py check }

    if ($Full) {
        Invoke-Gate 'Full pytest suite' { uv run --locked pytest -q --cov=companion }
        Invoke-Gate 'Map depot check' { uv run --locked python -m tools.check_map_depot }
        Invoke-Gate 'Package app' { .\package.ps1 }
        Invoke-Gate 'Bot worker ZIP smoke' { uv run --locked python -m tools.bot_worker --zip-only }
        Invoke-Gate 'Standalone smoke' { uv run --locked python -m tools.verify_standalone --reuse-dist }
    } else {
        Invoke-Gate 'Missing-dependency & replay/Play/Watch tests' {
            uv run --locked pytest -q `
                tests/test_missing_dependencies.py `
                tests/test_replay_viewer.py `
                tests/test_play_session.py `
                tests/test_play_paired.py `
                tests/test_watch_engine.py `
                tests/test_field_practice_map.py
        }
    }

    if ($LiveSC2) {
        $liveArgs = @('python', '-m', 'tools.live_smoke')
        if ($Replay) { $liveArgs += @('--replay', $Replay) }
        if ($MapPath) { $liveArgs += @('--map', $MapPath) }
        Invoke-Gate 'Live SC2 smoke' { uv run --locked @liveArgs }
    } else {
        Write-Host 'SKIP Live SC2 smoke (pass -LiveSC2 to run locally with SC2 installed).'
    }
} finally {
    $env:SC2_COMPANION_HOME = $previousHome
    Pop-Location
}
