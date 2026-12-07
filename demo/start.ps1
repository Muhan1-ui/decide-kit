param([string]$Mode)

$ErrorActionPreference = 'Stop'
$Port = if ($env:DECIDEKIT_PORT) { [int]$env:DECIDEKIT_PORT } else { 8317 }
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$Url = "http://127.0.0.1:$Port/"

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

function Test-OurApp([int]$Port) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2 -ErrorAction Stop
        return ($health.ok -is [bool] -and $health.ok)
    } catch {
        return $false
    }
}

function Initialize-Win32 {
    if ('DecideKitWin32' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class DecideKitWin32 {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int max);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int cmd);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();

    public sealed class WinInfo { public long Hwnd; public uint Pid; public string Title; }

    // EnumWindows 按 Z 序自上而下，所以结果里靠前的就是最近激活的窗口。
    public static WinInfo[] VisibleWindows(uint[] pids) {
        var wanted = new HashSet<uint>(pids);
        var list = new List<WinInfo>();
        EnumWindows(delegate(IntPtr h, IntPtr l) {
            if (!IsWindowVisible(h)) return true;
            uint pid;
            GetWindowThreadProcessId(h, out pid);
            if (!wanted.Contains(pid)) return true;
            var sb = new StringBuilder(512);
            GetWindowText(h, sb, 512);
            if (sb.Length > 0) list.Add(new WinInfo { Hwnd = (long)h, Pid = pid, Title = sb.ToString() });
            return true;
        }, IntPtr.Zero);
        return list.ToArray();
    }

    public static string ForegroundTitle() {
        var sb = new StringBuilder(512);
        GetWindowText(GetForegroundWindow(), sb, 512);
        return sb.ToString();
    }
}
'@
}

function Focus-Browser([int]$Port) {
    try {
        Initialize-Win32
        # 只按浏览器进程取窗口；Explorer 的「decide-kit - 文件资源管理器」标题也含 decide-kit，必须先排除。
        $procs = @(Get-Process -Name chrome, msedge, chromium, firefox, brave -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowHandle -ne 0 })
        $browserIds = @($procs | Select-Object -ExpandProperty Id)
        if ($browserIds.Count -eq 0) { throw 'no browser process with a window' }

        $wins = [DecideKitWin32]::VisibleWindows([uint32[]]$browserIds)
        # 用页面独有串「评测台」匹配（index.html 的标题），避免撞上 Explorer 的文件夹名。
        $target = $wins | Where-Object { $_.Title -match '评测台' } | Select-Object -First 1
        if (-not $target) {
            # 没有页面窗口时，按进程启动时间取最晚的浏览器窗口（刚被打开的）。
            $latest = $procs | Sort-Object StartTime -Descending | Select-Object -First 1
            $target = $wins | Where-Object { $latest -and $_.Pid -eq $latest.Id } | Select-Object -First 1
            if (-not $target) { $target = $wins | Select-Object -First 1 }
            if ($target) { Write-Host "[info] 未找到标题含「评测台」的窗口，改用最近打开的浏览器窗口：$($target.Title)" }
        }
        if (-not $target) { throw 'no top-level browser window' }

        $ok = $false
        for ($i = 0; $i -lt 3 -and -not $ok; $i++) {
            if ($i -gt 0) { Start-Sleep -Milliseconds 400 }
            [void][DecideKitWin32]::ShowWindow([IntPtr]$target.Hwnd, 9)  # SW_RESTORE
            $ok = [DecideKitWin32]::SetForegroundWindow([IntPtr]$target.Hwnd)
            [void][DecideKitWin32]::BringWindowToTop([IntPtr]$target.Hwnd)
        }
        if (-not $ok) {
            Write-Host "[warn] 浏览器未能切到前台，请点任务栏浏览器（标签已打开：$Url）" -ForegroundColor Yellow
        }
    } catch {
        Write-Host '[warn] 无法自动切换窗口，请点任务栏浏览器' -ForegroundColor Yellow
    }
}

function Get-ForegroundTitle {
    try {
        Initialize-Win32
        return [DecideKitWin32]::ForegroundTitle()
    } catch {
        return ''
    }
}

function Open-Browser([string]$Url) {
    try {
        # cmd 的 start 走 ShellExecute，才会把浏览器窗口带到前台；直接 Start-Process URL 常常只建标签。
        Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', 'start', '""', $Url -WindowStyle Hidden -ErrorAction Stop
    } catch {
        Write-Host "[warn] 无法自动打开浏览器，请手动访问 $Url" -ForegroundColor Yellow
        return
    }

    Write-Host "[info] 若浏览器未到前台，请点任务栏的 Chrome（标签页已打开：$Url）"
    Start-Sleep -Milliseconds 1500   # 给 Chrome 建标签的时间
    Focus-Browser $Port
    for ($i = 0; $i -lt 3; $i++) {
        Start-Sleep -Milliseconds 800
        if ((Get-ForegroundTitle) -match '评测台') { break }
        Focus-Browser $Port
    }
}

# 供测试单独调用一次聚焦逻辑（复用 Focus-Browser），不重复启动服务。
if ($Mode -eq 'focus') {
    Focus-Browser $Port
    exit 0
}

# 独立进程模式：轮询健康检查，服务起来后打开浏览器，然后自己退出。
if ($Mode -eq 'open-when-ready') {
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        if (Test-OurApp $Port) {
            Open-Browser $Url
            exit 0
        }
        Start-Sleep -Milliseconds 500
    }
    exit 1
}

Write-Host ''
Write-Host 'decide-kit demo' -ForegroundColor Cyan
Write-Host '----------------'

if (Test-Port 3425) {
    Write-Host '[ok]   model gateway 127.0.0.1:3425 reachable -> page uses LIVE mode (affects LIVE/REPLAY only, not browser launch).' -ForegroundColor Green
} else {
    Write-Host '[warn] model gateway 127.0.0.1:3425 not reachable -> page falls back to REPLAY mode (affects LIVE/REPLAY only, not browser launch).' -ForegroundColor Yellow
}

if (Test-OurApp $Port) {
    Write-Host "[ok] 服务已在 127.0.0.1:$Port 运行" -ForegroundColor Green
    Open-Browser $Url
    Write-Host "[info] 浏览器已打开：$Url"
    exit 0
}

if (Test-Port $Port) {
    Write-Host "[error] 端口 $Port 被其他程序占用（不是 decide-kit），请换端口：`$env:DECIDEKIT_PORT=8322" -ForegroundColor Red
    exit 1
}

Write-Host "[info] starting uvicorn on 127.0.0.1:$Port (Ctrl+C to stop) ..."
Start-Process -FilePath 'powershell.exe' -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass',
    '-File', ('"{0}"' -f $PSCommandPath), 'open-when-ready'
) -WindowStyle Hidden | Out-Null

# 前台跑服务；opener 是独立进程，父进程退出时不需要（也不应该）去杀它。
python -m uvicorn demo.server:app --host 127.0.0.1 --port $Port
