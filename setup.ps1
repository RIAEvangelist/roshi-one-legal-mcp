$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Write-Host "Setting up Roshi's One Legal MCP..." -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $Root ".venv"))) {
    python -m venv (Join-Path $Root ".venv")
}
$Py = Join-Path $Root ".venv\Scripts\python.exe"
& $Py -m pip install --upgrade pip
& $Py -m pip install -e $Root
Write-Host "Roshi's One Legal MCP installed! Checking One Legal account setup..." -ForegroundColor Green
& $Py -m one_legal_mcp.cli ensure-setup
Write-Host "Ready! Run: .\onelegal-tool.ps1 doctor" -ForegroundColor Green
