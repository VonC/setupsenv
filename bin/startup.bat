@echo off
rem wtp.startup.bat has already loaded the global senv.
call :tray
if not exist "%~dp0startup.local.bat" exit /b %errorlevel%
if errorlevel 1 echo WARNING: Message Harbor tray failed to start. Check the project launcher and run mhbuild if needed. 1>&2
call "%~dp0startup.local.bat" %*
exit /b %errorlevel%

:tray
if not exist "%PROG%\git\message-harbor\mhtray.cmd" exit /b 0
call "%PROG%\git\message-harbor\mhtray.cmd"
exit /b %errorlevel%
