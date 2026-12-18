param(
    [switch]$Reload,
    [int]$Port = 8010,
    [string]$HostAddr = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
    Write-Host "[魔方幻影] 未找到 .venv，使用系统 Python。" -ForegroundColor Yellow
}

$env:PYTHONPATH = $Root
$env:PHANTOM_PORT = "$Port"

Write-Host "[魔方幻影] http://${HostAddr}:${Port}" -ForegroundColor Cyan
$Arguments = @("-m", "uvicorn", "app.main:app", "--host", $HostAddr, "--port", "$Port")
if ($Reload) { $Arguments += "--reload" }
& $Python @Arguments
