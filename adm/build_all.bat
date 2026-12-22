@echo off
setlocal EnableDelayedExpansion

for %%i in ("%~dp0..") do set "senv_dir=%%~fi"
set "custom_dir=%senv_dir%\custom"
set "build_all_log=%senv_dir%\builds\build_all.log"
if not exist "%custom_dir%\setupsdir_*.bat" (
    echo ERROR: No profile scripts found in "%custom_dir%".
    exit /b 1
)
if exist "%build_all_log%" (
    del /f "%build_all_log%" || exit /b 1
)

rem Remove only the setupsdir_ prefix. Profile names can contain underscores.
set "failed="
for %%F in ("%custom_dir%\setupsdir_*.bat") do (
    set "profile=%%~nF"
    set "profile=!profile:~10!"
    echo Building !profile!
    call "%~dp0build.bat" !profile!
    if errorlevel 1 (
        set "failed=1"
        >>"%build_all_log%" echo build.bat !profile! failed
    )
)
if defined failed (
    type "%build_all_log%"
    exit /b 1
)
echo All profiles built successfully.
exit /b 0
