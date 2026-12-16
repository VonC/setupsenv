@echo off
rem During senv activation, defer the optional local hook until after the OK.
if /i "%~1"=="async" goto async
if defined _senv_sshagent (
    set "_senv_sshagent=pending"
    exit /b 0
)
rem Direct calls outside senv still need the recovered socket before returning.
if defined SENV_SSH_AGENT_CONFIG (
    if not exist "%SENV_SSH_AGENT_CONFIG%" exit /b 0
) else (
    if not exist "%LOCALAPPDATA%\senv\ssh-agent.local.json" exit /b 0
)
call "%~dp0sshagent.bat" ensure
if errorlevel 1 echo sshagent: WARNING: SSH key recovery failed; continuing terminal startup. Git signing will retry and still requires the key. 1>&2
exit /b 0

:async
setlocal DisableDelayedExpansion
set "_senv_sshagent="
set "config=%SENV_SSH_AGENT_CONFIG%"
if not defined config set "config=%LOCALAPPDATA%\senv\ssh-agent.local.json"
if not exist "%config%" exit /b 0
rem Keep the inherited socket available to the worker as a fallback.
start "" /b "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "%~dp0sshagent.ps1" -Mode startup -ConfigPath "%config%" <nul
rem A child cannot update its parent. Import the last saved Git socket here
rem without waiting for PowerShell. Never execute state file contents.
if not exist "%config%.state.json" exit /b 0
set "sock="
set "pid="
for /f "usebackq tokens=1,2 delims=:, " %%A in ("%config%.state.json") do (
    if "%%~A"=="socket" set "sock=%%~B"
    if "%%~A"=="pid" set "pid=%%~B"
)
setlocal EnableDelayedExpansion
if not "!sock:~0,1!"=="/" exit /b 0
for /f "eol=/ delims=/._-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" %%C in ("!sock!") do exit /b 0
for /f "eol=0 delims=0123456789" %%C in ("!pid!") do exit /b 0
endlocal & endlocal & set "SSH_AUTH_SOCK=%sock%" & set "SSH_AGENT_PID=%pid%" & exit /b 0
