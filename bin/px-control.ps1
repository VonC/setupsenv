param(
    [Parameter(Mandatory)]
    [ValidateSet('Start', 'Stop')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
$launcher = 'px'
$port = 3128
$timeoutSeconds = 5

function Test-PxListener {
    # The listener can belong to a Python child. Ignore closed tunnels in TIME_WAIT.
    $network = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
    return $network.GetActiveTcpListeners().Port -contains $port
}

try {
    $running = [Diagnostics.Process]::GetProcessesByName($launcher)
    if ($Action -eq 'Stop') {
        # Never kill a process just because it owns the port.
        foreach ($process in $running) {
            $process.Kill()
        }
        $timer = [Diagnostics.Stopwatch]::StartNew()
        do {
            $busy = Test-PxListener
            if (!$busy -and ![Diagnostics.Process]::GetProcessesByName($launcher)) {
                Write-Host "Px stopped. TCP port $port is free."
                exit 0
            }
            Start-Sleep -Milliseconds 200
        } while ($timer.Elapsed.TotalSeconds -lt $timeoutSeconds)
        if ($busy) {
            throw "TCP port $port is still in use. Check Get-NetTCPConnection -LocalPort $port -State Listen in PowerShell before restarting Px."
        }
        throw "Px is still running after $timeoutSeconds seconds."
    }

    if ($running) {
        Write-Host 'px.exe is already running.'
        exit 0
    }
    if (Test-PxListener) {
        throw "TCP port $port is already in use. Refusing to start a second listener."
    }
    $exe = Join-Path $env:PRGS 'pxs\current\px.exe'
    $config = Join-Path $env:HOME 'px.ini'
    $started = Start-Process -FilePath $exe -ArgumentList "--config=""$config""" -WindowStyle Hidden -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        if ($started.HasExited) { throw "px.exe exited during startup (code $($started.ExitCode))." }
        if (Test-PxListener) {
            Write-Host "Px started. TCP port $port is listening."
            exit 0
        }
        Start-Sleep -Milliseconds 200
    } while ($timer.Elapsed.TotalSeconds -lt $timeoutSeconds)
    throw "No listener on TCP port $port after $timeoutSeconds seconds. Check '$config'."
} catch {
    [Console]::Error.WriteLine("Px $Action failed: $($_.Exception.Message)")
    exit 1
}
