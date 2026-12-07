$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Creating Python virtual environment...'
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python virtual environment.' }
}
& $python -m pip show accessible-ai *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing Accessible AI...'
    & $python -m pip install -e .
    if ($LASTEXITCODE -ne 0) { throw 'Could not install Accessible AI.' }
}

$env:ACCESSIBLE_AI_TOKEN = [Environment]::GetEnvironmentVariable('ACCESSIBLE_AI_TOKEN', 'User')
if (-not $env:ACCESSIBLE_AI_TOKEN) {
    throw 'ACCESSIBLE_AI_TOKEN is missing from the Windows user environment.'
}

$tokenUrl = 'https://manu.wiphk.com/?token=' + [uri]::EscapeDataString($env:ACCESSIBLE_AI_TOKEN)

$probe = @'
import asyncio, os, urllib.parse, websockets

async def main():
    url = 'wss://manu.wiphk.com/ws?token=' + urllib.parse.quote(os.environ['ACCESSIBLE_AI_TOKEN'], safe='')
    try:
        async with websockets.connect(url, open_timeout=4, close_timeout=1) as socket:
            await asyncio.wait_for(socket.recv(), timeout=4)
        return 0
    except Exception:
        return 1

raise SystemExit(asyncio.run(main()))
'@

function Test-PublicConnection {
    $probe | & $python -
    return $LASTEXITCODE -eq 0
}

$task = Get-ScheduledTask -TaskName AccessibleAIHost -ErrorAction SilentlyContinue
if (-not $task) { throw 'The AccessibleAIHost scheduled task is missing. See deploy/contabo/README.md.' }
if ((Test-PublicConnection) -and $task.State -eq 'Running') {
    Write-Host 'manu.wiphk.com is connected and the hosting task is running.'
    Write-Host "Open: $tokenUrl"
    exit 0
}
if ($task.State -eq 'Running') {
    Stop-ScheduledTask -TaskName AccessibleAIHost
    Start-Sleep -Seconds 2
}

$listener = Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
    $localApp = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if ($localApp.CommandLine -notmatch '-m accessible_ai') {
        throw 'Port 8765 is occupied by another process. Stop it before starting the hosted app.'
    }
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($localApp.ParentProcessId)"
    if ($owner -and $owner.CommandLine -notmatch 'host_contabo\.py') {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.ParentProcessId)"
    }
    if ($owner -and $owner.CommandLine -match 'host_contabo\.py') {
        Write-Host 'Stopping the disconnected hosted app...'
        Stop-Process -Id $owner.ProcessId
    } else {
        Write-Host 'Stopping the standalone local app on port 8765...'
        Stop-Process -Id $listener.OwningProcess
    }
    Start-Sleep -Seconds 2
}

$remoteListeners = @(ssh -o BatchMode=yes -o ConnectTimeout=8 contabo ss -lntp)
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the Contabo relay over SSH.' }
$relay = @($remoteListeners | Where-Object { $_ -match '127\.0\.0\.1:18765\s' })
if ($relay.Count -gt 1) { throw 'More than one relay listener was found; inspect port 18765 manually.' }
if ($relay.Count -eq 1) {
    if ($relay[0] -notmatch 'users:\(\("sshd",pid=(\d+)') {
        throw 'Relay port 18765 is owned by an unexpected process.'
    }
    $stalePid = [int]$Matches[1]
    ssh -o BatchMode=yes -o ConnectTimeout=8 contabo curl --fail --silent --max-time 3 http://127.0.0.1:18765/ > $null 2>&1
    if ($LASTEXITCODE -eq 0) {
        throw 'The relay port still reaches an app, but the public WebSocket failed. Check the Worker route.'
    }
    Write-Host 'Clearing an unresponsive relay connection...'
    ssh -o BatchMode=yes -o ConnectTimeout=8 contabo kill -TERM $stalePid
    if ($LASTEXITCODE -ne 0) { throw 'Could not clear the stale relay connection.' }
}

Write-Host 'Starting the hosted app and SSH connector...'
Start-ScheduledTask -TaskName AccessibleAIHost
for ($attempt = 0; $attempt -lt 15; $attempt++) {
    Start-Sleep -Seconds 2
    if (Test-PublicConnection) {
        Write-Host 'Ready.'
        Write-Host "Open: $tokenUrl"
        exit 0
    }
}
throw 'The public WebSocket did not connect. Check .runtime/host_contabo.stdout.log and .runtime/host_contabo.stderr.log.'
