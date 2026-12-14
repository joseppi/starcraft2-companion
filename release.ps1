# Inspect the checkout or request a release of the verified main commit.
[CmdletBinding(DefaultParameterSetName='Version')]
param(
    [Parameter(Mandatory, ParameterSetName='Version')] [string] $Version,
    [Parameter(Mandatory, ParameterSetName='Bump')] [ValidateSet('Patch','Minor','Major')] [string] $Bump,
    [Parameter(Mandatory, ParameterSetName='Inspect')] [switch] $Inspect,
    [Parameter(ParameterSetName='Version')] [string] $ExpectedSha,
    [switch] $ReviewedChanges,
    [switch] $ReviewedFiles,
    [switch] $DryRun
)

$ErrorActionPreference = 'Stop'
$repository = 'joseppi/starcraft2-companion'

function Stop-IncompleteRelease([string[]] $Missing) {
    foreach ($item in $Missing) { Write-Warning $item }
    throw "Release checklist incomplete. $($Missing -join ' ')"
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Version) { & ./tools/check_version.ps1 -Version $Version -SyntaxOnly }

    # Each empty message in the inspection report represents a successful check.
    $checks = [ordered]@{
        main = ''; clean = ''; origin = ''; cli = ''
        sync = 'Verify the GitHub commit and releases after fixing the local checks.'
    }
    $branch = git branch --show-current
    if ($LASTEXITCODE -or $branch -cne 'main') { $checks.main = 'Check out main.' }
    $changes = git status --porcelain --untracked-files=normal
    if ($LASTEXITCODE -or $changes) { $checks.clean = 'Resolve uncommitted changes.' }
    # Git still tracks files that were added by force or before an ignore rule changed.
    $privateFiles = git ls-files --cached --ignored --exclude-per-directory=.gitignore
    if ($LASTEXITCODE) { $checks.clean = 'Could not verify the tracked files against .gitignore.' }
    elseif ($privateFiles) { $checks.clean = 'Tracked files match .gitignore. Review them before releasing.' }
    $head = git rev-parse --verify --quiet HEAD
    if ($LASTEXITCODE -or $head -cnotmatch '^[0-9a-f]{40}\z') { $checks.main = 'A commit on main is required.' }
    if ($ExpectedSha -and $head -cne $ExpectedSha) { $checks.main = 'The previewed commit changed. Refresh and review it again.' }
    $remote = git config --get remote.origin.url
    $upstream = $remote -and $remote -match '^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)joseppi/starcraft2-companion(?:\.git)?/?$'
    if (-not $upstream) { $checks.origin = "Set origin to the GitHub repository $repository." }
    $cli = Get-Command gh -CommandType Application -ErrorAction SilentlyContinue
    if (-not $cli) { $checks.cli = 'Install GitHub CLI to publish from this checkout.' }

    $review = @()
    if (-not $ReviewedChanges) { $review += 'Review the version and changes (-ReviewedChanges).' }
    if (-not $ReviewedFiles) { $review += 'Check that all files are safe to share (-ReviewedFiles).' }

    # A missing review or invalid checkout must never trigger a network request on publish.
    $localIssues = @($checks.main, $checks.clean, $checks.origin, $checks.cli) + $review
    $localIssues = @($localIssues | Where-Object { $_ })
    if (-not ($DryRun -or $Inspect) -and $localIssues.Count) { Stop-IncompleteRelease $localIssues }
    $source = 'Local'
    # This project starts unpublished. Once initialized, only GitHub can confirm the count.
    $officialReleaseCount = if (-not $head -and -not $remote) { 0 } else { $null }
    if (-not $DryRun -and $upstream -and $cli) {
        $publishedHead = gh api "repos/$repository/git/ref/heads/main" --jq '.object.sha'
        if ($LASTEXITCODE -or -not $publishedHead) {
            $checks.sync = 'Cannot read GitHub main. Check gh auth status and your connection.'
        } else {
            $tags = @(gh api --paginate "repos/$repository/releases?per_page=100" --jq '.[] | select(.draft == false and .prerelease == false) | .tag_name')
            if ($LASTEXITCODE) { $checks.sync = 'Cannot read GitHub releases.' }
            else {
                $officialReleaseCount = $tags.Count
                $source = 'GitHub'
                $checks.sync = if ($publishedHead -ceq $head) { '' } else { 'Local main must match GitHub main exactly.' }
            }
        }
    }
    if ($DryRun) { $checks.sync = 'Offline preview skips GitHub verification.' }
    $problems = @($checks.Values | Where-Object { $_ })
    if (-not ($DryRun -or $Inspect) -and $problems.Count) { Stop-IncompleteRelease $problems }
    if ($source -eq 'Local') {
        $tags = @(git tag --list)
        if ($LASTEXITCODE) { throw 'Cannot read local tags.' }
    }
    if ($Inspect -or $Bump) {
        $proposal = & ./tools/check_version.ps1 -Tags $tags -Suggest
        if ($Inspect) {
            $proposal += @{
                officialReleaseCount = $officialReleaseCount
                branch = [string]$branch; head = [string]$head; source = $source
                checks = $checks; problems = $problems; repository = $repository; upstream = $upstream
            }
            $proposal | ConvertTo-Json -Depth 3 -Compress
            return
        }
        $Version = if ($proposal.previous) { $proposal.options[$Bump] } else { $proposal.options['First release'] }
        if (-not $Version) { throw "Cannot increase $Bump within the Windows version limits." }
    }
    $null = & ./tools/check_version.ps1 -Version $Version -Tags $tags
    if ($DryRun) {
        Write-Output "Validated v$Version against local tags. No network calls or changes."
        foreach ($problem in ($problems + $review)) { Write-Warning $problem }
        return
    }

    # Pass both explicit reviews to GitHub. The workflow checks them before testing and publishing.
    $run = gh api --method POST -H 'X-GitHub-Api-Version: 2026-03-10' "repos/$repository/actions/workflows/release.yml/dispatches" -f ref=main -f "inputs[version]=$Version" -f "inputs[expected_sha]=$head" -F "inputs[reviewed_changes]=true" -F "inputs[reviewed_files]=true" --jq '.workflow_run_id'
    if ($LASTEXITCODE) { throw 'Could not confirm dispatch. Check Actions before retrying.' }
    $path = if ($run -match '^[0-9]+$') { "runs/$run" } else { 'workflows/release.yml' }
    Write-Output "Requested v$Version at $head. Follow https://github.com/$repository/actions/$path"
} finally {
    Pop-Location
}
