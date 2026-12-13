param([switch]$NativeCheck,
      [string]$Python="$env:LOCALAPPDATA\Waystone\build-env\Scripts\python.exe")
$ErrorActionPreference="Stop"
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONIOENCODING="utf-8"
$root=Join-Path $env:LOCALAPPDATA "Waystone\reviews"
$out=Join-Path $root (Get-Date -Format "yyyyMMdd-HHmmss-fff")
New-Item -Path $out -ItemType Directory -Force | Out-Null
Write-Output "Review output: $out"
$oldCoverage=$env:COVERAGE_FILE
$oldNative=$env:WAYSTONE_NATIVE_CHECK
try {
    $env:COVERAGE_FILE=Join-Path $out ".coverage"
    $env:WAYSTONE_NATIVE_CHECK='0'
    if($NativeCheck){
        if(Get-Process -Name 'Waystone','PathOfExile*' -ErrorAction SilentlyContinue){ throw "Native registration test requires the game and companion to be closed. Leave them running and omit -NativeCheck." }
        $env:WAYSTONE_NATIVE_CHECK='1'
    }
    & $Python -m ruff check .
    if($LASTEXITCODE){throw "Ruff issues"}
    & $Python -m ruff format --check --line-length 110 .
    if($LASTEXITCODE){throw "Formatting issues"}
    & $Python -m pyright --pythonpath $Python --outputjson . > "$out\types.json"
    if($LASTEXITCODE){throw "See $out\types.json"}
    & $Python -m coverage run --source=. -m unittest discover -s tests -v 2>&1 | Tee-Object -FilePath "$out\tests.txt"
    if($LASTEXITCODE){throw "Test failures"}
    if (Select-String -LiteralPath "$out\tests.txt" -SimpleMatch 'Traceback (most recent call last)' -Quiet) { throw "Unhandled exception in Windows callback. Review tests.txt." }
    & $Python -m coverage run --append --source=. visual_check.py --fixture "$out\screens"
    if($LASTEXITCODE){throw "Inspect $out\screens\result.json"}
    & $Python -m coverage run --append --source=. waystone.py --self-test --fixture "$out\self-test"
    if($LASTEXITCODE){throw "Desktop rehearsal failed"}
    $result=Get-Content -LiteralPath "$out\self-test\result.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    if(!$result.verified -or $result.alerts.Count){throw "Unexpected labels in desktop rehearsal"}
    & $Python -m coverage run --append --source=. waystone.py --friends-test "$out\friends"
    if($LASTEXITCODE -or !(Test-Path -LiteralPath "$out\friends\friends.json")){throw "Clean guide profile check failed"}
    $files=Get-ChildItem -File -Filter '*.py' | ForEach-Object Name
    & $Python -m coverage report --fail-under=80 $files | Tee-Object -FilePath "$out\coverage.txt"
    if($LASTEXITCODE){throw "Coverage check failed"}
    Write-Output "Review completed: $out"
} finally {
    $env:COVERAGE_FILE=$oldCoverage
    $env:WAYSTONE_NATIVE_CHECK=$oldNative
}
