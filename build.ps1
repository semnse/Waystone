param([string]$Python="",
      [string]$OutRoot="",
      [switch]$NativeCheck)
$ErrorActionPreference="Stop"
$localData = [Environment]::GetFolderPath("LocalApplicationData")
if (!$Python) {
    $managed = Join-Path $localData "Waystone\build-env\Scripts\python.exe"
    $Python = if (Test-Path -LiteralPath $managed -PathType Leaf) { $managed } else { "python" }
}
if (!$OutRoot) { $OutRoot = Join-Path $localData "Waystone\builds" }
$OutRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutRoot)

# Keep local data out of the repository. Never acquire it from a build command.
$localOnly = @("nodes.json.gz", "catalog.json.gz", "affix_ru.json.gz")
$included = @("mod_manifest.json", "campaign.json", "GolosText.ttf")
$missing = @($localOnly | Where-Object {
    !(Test-Path -LiteralPath (Join-Path $PSScriptRoot $_) -PathType Leaf)
})
if ($missing.Count) {
    throw ("Missing local data: " + ($missing -join ", ") +
        ". Run 'python prepare_data.py' from the project directory, then retry this build.")
}
$Python = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$dataArgs = @()
foreach ($name in ($localOnly + $included)) {
    $file = Get-Item -LiteralPath (Join-Path $PSScriptRoot $name)
    if ($file.PSIsContainer -or !$file.Length -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Invalid build input: $name"
    }
    $dataArgs += @("--add-data", ($file.FullName + ":."))
}
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONIOENCODING="utf-8"
if ($NativeCheck) { $env:WAYSTONE_NATIVE_CHECK="1" }
$stage=Join-Path $OutRoot (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Path $stage | Out-Null
& $Python -m unittest discover -s tests -v 2>&1 | Tee-Object -FilePath "$stage\tests.txt"
if ($LASTEXITCODE -ne 0) {throw "Tests failed"}
if (Select-String -LiteralPath "$stage\tests.txt" -SimpleMatch 'Traceback (most recent call last)' -Quiet) { throw "Unhandled exception in Windows callback. Review tests.txt." }
& $Python waystone.py --preview --fixture "$stage\preview"
if ($LASTEXITCODE -ne 0 -or !(Test-Path "$stage\preview\Waystone.ico")) {throw "UI rehearsal failed"}
& $Python -m PyInstaller --log-level WARN --windowed --onedir --name Waystone --icon "$stage\preview\Waystone.ico" @dataArgs --exclude-module tkinter --exclude-module unittest --workpath "$stage\work" --distpath "$stage\dist" --specpath $stage "$PSScriptRoot\waystone.py"
if ($LASTEXITCODE -ne 0) {throw "Packaging failed"}
$dist = Join-Path $stage "dist\Waystone"
$companion = Join-Path $dist "PoB2"
New-Item -ItemType Directory -Path $companion | Out-Null
foreach ($name in @("AutoSnapshot.lua", "README.md")) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "distribution\PoB2\$name") -Destination $companion
}
foreach ($name in ($localOnly + $included)) {
    $original = Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $name) -Algorithm SHA256
    $packed = Get-FileHash -LiteralPath (Join-Path $dist "_internal\$name") -Algorithm SHA256
    if ($original.Hash -ne $packed.Hash) { throw "Changed build input: $name" }
}
$exe=Join-Path $stage "dist\Waystone\Waystone.exe"
$test=Start-Process -FilePath $exe -ArgumentList ('--self-test --fixture "' + $stage + '\test"') -WindowStyle Hidden -PassThru -Wait
if ($test.ExitCode -ne 0 -or !(Test-Path -LiteralPath "$stage\test\result.json")) {throw ("EXE test failed " + $test.ExitCode)}
$check=Get-Content "$stage\test\result.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$before=Get-Content "$stage\preview\result.json" -Raw -Encoding UTF8
$after=Get-Content "$stage\test\result.json" -Raw -Encoding UTF8
if (!$check.verified -or $check.alerts.Count -or $before -ne $after) {throw "Review the output in $stage"}
$friends=Start-Process -FilePath $exe -ArgumentList ('--friends-test "' + $stage + '\friends"') -WindowStyle Hidden -PassThru -Wait
if ($friends.ExitCode -ne 0 -or !(Test-Path -LiteralPath "$stage\friends\friends.json")) {throw "Clean guide profile check failed"}
$fresh = Get-Content -LiteralPath "$stage\friends\friends.json" -Raw -Encoding UTF8 | ConvertFrom-Json
if ($fresh.verified -ne $true) { throw "Fresh profile verification failed" }
# Only files from this verified onedir build can be included by package_windows.py.
$hashes = [ordered]@{}
Get-ChildItem -LiteralPath $dist -Recurse -File -Force | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($dist.Length + 1).Replace("\", "/")
    $hashes[$relative] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
}
$hashes | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath "$stage\verified-files.json" -Encoding UTF8
Get-FileHash -LiteralPath $exe -Algorithm SHA256 | Format-List
Write-Output "Verified $exe"

