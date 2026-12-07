# 一次性安装：建虚拟环境、装依赖、注册计划任务。
# 用法（PowerShell）：  cd F:\project\tools\x-watch ; powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "==> 项目目录: $root"

if (-not (Test-Path ".venv")) {
    Write-Host "==> 创建虚拟环境"
    python -m venv .venv
}

Write-Host "==> 安装依赖"
& ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& ".venv\Scripts\python.exe" -m pip install --quiet "twifork[impersonate]"

foreach ($d in @("data", "logs", ".state")) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
}

if (-not (Test-Path ".secrets\cookies.json")) {
    Write-Host "!! 还缺 .secrets\cookies.json（auth_token + ct0），采集会直接报错" -ForegroundColor Yellow
}
if (-not (Test-Path ".secrets\openai_key")) {
    Write-Host "!! 还缺 .secrets\openai_key，LLM 会禁用（站点没有中文摘要）" -ForegroundColor Yellow
}

Write-Host "==> 注册计划任务 x-watch（每 30 分钟）"
$runCmd = Join-Path $root "scripts\run.cmd"
schtasks /Create /TN "x-watch" /SC MINUTE /MO 30 /TR "`"$runCmd`"" /F | Out-Null
schtasks /Query /TN "x-watch" /FO LIST | Select-String "TaskName|Next Run|Status"

Write-Host ""
Write-Host "==> 先手动跑一轮看看：" -ForegroundColor Cyan
Write-Host "    .venv\Scripts\python.exe -m collector.main"
Write-Host ""
Write-Host "==> 然后建仓推送并开 Pages（只需一次）：" -ForegroundColor Cyan
Write-Host "    git init -b main"
Write-Host "    git add -A ; git commit -m `"init`""
Write-Host "    git remote add origin git@github.com:TianzeLuo/x-watch.git"
Write-Host "    git push -u origin main"
Write-Host "    # GitHub 仓库 Settings -> Pages -> Source: Deploy from a branch -> main / (root)"
