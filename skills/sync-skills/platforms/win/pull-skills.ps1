$ErrorActionPreference = "Stop"

# Automatically resolve repository root (supports both Windows managed copy and direct repo execution)
$SkillRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$MarkerPath = Join-Path $SkillRoot ".agent-skills-managed.json"
$DefaultRepo = $null
if (Test-Path $MarkerPath) {
    try {
        $Marker = Get-Content -Path $MarkerPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($Marker.repoRoot -and (Test-Path (Join-Path $Marker.repoRoot ".git"))) {
            $DefaultRepo = $Marker.repoRoot
        }
    } catch {
        # Fallback to relative repo root below
    }
}
if (-not $DefaultRepo) {
    $CandidateRepo = Join-Path $PSScriptRoot "..\..\..\.."
    if (Test-Path $CandidateRepo) {
        $DefaultRepo = (Resolve-Path $CandidateRepo).Path
    } else {
        throw "Could not locate agent-skills repository root. Set SKILLS_REPO_DIR or run setup.py --maintainer."
    }
}
$RepoDir = if ($env:SKILLS_REPO_DIR) { $env:SKILLS_REPO_DIR } else { $DefaultRepo }

$PythonCmd = $null
if (Get-Command "py" -ErrorAction SilentlyContinue) {
    & py -3 --version *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonCmd = "py"
    }
}
if (-not $PythonCmd -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
    & python --version *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonCmd = "python"
    }
}
if (-not $PythonCmd) {
    throw "Python 3 not found on PATH (tried 'py -3' and 'python')."
}

Write-Host "==> Pulling latest skills & syncing Windows real directory copies in: $RepoDir"
if ($PythonCmd -eq "py") {
    & py -3 "$RepoDir\skills\sync-skills\scripts\sync_tool.py" --repo "$RepoDir" pull --refresh-setup
} else {
    & python "$RepoDir\skills\sync-skills\scripts\sync_tool.py" --repo "$RepoDir" pull --refresh-setup
}
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
Write-Host "==> Done."
