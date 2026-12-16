# Installs the Windows apps whose installers may need administrator rights. Run it in an administrator PowerShell.
# An app can be pinned as id@version: releases under a day old are never taken.
# It accepts the licence terms of every app it installs. Apps that are already installed are left as they are.
param([string[]]$Apps = @(
    'Microsoft.SQLServerManagementStudio.22', 'PostgreSQL.pgAdmin', 'Oracle.MySQLWorkbench', 'PremiumSoft.NavicatPremiumLite',
    'TablePlus.TablePlus', 'RedisInsight.RedisInsight', 'AddLayer.DBine', 't8y2.DBX@0.6.81'))

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host 'Please run this in an administrator PowerShell.' -ForegroundColor Red; exit 1 }

function Test-Installed($id) { winget list --id $id -e --accept-source-agreements --disable-interactivity | Out-Null; $LASTEXITCODE -eq 0 }

$results = foreach ($app in $Apps) {
    $id, $version = $app -split '@'; $pin = if ($version) { @('--version', $version) } else { @() }
    if (Test-Installed $id) { [pscustomobject]@{ App = $id; Result = 'already installed' }; continue }
    Write-Host "`n=== $id" -ForegroundColor Cyan
    winget install --id $id -e @pin --silent --accept-package-agreements --accept-source-agreements | Out-Host
    $code = $LASTEXITCODE
    [pscustomobject]@{ App = $id; Result = if (Test-Installed $id) { 'installed' } else { 'FAILED, exit code 0x{0:X8}' -f $code } }
}
Write-Host "`nDone. Do not restart Windows, even if an installer suggests it." -ForegroundColor Green
$results | Format-Table -AutoSize
