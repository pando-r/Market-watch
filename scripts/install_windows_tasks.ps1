# 在 Windows 上注册 3 个计划任务（幂等，可重复跑）。
# 用法（不用管理员，普通用户即可）：
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1
# 卸载：
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1 -Remove

param(
    [switch]$Remove,
    [string]$Config = "$PSScriptRoot\..\config.yaml"
)

$ErrorActionPreference = "Stop"

$tasks = @(
    @{ Name = "MarketWatch";          Args = "run";       Start = "09:25"; Repeat = 10; Duration = "0005:40" },
    @{ Name = "MarketWatchPremarket"; Args = "premarket"; Start = "09:05"; Repeat = 0;  Duration = "" },
    @{ Name = "MarketWatchSummary";   Args = "summary";   Start = "15:10"; Repeat = 0;  Duration = "" }
)

if ($Remove) {
    foreach ($t in $tasks) {
        schtasks.exe /delete /tn $t.Name /f 2>$null | Out-Null
        Write-Output ("removed  {0}" -f $t.Name)
    }
    exit 0
}

# pythonw.exe 不弹黑窗；找不到就退回 python.exe（会闪一下窗口）
#
# 注意不要用 Get-Command：Windows 自带的 App Execution Alias
# （...\WindowsApps\pythonw.exe）排在 PATH 前面，指向商店占位程序，
# 在计划任务里直接跑会静默失败。直接从能跑起来的 python 反推真实路径。
$pythonExe = $null
foreach ($candidate in @("python.exe", "py.exe")) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    try {
        $real = & $cmd.Source -c "import sys; print(sys.executable)" 2>$null
    } catch { continue }
    if ($real -and (Test-Path $real)) { $pythonExe = $real; break }
}
if (-not $pythonExe) {
    throw "找不到可用的 python，请先 .venv\Scripts\activate 或确认 PATH"
}

$python = Join-Path (Split-Path $pythonExe) "pythonw.exe"
if (-not (Test-Path $python)) { $python = $pythonExe }

# 确认这个解释器能 import 到 marketwatch（否则计划任务会在半夜静默失败）
& $pythonExe -c "import marketwatch" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "当前 python 里没有 marketwatch，请先 pip install -e ."
}
Write-Output ("python   {0}" -f $python)
Write-Output ("config   {0}" -f (Resolve-Path $Config))

foreach ($t in $tasks) {
    # -m marketwatch 需要包已安装（pip install -e .）
    $tr = '"{0}" -m marketwatch -c "{1}" {2}' -f $python, (Resolve-Path $Config), $t.Args
    $params = @(
        "/create", "/f", "/tn", $t.Name, "/tr", $tr,
        "/sc", "weekly", "/d", "MON,TUE,WED,THU,FRI", "/st", $t.Start
    )
    if ($t.Repeat -gt 0) {
        $params += @("/ri", "$($t.Repeat)", "/du", $t.Duration)
    }
    schtasks.exe @params | Out-Null

    # 笔记本用电时也要跑，否则出差/断电场景直接静默失效
    $task = Get-ScheduledTask -TaskName $t.Name -ErrorAction SilentlyContinue
    if ($task) {
        $task.Settings.DisallowStartIfOnBatteries = $false
        $task.Settings.StopIfGoingOnBatteries = $false
        $task.Settings.ExecutionTimeLimit = "PT10M"
        $task.Settings.StartWhenAvailable = $true
        Set-ScheduledTask -TaskName $t.Name -Settings $task.Settings | Out-Null
        Write-Output ("OK       {0}  start={1} repeat={2}min" -f $t.Name, $t.Start, $t.Repeat)
    } else {
        Write-Output ("FAIL     {0}" -f $t.Name)
    }
}

Write-Output ""
Get-ScheduledTask -TaskName "MarketWatch*" |
    Select-Object TaskName, State,
        @{ n = 'NextRun'; e = { (Get-ScheduledTaskInfo -TaskName $_.TaskName).NextRunTime } } |
    Format-Table -AutoSize
