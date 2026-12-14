# Shared by the local release command and the Windows build job.
[CmdletBinding(DefaultParameterSetName='Validate')]
param(
    [Parameter(Mandatory, ParameterSetName='Validate')] [string] $Version,
    [string[]] $Tags = @(),
    [Parameter(ParameterSetName='Validate')] [switch] $SyntaxOnly,
    [Parameter(Mandatory, ParameterSetName='Suggest')] [switch] $Suggest
)

$ErrorActionPreference = 'Stop'
$number = '(?:0|[1-9][0-9]{0,4})'
$pattern = "^$number\.$number\.$number\z"
if (-not $Suggest -and ($Version -cnotmatch $pattern -or ($Version.Split('.') | Where-Object { [int]$_ -gt 65535 }))) {
    throw 'Use MAJOR.MINOR.PATCH with numbers from 0 to 65535 and no leading zeros.'
}
if ($SyntaxOnly) { return }

$previous = $Tags | Where-Object {
    $_ -cmatch '^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\z'
} | ForEach-Object { [version]$_.Substring(1) } | Sort-Object -Descending | Select-Object -First 1

if ($null -eq $previous) {
    $project = Get-Content -LiteralPath "$PSScriptRoot/../pyproject.toml" -Raw
    if ($project -cnotmatch '(?m)^version = "([0-9.]+)"\r?$') { throw 'Missing project version.' }
    $firstVersion = $Matches[1]
    & $PSCommandPath -Version $firstVersion -SyntaxOnly
}

if ($Suggest) {
    $options = [ordered]@{}
    if ($null -eq $previous) {
        $options['First release'] = $firstVersion
    } else {
        $major, $minor, $patch = $previous.Major, $previous.Minor, $previous.Build
        if ($patch -lt 65535) { $options['Patch'] = "$major.$minor.$($patch + 1)" }
        if ($minor -lt 65535) { $options['Minor'] = "$major.$($minor + 1).0" }
        if ($major -lt 65535) { $options['Major'] = "$($major + 1).0.0" }
    }
    return @{ previous = [string]$previous; options = $options }
}

if ($null -eq $previous) {
    if ($Version -ne $firstVersion) { throw "The first release must match the project version $firstVersion." }
} else {
    if ([version]$Version -le $previous) { throw "Version $Version must be newer than $previous." }
    "v$previous"
}
