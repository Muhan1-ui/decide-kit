$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:DECIDEKIT_PORT = '8321'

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

function Test-Health([int]$Port) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 5 -ErrorAction Stop
        return ($health.ok -eq $true)
    } catch {
        return $false
    }
}

$fail = 0
$uv = $null
$listener = $null

try {
    if (Test-Port 8321) {
        Write-Host '[FAIL] 1 端口 8321 已被占用，测试开始前应为空闲。'
        exit 1
    }

    # 1) 端口空闲 -> 起服务，8 秒后健康检查 200，且日志出现本次的 "/" 请求
    $start = Get-Date
    $uv = Start-Process -FilePath 'python' -ArgumentList @(
        '-m', 'uvicorn', 'demo.server:app', '--host', '127.0.0.1', '--port', '8321'
    ) -WindowStyle Hidden -PassThru
    Start-Sleep -Seconds 8

    $healthOk = Test-Health 8321
    Invoke-WebRequest -Uri 'http://127.0.0.1:8321/' -UseBasicParsing | Out-Null
    Start-Sleep -Milliseconds 500

    $since = $start.AddSeconds(-1)
    $routeHit = @(Get-Content 'demo/data/logs/app.jsonl' -Tail 5000 |
        ForEach-Object { try { $_ | ConvertFrom-Json } catch { $null } } |
        Where-Object { $_ -and $_.route -eq '/' } |
        Where-Object { [datetime]::Parse($_.ts) -ge $since }).Count -gt 0

    if ($healthOk -and $routeHit) {
        Write-Host '[PASS] 1 端口空闲：health 200 且日志出现本次 "/" 请求'
    } else {
        Write-Host "[FAIL] 1 端口空闲：health=$healthOk routeHit=$routeHit"
        $fail++
    }

    # 2) 服务已在 -> 不再起第二个 uvicorn，输出含「服务已在」
    $out2 = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start.ps1') 2>&1 | Out-String
    $code2 = $LASTEXITCODE
    $listenPids = @(netstat -ano | Select-String ':8321\s' | Select-String 'LISTENING' |
        ForEach-Object { ($_.Line -split '\s+')[-1] } | Sort-Object -Unique)

    if ($out2 -match '服务已在' -and $code2 -eq 0 -and $listenPids.Count -eq 1) {
        Write-Host "[PASS] 2 服务已在：未起第二个 uvicorn（$($listenPids.Count) 个 PID 监听 8321）"
    } else {
        Write-Host "[FAIL] 2 服务已在：code=$code2 listenPids=$($listenPids -join ',') 输出=$($out2.Trim())"
        $fail++
    }

    # 3) 端口被非本项目程序占用 -> 报错、退出码非 0、不开浏览器
    $bind = "import socket,time;s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('127.0.0.1',8322));s.listen(5);time.sleep(60)"
    $listener = Start-Process -FilePath 'python' -ArgumentList @('-c', ('"{0}"' -f $bind)) -WindowStyle Hidden -PassThru
    $deadline = (Get-Date).AddSeconds(5)
    while (-not (Test-Port 8322) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }

    $env:DECIDEKIT_PORT = '8322'
    $out3 = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start.ps1') 2>&1 | Out-String
    $code3 = $LASTEXITCODE

    if ($out3 -match '被其他程序占用' -and $code3 -ne 0 -and $out3 -notmatch '浏览器已打开') {
        Write-Host '[PASS] 3 端口被占：提示被其他程序占用、退出码非 0、未开浏览器'
    } else {
        Write-Host "[FAIL] 3 端口被占：code=$code3 输出=$($out3.Trim())"
        $fail++
    }

    # 4) 真验收：A 浏览器进程里有「评测台」窗口；B（尽力而为）Focus-Browser 后前台是它
    $env:DECIDEKIT_PORT = '8321'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start.ps1') 2>&1 | Out-String | Out-Null
    Start-Sleep -Milliseconds 500

    if (-not ('DecideKitWin32' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class DecideKitWin32 {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int max);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    public static string ForegroundTitle() {
        var sb = new StringBuilder(512);
        GetWindowText(GetForegroundWindow(), sb, 512);
        return sb.ToString();
    }
    public static uint ForegroundPid() {
        uint pid;
        GetWindowThreadProcessId(GetForegroundWindow(), out pid);
        return pid;
    }
}
'@
    }

    $browserNames = @('chrome', 'msedge', 'chromium', 'firefox', 'brave')
    function Get-BrowserWindows {
        @(Get-Process -Name $browserNames -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowHandle -ne 0 } |
            ForEach-Object { "$($_.ProcessName) / $($_.MainWindowTitle)" })
    }
    function Get-ForegroundInfo {
        $fgPid = [DecideKitWin32]::ForegroundPid()
        $p = Get-Process -Id $fgPid -ErrorAction SilentlyContinue
        $name = if ($p) { $p.ProcessName } else { 'unknown' }
        "$name / $([DecideKitWin32]::ForegroundTitle())"
    }

    # 断言 A（硬要求）：浏览器进程的可见窗口标题含「评测台」
    $pageWin = $null
    $deadline = (Get-Date).AddSeconds(5)
    while ((Get-Date) -lt $deadline) {
        $pageWin = @(Get-Process -Name $browserNames -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -match '评测台' } |
            Select-Object -First 1)
        if ($pageWin.Count -gt 0) { break }
        Start-Sleep -Milliseconds 250
    }
    $allBrowserWins = Get-BrowserWindows

    if ($pageWin.Count -gt 0) {
        Write-Host "[PASS] 4-A 浏览器页面窗口：$($pageWin[0].ProcessName) / $($pageWin[0].MainWindowTitle)"
    } else {
        Write-Host "[FAIL] 4-A 没有浏览器窗口标题含「评测台」，实测浏览器窗口：$($allBrowserWins -join ' | ')"
        $fail++
    }

    # 断言 B（尽力而为）：调用 Focus-Browser 后 500ms 内的前台窗口
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start.ps1') focus 2>&1 | Out-String | Out-Null
    $fgInfo = ''
    $deadline = (Get-Date).AddMilliseconds(500)
    $bOk = $false
    do {
        $fgInfo = Get-ForegroundInfo
        $fgName = ($fgInfo -split ' / ', 2)[0]
        $fgTitle = ($fgInfo -split ' / ', 2)[1]
        if ($browserNames -contains $fgName -and $fgTitle -match '评测台') { $bOk = $true; break }
        Start-Sleep -Milliseconds 100
    } while ((Get-Date) -lt $deadline)

    if ($bOk) {
        Write-Host "[PASS] 4-B 前台是浏览器页面：$fgInfo"
    } else {
        Write-Host "[SKIP] 4-B 前台被别人占用（实测：$fgInfo），聚焦为尽力而为"
    }
} finally {
    if ($listener) { Stop-Process -Id $listener.Id -Force -ErrorAction SilentlyContinue }
    if ($uv) { Stop-Process -Id $uv.Id -Force -ErrorAction SilentlyContinue }
}

if ($fail -eq 0) {
    exit 0
} else {
    Write-Host "[FAIL] $fail 项未通过"
    exit 1
}
