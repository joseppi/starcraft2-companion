# Run from any checkout. No mode starts StarCraft II or builds release archives.
[CmdletBinding()]
param([switch]$Full, [string]$Base = 'origin/develop', [switch]$PlanOnly)
$ErrorActionPreference = 'Stop'
$previousHome = $env:SC2_COMPANION_HOME
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $env:SC2_COMPANION_HOME = Join-Path $env:TEMP ("SC2-check-" + [guid]::NewGuid())
    Write-Host "Isolated profile $env:SC2_COMPANION_HOME"
    function Invoke-LocalCheck {
        & uv run --locked @args
        if ($LASTEXITCODE -ne 0) { throw "Local check failed ($LASTEXITCODE) $args" }
    }
    if ($Full) {
        $plan = Invoke-LocalCheck python -m tools.test_impact --full | ConvertFrom-Json
    } else {
        $plan = Invoke-LocalCheck python -m tools.test_impact --base $Base | ConvertFrom-Json
    }
    Write-Host "$($plan.mode) - $($plan.reason)" $plan.targets
    if ($PlanOnly) { return }
    Invoke-LocalCheck ruff check
    Invoke-LocalCheck ruff format --check
    Invoke-LocalCheck python tools/codebase_index.py check
    if ($plan.mode -eq 'docs') { return }
    if ($plan.mode -eq 'full') {
        Invoke-LocalCheck pytest -q
    } else {
        $targets = @($plan.targets)
        if (!$targets.Count) { throw 'Empty test selection.' }
        Invoke-LocalCheck pytest -q @targets
    }
} finally {
    $env:SC2_COMPANION_HOME = $previousHome
    Pop-Location
}
