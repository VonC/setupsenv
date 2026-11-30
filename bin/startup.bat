@echo off
rem wtp.startup.bat has already loaded the global senv.
if not exist "%PROG%\git\message-harbor\mhtray.cmd" exit /b 0
call "%PROG%\git\message-harbor\mhtray.cmd"
exit /b %errorlevel%
