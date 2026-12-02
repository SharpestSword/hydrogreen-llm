param(
    [Parameter(Mandatory = $true)][string]$Url,
    [int]$IntervalSeconds = 90
)

# 免费隧道在长时间无流量时会被服务端断开（tunnel activity timeout）。
# 本脚本定期访问 /api/health，保持隧道活跃；电脑睡眠/关机后仍需重新发布。
while ($true) {
    try {
        Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 20 | Out-Null
    } catch {
        # 隧道已断开时不做处理，避免自动重连导致地址变化
    }
    Start-Sleep -Seconds $IntervalSeconds
}
