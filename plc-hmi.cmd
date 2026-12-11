@echo off
py -3 -X utf8 "%~dp0plc-hmi" %*
exit /b %errorlevel%
