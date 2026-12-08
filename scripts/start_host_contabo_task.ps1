$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtimePath = Join-Path $projectRoot '.runtime'
New-Item -ItemType Directory -Path $runtimePath -Force | Out-Null
$env:ACCESSIBLE_AI_TOKEN = [Environment]::GetEnvironmentVariable('ACCESSIBLE_AI_TOKEN', 'User')
if (-not $env:ACCESSIBLE_AI_TOKEN) { throw 'ACCESSIBLE_AI_TOKEN is missing from the Windows user environment.' }
$nodePath = 'C:\Program Files\nodejs'
$codexPath = Join-Path $env:APPDATA 'npm'
if (-not (Test-Path -LiteralPath (Join-Path $nodePath 'node.exe'))) { throw 'Stable Node installation is missing.' }
if (-not (Test-Path -LiteralPath (Join-Path $codexPath 'codex.cmd'))) { throw 'Codex CLI installation is missing.' }
$env:PATH = "$nodePath;$codexPath;$env:PATH"
# Use the project-only Codex login created by diego.cmd, not the global ~/.codex account.
if (-not $env:CODEX_HOME) { $env:CODEX_HOME = Join-Path $env:USERPROFILE '.codex-accessible-ai' }
Set-Location -LiteralPath $projectRoot
$PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
while ($true) {
    & (Join-Path $projectRoot '.venv\Scripts\python.exe') (Join-Path $projectRoot 'scripts\host_contabo.py') --no-desktop --manual-camera-submit 1> (Join-Path $runtimePath 'host_contabo.stdout.log') 2> (Join-Path $runtimePath 'host_contabo.stderr.log')
    Start-Sleep -Seconds 30
}
