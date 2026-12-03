$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect('127.0.0.1', $Port)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

Write-Host ''
Write-Host 'decide-kit demo' -ForegroundColor Cyan
Write-Host '----------------'

if (Test-Port 3425) {
    Write-Host '[ok]   model gateway 127.0.0.1:3425 reachable -> page uses LIVE mode.' -ForegroundColor Green
} else {
    Write-Host '[warn] model gateway 127.0.0.1:3425 not reachable -> page falls back to REPLAY mode.' -ForegroundColor Yellow
}

if (Test-Port 8000) {
    Write-Host '[info] 127.0.0.1:8000 is already serving; opening browser only.'
    Start-Process 'http://127.0.0.1:8000/'
    exit 0
}

$openJob = Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process 'http://127.0.0.1:8000/'
}

Write-Host '[info] starting uvicorn on 127.0.0.1:8000 (Ctrl+C to stop) ...'
try {
    python -m uvicorn demo.server:app --host 127.0.0.1 --port 8000
} finally {
    Stop-Job $openJob -ErrorAction SilentlyContinue
    Remove-Job $openJob -Force -ErrorAction SilentlyContinue
}
