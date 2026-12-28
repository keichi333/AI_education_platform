# Windows PowerShell 5.1. Keep both services in this console for Ctrl+C.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
if (-not (Test-Path -LiteralPath (Join-Path $backend '.env') -PathType Leaf)) {
    throw 'Copy backend/.env.example to backend/.env and set LLM_API_KEY before starting.'
}
Get-Command uv.exe, pnpm.cmd -ErrorAction Stop | Out-Null

$services = @()
try {
    $services += Start-Process -FilePath 'uv.exe' -WorkingDirectory $backend -NoNewWindow -PassThru `
        -ArgumentList 'run uvicorn app.main:app --host 127.0.0.1 --port 8000'
    # The frontend dev script pins Next.js to 127.0.0.1.
    $services += Start-Process -FilePath $env:ComSpec -WorkingDirectory $frontend -NoNewWindow -PassThru `
        -ArgumentList '/d /c pnpm.cmd dev --port 3000'
    Write-Host 'Open http://127.0.0.1:3000 when ready. Press Ctrl+C to stop both services.'
    while ($true) {
        foreach ($service in $services) {
            if ($service.HasExited) {
                throw "Service $($service.Id) exited. Stopping the other service."
            }
        }
        Start-Sleep -Milliseconds 500
    }
} finally {
    # Ctrl+C reaches the console children first. Reap any remaining wrapper trees.
    foreach ($service in $services) {
        if (-not $service.WaitForExit(1500)) {
            & taskkill.exe /PID $service.Id /T /F
            if (-not $service.WaitForExit(3000)) {
                Write-Warning "Could not stop service $($service.Id). Check its process tree."
            }
        }
        $service.Dispose()
    }
}
