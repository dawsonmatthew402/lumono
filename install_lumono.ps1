param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\Lumono"),
    [switch]$AddToPath,
    [switch]$ForceAssociation,
    [switch]$SkipAssociation,
    [switch]$IncludeExamples,
    [switch]$Verify
)

$ErrorActionPreference = "Stop"
$SourceDir = $PSScriptRoot

function Fail([string]$Message) {
    Write-Error "install error: $Message"
    exit 1
}

function Get-Sha256Hex([string]$LiteralPath) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($LiteralPath)
    try {
        $bytes = $sha.ComputeHash($stream)
        return ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
}

function Resolve-ContainedPath([string]$RootFull, [string]$Rel) {
    if ([string]::IsNullOrWhiteSpace($Rel)) { return $null }
    if ($Rel.Contains([char]0) -or $Rel.Contains(':')) { return $null }
    if ([System.IO.Path]::IsPathRooted($Rel)) { return $null }
    $rootWithSep = $RootFull.TrimEnd([char]'\') + '\'
    try {
        $candidate = Join-Path $RootFull $Rel -ErrorAction Stop
        $full = [System.IO.Path]::GetFullPath($candidate)
    } catch {
        return $null
    }
    if (-not $full.StartsWith($rootWithSep, [System.StringComparison]::OrdinalIgnoreCase)) { return $null }
    return $full
}

if ($Verify) {
    $InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
    $manifestPath = Join-Path $InstallDir "install_manifest.json"
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        Write-Error "verify error: install_manifest.json not found in $InstallDir"
        exit 1
    }
    try {
        $verifyManifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    } catch {
        Write-Error "verify error: invalid install_manifest.json in $InstallDir"
        exit 1
    }
    if ($null -eq $verifyManifest.files_sha256) {
        Write-Error "verify error: install_manifest.json has no file checksums"
        exit 1
    }
    $verifyProps = @($verifyManifest.files_sha256.PSObject.Properties)
    if ($verifyProps.Count -eq 0) {
        Write-Error "verify error: install_manifest.json has no file checksum entries"
        exit 1
    }
    $verifyBad = 0
    $verifyCount = 0
    foreach ($prop in $verifyProps) {
        $rel = [string]$prop.Name
        $expected = [string]$prop.Value
        $full = Resolve-ContainedPath $InstallDir $rel
        if ($null -eq $full) {
            Write-Host "UNSAFE $rel"
            $verifyBad += 1
            continue
        }
        if ($expected -notmatch '^[0-9a-fA-F]{64}$') {
            Write-Host "BADHASH $rel"
            $verifyBad += 1
            continue
        }
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            Write-Host "MISSING $rel"
            $verifyBad += 1
            continue
        }
        try {
            $actual = Get-Sha256Hex $full
        } catch {
            Write-Host "MISSING $rel"
            $verifyBad += 1
            continue
        }
        if ($actual -ne $expected.ToLowerInvariant()) {
            Write-Host "MISMATCH $rel"
            $verifyBad += 1
        } else {
            $verifyCount += 1
        }
    }
    if ($verifyBad -gt 0) {
        Write-Error "verify error: $verifyBad file(s) failed verification"
        exit 1
    }
    Write-Host "Verified $verifyCount file(s) in $InstallDir"
    exit 0
}

if (-not (Test-Path -LiteralPath (Join-Path $SourceDir "lumoc.exe"))) {
    Fail "lumoc.exe not found next to the installer script"
}
if (-not (Test-Path -LiteralPath (Join-Path $SourceDir "runtime.lum"))) {
    Fail "runtime.lum not found next to the installer script"
}

