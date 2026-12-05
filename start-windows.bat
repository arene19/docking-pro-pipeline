@echo off
REM Compatibility alias. Customer documentation uses open.bat.
call "%~dp0open.bat" %*
exit /b %ERRORLEVEL%
