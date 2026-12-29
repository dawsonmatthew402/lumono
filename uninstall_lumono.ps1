param(
    [string]$InstallDir = $PSScriptRoot
)

$ErrorActionPreference = "Stop"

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

$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$manifestPath = Join-Path $InstallDir "install_manifest.json"
if (-not (Test-Path -LiteralPath $manifestPath)) {
    Write-Error "uninstall error: install_manifest.json not found in $InstallDir"
    exit 1
}
try {
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json -ErrorAction Stop
} catch {
    Write-Error "uninstall error: invalid install_manifest.json in $InstallDir"
    exit 1
}

if ($manifest.association_registered) {
    $lumKey = "HKCU:\Software\Classes\.lum"
    $existing = $null
    if (Test-Path -LiteralPath $lumKey) {
        $existing = (Get-ItemProperty -LiteralPath $lumKey -ErrorAction SilentlyContinue).'(default)'
    }
    if ($existing -eq "LumonoSource") {
        $cmdKey = "HKCU:\Software\Classes\LumonoSource\shell\open\command"
        $lums = $null
        if (Test-Path -LiteralPath $cmdKey) {
            $lums = (Get-ItemProperty -LiteralPath $cmdKey -ErrorAction SilentlyContinue).'(default)'
        }
        if ($null -eq $lums -or $lums -like "*$InstallDir*") {
            Remove-Item -LiteralPath "HKCU:\Software\Classes\.lum" -Force -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath "HKCU:\Software\Classes\LumonoSource" -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($manifest.added_to_path) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath) {
        $parts = $userPath.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries) | Where-Object { $_ -ne $InstallDir }
        [Environment]::SetEnvironmentVariable("Path", ($parts -join ";"), "User")
    }
}

foreach ($rel in $manifest.files) {
    $relStr = [string]$rel
    $full = Resolve-ContainedPath $InstallDir $relStr
    if ($null -ne $full -and (Test-Path -LiteralPath $full -PathType Leaf)) {
        Remove-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
    }
}

# Remove empty directories below the install root, but never unknown user files.
Get-ChildItem -LiteralPath $InstallDir -Recurse -Directory | Sort-Object FullName -Descending | ForEach-Object {
    if (-not (Get-ChildItem -LiteralPath $_.FullName -Force | Where-Object { $_.Name -ne "uninstall_lumono.ps1" })) {
        Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
    }
}
$remaining = Get-ChildItem -LiteralPath $InstallDir -Force | Where-Object { $_.Name -ne "uninstall_lumono.ps1" -and $_.Name -ne "install_manifest.json" }
if ($remaining.Count -eq 0) {
    Remove-Item -LiteralPath (Join-Path $InstallDir "install_manifest.json") -Force -ErrorAction SilentlyContinue
    Write-Host "Removed Lumono files from $InstallDir"
    if (@(Get-ChildItem -LiteralPath $InstallDir -Force).Count -eq 0) {
        Remove-Item -LiteralPath $InstallDir -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "Removed installed files; other files remain in $InstallDir"
}
exit 0
