# Run from any checkout. Neither mode starts StarCraft II or builds release archives.
[CmdletBinding()]
param([switch]$Full)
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
    Invoke-LocalCheck ruff check
    Invoke-LocalCheck ruff format --check
    Invoke-LocalCheck python tools/codebase_index.py check
    if ($Full) {
        Invoke-LocalCheck pytest -q
    } else {
        $targets = @(Get-ChildItem tests -File -Filter 'test_*.py' |
            Where-Object { $_.BaseName -match '^test_(adaptive|continuation|zerg_|queenbot_|bot_|opponent_|play_paired|replay_(opponents|workers|production|tunnels|zerg|airlift))' } |
            Select-Object -ExpandProperty FullName)
        if (!$targets.Count) { throw 'No offline bot tests found.' }
        Invoke-LocalCheck pytest -q @targets
    }
} finally {
    $env:SC2_COMPANION_HOME = $previousHome
    Pop-Location
}
