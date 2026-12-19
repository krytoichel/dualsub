param([string]$BaseUrl = 'http://localhost:8000')
$ErrorActionPreference = 'Stop'
try {
    $health = Invoke-RestMethod "$BaseUrl/health" -TimeoutSec 10
    if ($health.status -ne 'ok' -or $health.service -ne 'DualSub') { throw 'Unexpected health response' }
    $ready = Invoke-RestMethod "$BaseUrl/ready" -TimeoutSec 10
    if ($ready.database -ne 'ok') { throw 'Database is not ready' }
    Write-Host 'DualSub and PostgreSQL are ready.'
} catch {
    Write-Error "DualSub check failed: $_"
    exit 1
}
