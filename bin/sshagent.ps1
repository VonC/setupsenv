# Windows PowerShell 5.1 helper for sshagent.bat. No service or administrator needed.
[CmdletBinding()]
param(
    [ValidateSet('load', 'status', 'ensure', 'tool', 'startup')][string]$Mode = 'load',
    [Parameter(Mandatory = $true)][string]$ConfigPath,
    [string]$OutputPath
)
$ErrorActionPreference = 'Stop'
$agentMutex = $null
$locked = $false
$background = $Mode -eq 'startup'
$started = $false
# A local agent answers ssh-add in milliseconds; this only bounds a stuck one.
$agentTimeoutSeconds = 10

function Expand-LocalPath([string]$Value) {
    if ([string]::IsNullOrWhiteSpace($Value)) { throw 'An absolute path is required.' }
    $expanded = [Environment]::ExpandEnvironmentVariables($Value)
    if ($expanded -notmatch '^(?:[A-Za-z]:[\\/]|\\\\)') {
        throw 'Use an absolute Windows path, optionally with %ENVIRONMENT_VARIABLES%.'
    }
    return [IO.Path]::GetFullPath($expanded)
}

function Resolve-PhysicalPath([string]$Path, [int]$Depth = 0) {
    # Resolve junctions in every parent: Resolve-Path alone preserves them.
    if ($Depth -gt 64) { throw 'Too many links in the Git installation path.' }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        $target = @($item.Target)[0]
        if (-not $target) { throw 'Cannot resolve the Git installation link.' }
        if (-not [IO.Path]::IsPathRooted($target)) {
            $target = Join-Path (Split-Path -Parent $item.FullName) $target
        }
        return Resolve-PhysicalPath $target ($Depth + 1)
    }
    $parent = Split-Path -Parent $item.FullName
    if (-not $parent) { return $item.FullName }
    return Join-Path (Resolve-PhysicalPath $parent ($Depth + 1)) $item.Name
}

function Get-AgentKeys {
    # ssh-add: 0 = identities, 1 = empty agent, 2 = unreachable agent.
    # An agent can accept the connection and never answer (seen with a stale
    # agent left by an older Git for Windows build). Past the timeout, end
    # ssh-add and count the agent as unreachable, so the caller tries the next
    # agent or starts a fresh one instead of hanging the signing command.
    $info = [Diagnostics.ProcessStartInfo]::new($script:agentAdd, '-L')
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [Diagnostics.Process]::Start($info)
    try {
        $process.StandardInput.Close()
        $output = $process.StandardOutput.ReadToEndAsync()
        $null = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($script:agentTimeoutSeconds * 1000)) {
            try { $process.Kill() } catch { }
            $null = $process.WaitForExit(5000)
            if (-not $background) {
                Write-Host "sshagent: the agent at $env:SSH_AUTH_SOCK did not answer within $script:agentTimeoutSeconds seconds."
            }
            return [pscustomobject]@{ Alive = $false; Keys = @() }
        }
        $process.WaitForExit()
        $lines = @($output.Result -split '\r?\n' | Where-Object { $_ })
        $code = $process.ExitCode
        return [pscustomobject]@{ Alive = ($code -eq 0 -or $code -eq 1); Keys = $lines }
    } finally {
        $process.Dispose()
    }
}

function Test-ConfiguredKey($Keys) {
    foreach ($line in $Keys) {
        $parts = "$line" -split '\s+', 3
        if ($parts.Count -ge 2 -and ($parts[0..1] -join ' ') -ceq $script:keyIdentity) {
            return $true
        }
    }
    return $false
}

function Assert-AgentEnvironment {
    # These values are imported into CMD, never executed as a generated script.
    # Reject expansion/control characters, including when inherited from a caller.
    if (-not $env:SSH_AUTH_SOCK -or $env:SSH_AUTH_SOCK -match '[\x00-\x1f"%!^]') {
        throw 'Agent socket path contains characters that cannot be exported safely to CMD.'
    }
    if ($env:SSH_AGENT_PID -and $env:SSH_AGENT_PID -notmatch '^\d+$') {
        throw 'Invalid SSH agent process identifier.'
    }
}

