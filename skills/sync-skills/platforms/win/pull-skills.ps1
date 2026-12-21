$ErrorActionPreference = "Stop"

# Automatically resolve repository root (supports both Windows managed copy and direct repo execution)
$SkillRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$MarkerPath = Join-Path $SkillRoot ".agent-skills-managed.json"
$DefaultRepo = $null
if (-not $env:SKILLS_REPO_DIR -and (Test-Path -LiteralPath $MarkerPath)) {
    try {
        $Marker = Get-Content -LiteralPath $MarkerPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($Marker.managedBy -eq "agent-skills" -and $Marker.repoRoot -and (Test-Path -LiteralPath (Join-Path $Marker.repoRoot ".git"))) {
            $DefaultRepo = $Marker.repoRoot
        } else { throw "Invalid repository marker." }
    } catch {
        throw "Invalid repository marker. Set SKILLS_REPO_DIR."
    }
}
if (-not $DefaultRepo -and -not $env:SKILLS_REPO_DIR) {
    $CandidateRepo = Join-Path $PSScriptRoot "..\..\..\.."
    if (Test-Path $CandidateRepo) {
        $DefaultRepo = (Resolve-Path $CandidateRepo).Path
    } else {
        throw "Could not locate agent-skills repository root. Set SKILLS_REPO_DIR or run setup.py --maintainer."
    }
}
$RepoDir = if ($env:SKILLS_REPO_DIR) { $env:SKILLS_REPO_DIR } else { $DefaultRepo }

$RepoDir = (Resolve-Path -LiteralPath $RepoDir).Path
$GitRoot = & git -C $RepoDir rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0 -or !$GitRoot -or (Resolve-Path -LiteralPath $GitRoot).Path -ne $RepoDir) {
    throw "Expected an agent-skills Git worktree. Check SKILLS_REPO_DIR."
}
foreach ($relative in "bootstrap.ps1", "setup.py", "skills\sync-skills\scripts\sync_tool.py") {
    if (!(Test-Path -LiteralPath (Join-Path $RepoDir $relative) -PathType Leaf)) {
        throw "Missing $relative. Check SKILLS_REPO_DIR."
    }
}
# Probe the same interpreter as setup before updating the checkout.
$PythonCmd = & (Join-Path $RepoDir "bootstrap.ps1")
if (!$PythonCmd -or !(Test-Path -LiteralPath $PythonCmd -PathType Leaf)) {
    throw "Python 3.10+ required before pulling."
}
Write-Host "==> Pulling latest skills in: $RepoDir"
& $PythonCmd -B -X utf8 "$RepoDir\skills\sync-skills\scripts\sync_tool.py" --repo "$RepoDir" pull --refresh-setup
$Result = $LASTEXITCODE
if ($Result -ne 0) {
    Write-Warning "Check Git status. If Git succeeded but mounts failed, fix the error and retry:"
    Write-Host "& `"$PythonCmd`" `"$RepoDir\setup.py`" --refresh-installed"
    exit $Result
}
Write-Host "==> Done."
