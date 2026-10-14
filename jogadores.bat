@echo off
REM Lista os jogadores (nick e SteamID) de uma demo.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
cs2coach players %*
pause
