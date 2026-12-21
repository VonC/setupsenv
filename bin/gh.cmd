@echo off
rem gh.exe sits under bin\ in the zip install and at the root of the system
rem install (C:\Program Files\GitHub CLI); ghs\current links to either one.
setlocal
set "gh_exe=%PRGS%\ghs\current\bin\gh.exe"
if not exist "%gh_exe%" set "gh_exe=%PRGS%\ghs\current\gh.exe"
"%gh_exe%" %*
exit /b %ERRORLEVEL%
