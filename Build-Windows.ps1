# Build Foliomark for Windows x64, in a clean isolated environment.
# Use .\Build-Windows.ps1 -Python python.exe -TesseractDir "C:\Program Files\Tesseract-OCR"
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$TesseractDir = "",
    [switch]$WithoutOcr,
    [switch]$SkipGuiTest
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw "A Windows x64 build host is required. Use the included GitHub Actions workflow."
}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe exited with code $LASTEXITCODE" }
}
$Venv = Join-Path $PSScriptRoot ".build-venv"
if ($Python) {
    Invoke-Checked $Python @("-m", "venv", "--clear", $Venv)
} else {
    Invoke-Checked "py.exe" @("-3.13", "-m", "venv", "--clear", $Venv)
}
$BuildPython = Join-Path $Venv "Scripts\python.exe"
Invoke-Checked $BuildPython @("-c", "import sys,struct; assert (3,11)<=sys.version_info[:2]<=(3,14) and struct.calcsize('P')==8, 'Use Python 3.11-3.14 x64'")
Invoke-Checked $BuildPython @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked $BuildPython @("-m", "pip", "install", "--only-binary=:all:", "-r", "requirements-build.txt")
Invoke-Checked $BuildPython @("-m", "pip", "check")
Invoke-Checked $BuildPython @("-c", "from alternate_engine import markdown_function; assert callable(markdown_function())")
Write-Host "Running source regression tests..."
Get-ChildItem -LiteralPath $PSScriptRoot -Filter "test_*.py" -File | Sort-Object Name | ForEach-Object {
    Invoke-Checked $BuildPython @($_.FullName)
}
$Base = Join-Path $PSScriptRoot "build-output"
$Dist = Join-Path $Base "dist"
$Work = Join-Path $Base "work"
$Release = Join-Path $Base "release"
New-Item -ItemType Directory -Force -Path $Base,$Release | Out-Null
Invoke-Checked $BuildPython @("-m", "PyInstaller", "--clean", "--noconfirm", "--distpath", $Dist, "--workpath", $Work, "Foliomark.spec")
$Bundle = Join-Path $Dist "Foliomark"
$Worker = Join-Path $Bundle "FoliomarkWorker.exe"
$Gui = Join-Path $Bundle "Foliomark.exe"
if (!(Test-Path $Gui) -or !(Test-Path $Worker) -or !(Test-Path (Join-Path $Bundle "_internal"))) {
    throw "Incomplete PyInstaller distribution."
}
if (!$WithoutOcr) {
    if (!$TesseractDir) {
        $candidates = @(
            (Join-Path $env:ProgramFiles "Tesseract-OCR"),
            (Join-Path $env:LOCALAPPDATA "Programs\Tesseract-OCR")
        )
        $command = Get-Command tesseract.exe -ErrorAction SilentlyContinue
        if ($command) { $candidates += (Split-Path $command.Source -Parent) }
        $TesseractDir = $candidates | Where-Object { Test-Path (Join-Path $_ "tesseract.exe") } | Select-Object -First 1
    }
    if (!$TesseractDir -or !(Test-Path (Join-Path $TesseractDir "tesseract.exe"))) {
        throw "Tesseract not found on build host. Install it, specify -TesseractDir, or build explicitly without OCR using -WithoutOcr."
    }
    $TesseractDir = (Resolve-Path $TesseractDir).Path
    $Ocr = Join-Path $Bundle "Tesseract-OCR"
    $Data = Join-Path $Ocr "tessdata"
    New-Item -ItemType Directory -Force -Path $Ocr,$Data | Out-Null
    Copy-Item -LiteralPath (Join-Path $TesseractDir "tesseract.exe") -Destination $Ocr
    Get-ChildItem -LiteralPath $TesseractDir -Filter "*.dll" -File | Copy-Item -Destination $Ocr
    # Preserve upstream license notices and data configuration files.
    Get-ChildItem -LiteralPath $TesseractDir -File |
        Where-Object { $_.Name -match '^(license|copying|notice|readme)' } | Copy-Item -Destination $Ocr
    foreach ($folder in @("configs","tessconfigs")) {
        $from = Join-Path $TesseractDir ("tessdata\" + $folder)
        if (Test-Path $from) { Copy-Item -LiteralPath $from -Destination $Data -Recurse -Force }
    }
    # Pinned, official compact models; build-time network only. Runtime is local.
    $Models = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"
    foreach ($lang in @("eng","por","spa","fra","deu","ita","lat","osd")) {
        $name = "$lang.traineddata"
        $target = Join-Path $Data $name
        Invoke-WebRequest -Uri "$Models/$name" -OutFile $target
        if ((Get-Item $target).Length -lt 10000) { throw "Invalid model $name" }
    }
    if (!(Test-Path (Join-Path $Data "configs\tsv"))) {
        New-Item -ItemType Directory -Force -Path (Join-Path $Data "configs") | Out-Null
        Invoke-WebRequest -Uri "$Models/configs/tsv" -OutFile (Join-Path $Data "configs\tsv")
    }
    Invoke-WebRequest -Uri "$Models/LICENSE" -OutFile (Join-Path $Data "LICENSE.txt")
    $env:TESSDATA_PREFIX = $Data
    Invoke-Checked (Join-Path $Ocr "tesseract.exe") @("--list-langs")
}
Copy-Item -LiteralPath "PORTABLE-README.txt","THIRD-PARTY-NOTICES.md","RELEASE-NOTES-v5.9.md" -Destination $Bundle
Invoke-Checked $BuildPython @("collect_notices.py", (Join-Path $Bundle "licenses"))
& $BuildPython -m pip freeze | Out-File (Join-Path $Bundle "build-dependencies.txt") -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "Could not record dependency versions." }
# Do not accidentally test a Python/Tesseract executable on the host PATH.
$OldPath = $env:Path
$OldData = $env:TESSDATA_PREFIX
$Report = Join-Path $Base "windows-selftest.json"
$GuiReport = Join-Path $Base "windows-gui-selftest.json"
Remove-Item $Report,$GuiReport -ErrorAction SilentlyContinue
try {
    $env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
    Remove-Item Env:TESSDATA_PREFIX -ErrorAction SilentlyContinue
    $testArgs = @("--selftest","--report",$Report)
    if (!$WithoutOcr) { $testArgs += "--require-ocr" }
    Invoke-Checked $Worker $testArgs
    $data = Get-Content -LiteralPath $Report -Raw | ConvertFrom-Json
    if (!$data.passed -or !$data.frozen) { throw "Frozen self-test did not pass." }
    if (!$SkipGuiTest) {
        $arg = '--gui-selftest "' + $GuiReport + '"'
        $proc = Start-Process -FilePath $Gui -ArgumentList $arg -PassThru
        if (!$proc.WaitForExit(60000)) {
            $proc.Kill()
            throw "GUI self-test timed out."
        }
        if ($proc.ExitCode -ne 0 -or !(Test-Path $GuiReport)) { throw "GUI self-test failed." }
        $g = Get-Content -LiteralPath $GuiReport -Raw | ConvertFrom-Json
        if (!$g.passed -or !$g.drag_and_drop) { throw "GUI or drag-and-drop self-test failed." }
    }
} finally {
    $env:Path = $OldPath
    if ($null -eq $OldData) { Remove-Item Env:TESSDATA_PREFIX -ErrorAction SilentlyContinue }
    else { $env:TESSDATA_PREFIX = $OldData }
}
Copy-Item -LiteralPath $Report -Destination $Bundle
if (Test-Path $GuiReport) { Copy-Item -LiteralPath $GuiReport -Destination $Bundle }
$Suffix = if ($WithoutOcr) {"-NoOCR"} else {""}
$Stem = "Foliomark-v5.9-Windows-x64-Portable$Suffix"
$ZipBase = Join-Path $Release $Stem
Invoke-Checked $BuildPython @("-c", "import shutil,sys; shutil.make_archive(sys.argv[1],'zip',root_dir=sys.argv[2],base_dir='Foliomark')", $ZipBase, $Dist)
$Zip = "$ZipBase.zip"
$Hash = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
"$Hash  $Stem.zip" | Set-Content -LiteralPath "$Zip.sha256" -Encoding ASCII
Write-Host "Validated Windows portable ZIP: $Zip"
Write-Host ("ZIP size: {0:N1} MB" -f ((Get-Item $Zip).Length / 1MB))
