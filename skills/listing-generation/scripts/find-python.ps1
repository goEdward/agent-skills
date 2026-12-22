# Emit only a verified executable path. No downloads or persistent PATH changes.
function Test-Interpreter([string]$Executable, [string[]]$Options) {
    if (!$Executable -or $Executable -match '\\Microsoft\\WindowsApps\\python[\d.]*\.exe$') { return }
    try {
        $path = & $Executable @Options -I -B -X utf8 -c "import sys; sys.exit(1) if sys.version_info < (3, 8) else print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path -PathType Leaf)) { return $path }
    } catch { return }
}

foreach ($name in 'py','python3','python') {
    $options = if ($name -eq 'py') { '-3' }
    foreach ($app in Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue) {
        $result = Test-Interpreter $app.Source $options
        if ($result) { return $result }
    }
}
$bundled = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
if (Test-Path -LiteralPath $bundled) {
    $result = Test-Interpreter $bundled
    if ($result) { return $result }
}
$uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($uv) {
    $candidate = & $uv.Source python find --offline --no-python-downloads '>=3.8' 2>$null
    if ($LASTEXITCODE -eq 0) {
        $result = Test-Interpreter $candidate
        if ($result) { return $result }
    }
}
throw 'No working Python 3 found. Check the client runtime or install Python.'
