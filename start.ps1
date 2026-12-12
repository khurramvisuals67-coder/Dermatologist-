# Starts ClinicFlow after a restart: backend (8000) -> frontend (3000) -> public ngrok link.
# Safe to run again at any time: it stops the old copies first.
#   start.ps1           start everything (rebuilds the frontend only if its files changed)
#   start.ps1 -Stop     stop everything
#   start.ps1 -Rebuild  force a frontend rebuild
param([switch]$Stop, [switch]$Rebuild)

$Domain   = "psychobiologic-enunciatory-elbert.ngrok-free.dev"
$Root     = $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python   = Join-Path $Backend ".venv\Scripts\python.exe"
$Ngrok    = Join-Path $env:USERPROFILE "ngrok\ngrok.exe"
$Logs     = Join-Path $Root "logs"

function Fail($msg) { Write-Host "FAILED: $msg" -ForegroundColor Red; exit 1 }

function Stop-ClinicFlow {
    # ngrok tunnel for this domain only
    Get-CimInstance Win32_Process -Filter "Name='ngrok.exe'" |
        Where-Object { $_.CommandLine -like "*$Domain*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    # backend, including the worker processes left behind by 'uvicorn --reload'
    $all = Get-CimInstance Win32_Process -Filter "Name='python.exe'"
    $api = @($all | Where-Object { $_.CommandLine -match "uvicorn(\.exe)?`"?\s+app\.main:app" })
    $ids = @($api | ForEach-Object { $_.ProcessId })
    $kids = @($all | Where-Object { $_.CommandLine -match "parent_pid=(\d+)" -and $ids -contains [int]$Matches[1] })
    ($api + $kids) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    # frontend: whatever node process holds port 3000
    Get-NetTCPConnection -State Listen -LocalPort 3000 -ErrorAction SilentlyContinue |
        ForEach-Object { Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue } |
        Where-Object { $_.ProcessName -eq "node" } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}

function Wait-Url($url, $seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 10 -Headers @{ "ngrok-skip-browser-warning" = "1" }
            if ($r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $false
}

Write-Host "Stopping old copies..."
Stop-ClinicFlow
if ($Stop) { Write-Host "ClinicFlow stopped." -ForegroundColor Green; exit 0 }

foreach ($port in 8000, 3000) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        Fail "port $port is still used by another program. Close it (or restart the PC) and run this again."
    }
}
if (-not (Test-Path $Python)) { Fail "backend\.venv not found (see README section 3)." }
if (-not (Test-Path $Ngrok))  { Fail "ngrok not found at $Ngrok" }
$node = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
if (-not $node) { Fail "Node.js is not installed or not on PATH." }
New-Item -ItemType Directory -Force $Logs | Out-Null

Write-Host "1/3 Starting backend..."
Start-Process -FilePath $Python -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" `
    -WorkingDirectory $Backend -WindowStyle Hidden `
    -RedirectStandardOutput "$Logs\backend.log" -RedirectStandardError "$Logs\backend.err.log"
# right after a reboot the internet / database can take a while
if (-not (Wait-Url "http://127.0.0.1:8000/api/health" 90)) { Fail "backend did not start (check internet; see logs\backend.err.log)." }

Write-Host "2/3 Starting website..."
$buildId = Join-Path $Frontend ".next\BUILD_ID"
$needBuild = $Rebuild -or -not (Test-Path $buildId)
if (-not $needBuild) {
    $built = (Get-Item $buildId).LastWriteTime
    $sources = @(Get-ChildItem "$Frontend\app", "$Frontend\components", "$Frontend\lib" -Recurse -File)
    $sources += Get-Item "$Frontend\next.config.mjs", "$Frontend\package.json"
    $sources += Get-ChildItem $Frontend -Filter ".env*" -File -Force
    $needBuild = [bool]($sources | Where-Object { $_.LastWriteTime -gt $built })
}
if ($needBuild) {
    Write-Host "    building (takes a minute or two)..."
    Push-Location $Frontend
    & npm.cmd run build
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { Fail "frontend build failed (see messages above)." }
}
Start-Process -FilePath $node -ArgumentList "node_modules\next\dist\bin\next","start","-p","3000" `
    -WorkingDirectory $Frontend -WindowStyle Hidden `
    -RedirectStandardOutput "$Logs\frontend.log" -RedirectStandardError "$Logs\frontend.err.log"
if (-not (Wait-Url "http://127.0.0.1:3000/chat" 60)) { Fail "website did not start (see logs\frontend.err.log)." }

Write-Host "3/3 Opening public link..."
Start-Process -FilePath $Ngrok -ArgumentList "http","--url=https://$Domain","3000","--log=stdout" -WindowStyle Hidden `
    -RedirectStandardOutput "$Logs\ngrok.log" -RedirectStandardError "$Logs\ngrok.err.log"
if (-not (Wait-Url "https://$Domain/api/health" 45)) { Fail "public link did not open (see logs\ngrok.log and logs\ngrok.err.log)." }

Write-Host ""
Write-Host "ClinicFlow is running." -ForegroundColor Green
Write-Host "  Patient chat : https://$Domain/chat"
Write-Host "  Dashboard    : https://$Domain/dashboard   (login is in backend\.env)"
Write-Host "  You can close this window. To stop: double-click stop.bat"
