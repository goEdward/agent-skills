$ErrorActionPreference = "Stop"

# Automatically resolve repository root (supports both direct repo execution and Windows managed copy)
$SkillRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$MarkerPath = Join-Path $SkillRoot ".agent-skills-managed.json"
$DefaultRepo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..\..")).Path
if (Test-Path $MarkerPath) {
    try {
        $Marker = Get-Content -Path $MarkerPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($Marker.repoRoot -and (Test-Path (Join-Path $Marker.repoRoot ".git"))) {
            $DefaultRepo = $Marker.repoRoot
        }
    } catch {
        # Fallback to relative repo root
    }
}
$RepoDir = if ($env:SKILLS_REPO_DIR) { $env:SKILLS_REPO_DIR } else { $DefaultRepo }

Write-Host "==> Pulling latest skills & syncing Windows real directory copies in: $RepoDir"
python "$RepoDir\skills\sync-skills\scripts\sync_tool.py" pull --repo "$RepoDir" --refresh-setup
Write-Host "==> Done."
