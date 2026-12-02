param(
    [string]$UrlFile = "H:\GreenComputingPower\.work\public_url.txt"
)

# Runs every 4 minutes from Task Scheduler and hits /api/health,
# so the free tunnel does not close itself after being idle.
try {
    if (-not (Test-Path $UrlFile)) { exit 0 }
    $url = (Get-Content $UrlFile -Raw).Trim()
    if (-not $url) { exit 0 }
    Invoke-WebRequest -Uri ($url + "/api/health") -UseBasicParsing -TimeoutSec 20 | Out-Null
} catch {
}
exit 0
