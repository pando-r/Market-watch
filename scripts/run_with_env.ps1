param(
    [string]$Cmd = "run",
    [string]$ArgsLine = ""
)

# 从用户注册表取持久环境变量，再跑 marketwatch。
# 计划任务本身也能拿到这些变量，这个脚本用于交互式复现/回放。
$env:MW_SMTP_PASSWORD = [Environment]::GetEnvironmentVariable('MW_SMTP_PASSWORD', 'User')
if (-not $env:MW_SMTP_PASSWORD) {
    Write-Output "FAIL: 用户环境变量 MW_SMTP_PASSWORD 未设置"
    exit 1
}

Set-Location $PSScriptRoot\..

# 用 Invoke-Expression 是为了支持带空格的参数（--at "2026-11-30 10:30"）
$line = "python -X utf8 -m marketwatch $Cmd -c config.yaml $ArgsLine"
Write-Output "> $line"
Invoke-Expression $line
exit $LASTEXITCODE
