param(
    [Parameter(Mandatory = $true)]
    [string[]]$Targets,
    [string]$Subject = "CN=Lumono Local Code Signing",
    [string]$Thumbprint = "",
    [switch]$TrustLocal
)

$ErrorActionPreference = 'Stop'

if ($Thumbprint) {
    $cert = Get-Item "Cert:\CurrentUser\My\$Thumbprint" -ErrorAction Stop
} else {
    $cert = Get-ChildItem Cert:\CurrentUser\My |
        Where-Object { $_.Subject -eq $Subject -and $_.HasPrivateKey } |
        Sort-Object NotAfter -Descending |
        Select-Object -First 1
    if (-not $cert) {
        $cert = New-SelfSignedCertificate `
            -Type CodeSigningCert `
            -Subject $Subject `
            -CertStoreLocation Cert:\CurrentUser\My `
            -KeyUsage DigitalSignature `
            -KeyExportPolicy Exportable `
            -NotAfter (Get-Date).AddYears(2)
    }
}

if (-not $cert.HasPrivateKey) {
    throw "The selected certificate has no private key: $($cert.Subject)"
}

if ($TrustLocal) {
    $cer = Join-Path $env:TEMP ("lumono-code-sign-" + $cert.Thumbprint + ".cer")
    Export-Certificate -Cert $cert -FilePath $cer -Force | Out-Null
    try {
        Import-Certificate -FilePath $cer -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
        Import-Certificate -FilePath $cer -CertStoreLocation Cert:\CurrentUser\TrustedPublisher | Out-Null
    } finally {
        Remove-Item $cer -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "Using certificate: $($cert.Subject) [$($cert.Thumbprint)]"
foreach ($target in $Targets) {
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        throw "Target file not found: $target"
    }
    Set-AuthenticodeSignature -FilePath $target -Certificate $cert -ErrorAction Stop | Out-Null
    $sig = Get-AuthenticodeSignature -FilePath $target
    Write-Host ("Signed: {0}  status={1}  signer={2}" -f $target, $sig.Status, $sig.SignerCertificate.Subject)
}

Write-Host ""
Write-Host "Note: this is a self-signed local development certificate."
Write-Host "Other machines will not trust it unless the certificate is trusted there."
Write-Host "For public distribution use a real code-signing certificate and submit false positives to Microsoft."
