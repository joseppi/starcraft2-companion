[CmdletBinding()]
param(
    [string] $Version,
    [switch] $ZipOnly
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = '.\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Run uv sync --locked --python 3.12 first.' }
    $options = @()
    if ($PSBoundParameters.ContainsKey('Version')) { $options += @('--version', $Version) }
    if ($ZipOnly) { $options += '--zip-only' }
    & $python -m tools.bundle @options
    if ($LASTEXITCODE) { throw 'Packaging failed.' }
} finally {
    Pop-Location
}
