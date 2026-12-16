@echo off
setlocal
set "target=%~1\startup.bat"
if exist "%target%" goto existing
rem A startup.bat opens a terminal tab. Only create it if there is work to do.
if not exist "%~1\startup.local.bat" if not exist "%PROG%\git\message-harbor\mhtray.cmd" exit /b 0
goto install

:existing
rem Upgrade only the unedited CRLF tray launcher shipped in f0ac04a.
rem Preserve older personal scripts even when a local extension exists.
certutil -hashfile "%target%" SHA256 2>nul | findstr /ix "ee5a4b75e005df5a0b7ed1b387fe6e12265282aa6b66794ba6f29ed4e9bdf008" >nul
if errorlevel 1 exit /b 0

:install
copy /Y "%~dp0..\bin\startup.bat" "%target%" >nul
if errorlevel 1 exit /b 231
exit /b 0