function Save-AgentState {
    Assert-AgentEnvironment
    $state = [ordered]@{ socket = $env:SSH_AUTH_SOCK; pid = $env:SSH_AGENT_PID }
    $temporary = "$script:statePath.$PID.tmp"
    try {
        [IO.File]::WriteAllText($temporary, ($state | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $temporary -Destination $script:statePath -Force
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
    }
}

function Assert-IgnoredByGit([string]$Path) {
    # A passphrase file inside a Git working tree must be ignored there, or the
    # next git add -A would commit it and the next push publish it.
    $git = Join-Path (Split-Path -Parent (Split-Path -Parent $script:gitBin)) 'cmd\git.exe'
    if (-not (Test-Path -LiteralPath $git -PathType Leaf)) {
        $git = (Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        if (-not $git) { return }
    }
    $ErrorActionPreference = 'Continue'
    $folder = Split-Path -Parent $Path
    $inside = & $git -C $folder rev-parse --is-inside-work-tree 2>$null
    if ($LASTEXITCODE -ne 0 -or "$inside" -ne 'true') { return }
    # 0 = ignored; 1 = not ignored, or tracked (a tracked file is never ignored).
    & $git -C $folder check-ignore -q -- $Path 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "Passphrase file $Path is in a Git working tree and not ignored there: add it to that repository's .git/info/exclude."
    }
}

function Add-KeyWithPassphraseFile([string]$Key, [string]$PassphraseFile, [int]$Lifetime) {
    # ssh-add reads a passphrase only from a terminal or an SSH_ASKPASS program:
    # a throwaway askpass script answers it. The passphrase itself goes through
    # this process's environment, never through a file or a command line.
    $passphrase = Get-Content -LiteralPath $PassphraseFile -TotalCount 1 -Encoding UTF8
    if ([string]::IsNullOrEmpty($passphrase)) { throw "Passphrase file is empty: $PassphraseFile" }
    $askpass = Join-Path ([IO.Path]::GetTempPath()) ("senv-askpass-" + [Guid]::NewGuid().ToString('N') + '.sh')
    $saved = @{}
    foreach ($name in @('SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE', 'SENV_SSHAGENT_PASSPHRASE')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    # Only the first prompt is answered: after a wrong passphrase ssh-add asks
    # again ("Bad passphrase, try again"), and the same answer would loop.
    $helper = @'
#!/bin/sh
case "$1" in Bad*) exit 1 ;; esac
printf '%s\n' "$SENV_SSHAGENT_PASSPHRASE"
'@
    $code = 1
    try {
        [IO.File]::WriteAllText($askpass, $helper.Replace("`r", ''), [Text.UTF8Encoding]::new($false))
        $env:SSH_ASKPASS = $askpass.Replace('\', '/')
        $env:SSH_ASKPASS_REQUIRE = 'force'
        $env:SENV_SSHAGENT_PASSPHRASE = $passphrase
        if ($background) {
            # ssh-add writes its success notices to stderr.
            $ErrorActionPreference = 'Continue'
            & $script:agentAdd -t $Lifetime $Key 2>&1 | Out-Null
            $ErrorActionPreference = 'Stop'
        } else {
            & $script:agentAdd -t $Lifetime $Key
        }
        $code = $LASTEXITCODE
    } finally {
        foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
        if (Test-Path -LiteralPath $askpass) { Remove-Item -LiteralPath $askpass }
    }
    if ($code -ne 0) { throw "The passphrase in $PassphraseFile does not unlock the key: correct or delete that file." }
}

function Start-UserAgent {
    # Give the daemon its own handles. Inheriting a calling script's pipes can
    # otherwise keep subprocess.communicate() waiting after this launcher exits.
    $prefix = Join-Path ([IO.Path]::GetTempPath()) ("senv-agent-start-" + [Guid]::NewGuid().ToString('N'))
    $process = $null
    try {
        $env:SENV_AGENT_START_EXE = Join-Path $script:gitBin 'ssh-agent.exe'
        $env:SENV_AGENT_START_OUT = "$prefix.out"
        $env:SENV_AGENT_START_ERR = "$prefix.err"
        # ShellExecute starts a separate hidden console without inherited pipes.
        # Redirect in that console, not via Start-Process's inherited handles.
        $process = Start-Process -FilePath "$env:SystemRoot\System32\cmd.exe" `
            -ArgumentList '/d /v:off /s /c ""%SENV_AGENT_START_EXE%" -s >"%SENV_AGENT_START_OUT%" 2>"%SENV_AGENT_START_ERR%""' `
            -WindowStyle Hidden -PassThru
        # Start-Process -Wait waits for the daemon too; wait only for its parent.
        if (-not $process.WaitForExit(10000)) { throw 'SSH agent startup timed out.' }
        if ($process.ExitCode -ne 0) { throw 'Git for Windows ssh-agent failed to start.' }
        return [IO.File]::ReadAllText("$prefix.out")
    } finally {
        if ($process) { $process.Dispose() }
        foreach ($suffix in @('.out', '.err')) {
            if (Test-Path -LiteralPath "$prefix$suffix") { Remove-Item -LiteralPath "$prefix$suffix" }
        }
    }
}

try {
    if (-not $background -and -not $OutputPath) { throw 'OutputPath is required.' }
    $ConfigPath = Expand-LocalPath $ConfigPath
    if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
        throw "Private config missing: $ConfigPath. Copy sshagent.example.json there and set privateKey."
    }
    $config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $gitBin = $config.gitBin
    if (-not $gitBin) { $gitBin = '%PRGS%\gits\current\usr\bin' }
    $gitBin = Resolve-PhysicalPath (Expand-LocalPath $gitBin)
    foreach ($tool in @('ssh-agent.exe', 'ssh-add.exe', 'ssh-keygen.exe')) {
        if (-not (Test-Path -LiteralPath (Join-Path $gitBin $tool) -PathType Leaf)) {
            throw "Git for Windows tool missing: $tool in $gitBin"
        }
    }
    $keygen = Join-Path $gitBin 'ssh-keygen.exe'
    if ($keygen -match '[\x00-\x1f"%!^]') { throw 'Git tool path cannot be exported safely to CMD.' }
    if ($Mode -eq 'tool') {
        # Verification needs the matching SSH executable, never a private key.
        [IO.File]::WriteAllLines($OutputPath, @("SENV_SSH_KEYGEN=$keygen"), [Text.UTF8Encoding]::new($false))
        exit 0
    }
    $keyPath = Expand-LocalPath $config.privateKey
    if ($keyPath.EndsWith('.pub', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'privateKey must name the private key, not the .pub file.'
    }
    foreach ($path in @($keyPath, "$keyPath.pub")) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Key file missing: $path" }
    }
    $script:agentAdd = Join-Path $gitBin 'ssh-add.exe'
    $lifetime = 3600
    if ($null -ne $config.lifetimeSeconds) {
        if ("$($config.lifetimeSeconds)" -notmatch '^[1-9][0-9]*$') {
            throw 'lifetimeSeconds must be a positive integer.'
        }
        $lifetime = [int]$config.lifetimeSeconds
    }
    $publicKey = (Get-Content -LiteralPath "$keyPath.pub" -Raw -Encoding UTF8).Trim() -split '\s+', 3
    if ($publicKey.Count -lt 2) { throw 'Invalid public key file.' }
    $script:keyIdentity = $publicKey[0..1] -join ' '
    $fingerprint = & (Join-Path $gitBin 'ssh-keygen.exe') -l -E sha256 -f "$keyPath.pub"
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read the public key fingerprint.' }
    $fingerprint = ("$fingerprint" -split '\s+')[1]

    $script:statePath = "$ConfigPath.state.json"
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $id = [BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($ConfigPath.ToLowerInvariant()))).Replace('-', '')
    } finally { $hash.Dispose() }
    $agentMutex = [Threading.Mutex]::new($false, "Local\senv-sshagent-$id")
    try { $locked = $agentMutex.WaitOne(30000) }
    catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Another sshagent invocation is still running. Finish its prompt, then retry.' }

    $inheritedSocket = $env:SSH_AUTH_SOCK
    $inheritedPid = $env:SSH_AGENT_PID
    $agent = [pscustomobject]@{ Alive = $false; Keys = @() }
    if (Test-Path -LiteralPath $statePath) {
        try {
            $state = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
            $env:SSH_AUTH_SOCK = $state.socket
            $env:SSH_AGENT_PID = $state.pid
            Assert-AgentEnvironment
            $agent = Get-AgentKeys
        } catch {
            if (-not $background) { Write-Host 'sshagent: ignoring invalid saved agent state.' }
        }
    }
    # A ready saved agent needs neither a state rewrite nor a shell export.
    if ($background -and $agent.Alive -and (Test-ConfiguredKey $agent.Keys)) { exit 0 }
    if (-not $agent.Alive -and $inheritedSocket) {
        $env:SSH_AUTH_SOCK = $inheritedSocket
        $env:SSH_AGENT_PID = $inheritedPid
        Assert-AgentEnvironment
        $agent = Get-AgentKeys
    }
    if (-not $agent.Alive) {
        if ($Mode -eq 'status') { throw 'No reachable agent. Run sshagent to start one and load the key.' }
        # Let OpenSSH choose a fresh socket; never remove sockets or kill other agents.
        $startup = Start-UserAgent
        if ($startup -notmatch '(?m)^SSH_AUTH_SOCK=([^;\r\n]+);') { throw 'Missing agent socket in startup output.' }
        $env:SSH_AUTH_SOCK = $Matches[1]
        if ($startup -notmatch '(?m)^SSH_AGENT_PID=(\d+);') { throw 'Missing agent PID in startup output.' }
        $env:SSH_AGENT_PID = $Matches[1]
        Assert-AgentEnvironment
        $agent = Get-AgentKeys
        if (-not $agent.Alive) { throw 'The new SSH agent is not reachable.' }
        $started = $true
        if (-not $background) { Write-Host 'sshagent: started a user agent.' }
    } elseif (-not $background) { Write-Host 'sshagent: reusing the running agent.' }

    # Save before a possible prompt failure, so the next attempt reuses this agent.
    if ($Mode -ne 'status') { Save-AgentState }
    if (-not (Test-ConfiguredKey $agent.Keys)) {
        if ($Mode -eq 'status') { throw "Agent is running; configured key $fingerprint is not loaded. Run sshagent." }
        # A private passphrase file named after the key replaces the prompt.
        $passphrasePath = "$keyPath.passphrase"
        if (Test-Path -LiteralPath $passphrasePath -PathType Leaf) {
            Assert-IgnoredByGit $passphrasePath
            if (-not $background) {
                Write-Host "sshagent: loading $fingerprint for $lifetime seconds with the passphrase in $passphrasePath."
            }
            Add-KeyWithPassphraseFile $keyPath $passphrasePath $lifetime
        } else {
            if ($background -or $Mode -eq 'ensure') {
                throw 'Signing key is not loaded and no private passphrase file is available. Run sshagent load in an interactive CMD to unlock it, then retry.'
            }
            Write-Host "sshagent: loading $fingerprint for $lifetime seconds. Enter the passphrase locally if asked."
            & $script:agentAdd -t $lifetime $keyPath
            if ($LASTEXITCODE -ne 0) { throw 'Key loading failed or was cancelled. Run sshagent to retry.' }
        }
        $agent = Get-AgentKeys
        if (-not $agent.Alive -or -not (Test-ConfiguredKey $agent.Keys)) {
            throw 'The configured public key does not match a key loaded into the agent.'
        }
    } elseif (-not $background) { Write-Host "sshagent: configured key $fingerprint is already loaded." }
    if ($background) {
        if ($started -and -not $env:ECHOS_OFF) {
            $echos = Join-Path $PSScriptRoot '..\batcolors\echos.bat'
            if (Test-Path -LiteralPath $echos) {
                $env:CURRENT_SCRIPT = 'senv.bat'
                & $echos :info 'SSH agent started and signing key loaded.'
            } else {
                Write-Host 'INFO: [senv.bat] SSH agent started and signing key loaded.'
            }
        }
        exit 0
    }
    Assert-AgentEnvironment
    [IO.File]::WriteAllLines($OutputPath, @("SSH_AUTH_SOCK=$env:SSH_AUTH_SOCK", "SSH_AGENT_PID=$env:SSH_AGENT_PID", "SENV_SSH_KEYGEN=$keygen"), [Text.UTF8Encoding]::new($false))
    exit 0
} catch {
    if ($background) {
        [Console]::Error.WriteLine('sshagent: WARNING: SSH key recovery failed. Run sshagent load to retry.')
        exit 1
    }
    [Console]::Error.WriteLine("sshagent: ERROR: " + $_.Exception.Message)
    exit 1
} finally {
    if ($locked) { $agentMutex.ReleaseMutex() }
    if ($agentMutex) { $agentMutex.Dispose() }
}
