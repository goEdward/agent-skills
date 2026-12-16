param([switch]$InstallPython, [string[]]$SetupArgs)
$ErrorActionPreference = 'Stop'
function Find-Python {
    foreach ($name in 'py', 'python3', 'python') {
        foreach ($app in Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue) {
            if ($app.Source -match '\\Microsoft\\WindowsApps\\python3?\.exe$') { continue }
            $options = if ($name -eq 'py') { '-3' }
            try {
                $path = & $app.Source @options -I -B -X utf8 -c "import sys; sys.exit(1) if sys.version_info < (3,10) else print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path -PathType Leaf)) { return $path }
            } catch { continue }
        }
    }
    foreach ($rel in '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe', 'AppData/Local/Programs/Python/Python312/python.exe') {
        $path = Join-Path $env:USERPROFILE $rel
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            & $path -I -B -c "import sys; sys.exit(sys.version_info < (3,10))"
            if ($LASTEXITCODE -eq 0) { return $path }
        }
    }
}
$exe = Find-Python
if (!$exe -and $InstallPython) {
    if (!(Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Python 3.12 from python.org and retry.' }
    & winget install --exact --id Python.Python.3.12 --scope user
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $exe = Find-Python
}
if (!$exe) { throw 'Python 3.10+ unavailable. Run bootstrap.ps1 -InstallPython to install with winget.' }
if (!$SetupArgs) { Write-Output $exe; exit 0 }
& $exe -B -X utf8 (Join-Path $PSScriptRoot 'setup.py') @SetupArgs
exit $LASTEXITCODE
