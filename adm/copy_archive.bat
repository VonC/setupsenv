@echo off
setlocal
rem Copy one archive without changing the attributes of the share directory.
rem A directory error can leave the old file in place even with a low exit code.
if "%~3"=="" exit /b 1
if not exist "%~1\%~3" exit /b 1
robocopy "%~1" "%~2" "%~3" /Z /COPY:DT /NODCOPY /R:2 /W:2 /NJH /NJS
if errorlevel 8 exit /b 1
if not exist "%~2\%~3" exit /b 1
for %%F in ("%~1\%~3") do set "source_size=%%~zF"
for %%F in ("%~2\%~3") do if not "%%~zF"=="%source_size%" exit /b 1
if /i "%~4"=="verify" (
    fc.exe /b "%~1\%~3" "%~2\%~3" >nul
    if errorlevel 1 exit /b 1
)
exit /b 0