$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$sourceFull = [System.IO.Path]::GetFullPath($SourceDir)
if ($InstallDir -eq $sourceFull) {
    Fail "install directory must differ from the source directory"
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

$files = @(
    "lumoc.exe",
    "lumono_self.exe",
    "runtime.lum",
    "lumono.cmd",
    "lumono_open.cmd",
    "lumono_interp.py",
    "lumono_self.lum",
    "lumono_build.py",
    "lumono_diag.py",
    "lumono_fmt.py",
    "uninstall_lumono.ps1"
)
$dirs = @("lib")
if ($IncludeExamples) {
    $dirs += @("examples", "templates")
}

$installedFiles = @()
foreach ($name in $files) {
    $src = Join-Path $SourceDir $name
    if (-not (Test-Path -LiteralPath $src)) {
        Fail "required install file missing: $name"
    }
    Copy-Item -LiteralPath $src -Destination (Join-Path $InstallDir $name) -Force
    $installedFiles += $name
}
foreach ($dir in $dirs) {
    $src = Join-Path $SourceDir $dir
    if (-not (Test-Path -LiteralPath $src)) { Fail "required install directory missing: $dir" }
    $dst = Join-Path $InstallDir $dir
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
    Get-ChildItem -LiteralPath $dst -Recurse -File | ForEach-Object {
        $installedFiles += $_.FullName.Substring($InstallDir.Length + 1).Replace("\", "/")
    }
}

$addedToPath = $false
if ($AddToPath) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($null -eq $userPath) { $userPath = "" }
    $parts = $userPath.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries)
    if ($parts -notcontains $InstallDir) {
        $newPath = if ($userPath -eq "") { $InstallDir } else { "$userPath;$InstallDir" }
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        $addedToPath = $true
    }
}

$associationRegistered = $false
if (-not $SkipAssociation) {
    $lumKey = "HKCU:\Software\Classes\.lum"
    $existing = $null
    if (Test-Path -LiteralPath $lumKey) {
        $existing = (Get-ItemProperty -LiteralPath $lumKey -ErrorAction SilentlyContinue).'(default)'
    }
    if ($existing -and $existing -ne "LumonoSource" -and -not $ForceAssociation) {
        Fail "existing .lum association is '$existing'; pass -ForceAssociation to replace it"
    }
    $launcher = Join-Path $InstallDir "lumono_open.cmd"
    New-Item -Path $lumKey -Force | Out-Null
    Set-Item -Path $lumKey -Value "LumonoSource"
    $prog = "HKCU:\Software\Classes\LumonoSource"
    New-Item -Path $prog -Force | Out-Null
    Set-Item -Path $prog -Value "Lumono source file"
    $cmdKey = Join-Path $prog "shell\open\command"
    New-Item -Path $cmdKey -Force | Out-Null
    Set-Item -Path $cmdKey -Value ('"' + $launcher + '" "%1"')
    $associationRegistered = $true
    $ie = Join-Path $env:SystemRoot "System32\ie4uinit.exe"
    if (Test-Path -LiteralPath $ie) {
        Start-Process -FilePath $ie -ArgumentList "-show" -WindowStyle Hidden -Wait
    }
}

$oldManifestPath = Join-Path $InstallDir "install_manifest.json"
if (Test-Path -LiteralPath $oldManifestPath) {
    try {
        $oldManifest = Get-Content -LiteralPath $oldManifestPath -Raw | ConvertFrom-Json
        $newFiles = @{}
        foreach ($rel in $installedFiles) { $newFiles[$rel] = $true }
        foreach ($rel in $oldManifest.files) {
            $relStr = [string]$rel
            if (-not $newFiles.ContainsKey($relStr)) {
                $full = Resolve-ContainedPath $InstallDir $relStr
                if ($null -ne $full -and (Test-Path -LiteralPath $full -PathType Leaf)) {
                    Remove-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
                }
            }
        }
        Get-ChildItem -LiteralPath $InstallDir -Recurse -Directory | Sort-Object FullName -Descending | ForEach-Object {
            if (-not (Get-ChildItem -LiteralPath $_.FullName -Force)) {
                Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        # A malformed old manifest must not block installing a working copy.
    }
}

$checksums = [ordered]@{}
foreach ($rel in ($installedFiles | Sort-Object -Unique)) {
    $full = Join-Path $InstallDir $rel
    $checksums[$rel] = Get-Sha256Hex $full
}

$manifest = [ordered]@{
    install_version = 2
    install_dir = $InstallDir
    version = "working-tree"
    files = ($installedFiles | Sort-Object -Unique)
    files_sha256 = $checksums
    added_to_path = $addedToPath
    association_registered = $associationRegistered
    included_examples = [bool]$IncludeExamples
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $InstallDir "install_manifest.json") -Encoding utf8

Write-Host "Installed Lumono to $InstallDir"
Write-Host "Manifest: $(Join-Path $InstallDir 'install_manifest.json')"
if (-not $SkipAssociation) { Write-Host "Registered .lum -> LumonoSource" }
if ($AddToPath) { Write-Host "PATH updated for the current user" }
exit 0
