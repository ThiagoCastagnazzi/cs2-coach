@echo off
REM Analisa uma demo e abre o relatorio no navegador.
REM Uso: arraste um .dem em cima deste arquivo, ou rode:
REM   analisar.bat demos\partida.dem --player "seu nick"
REM Sem argumentos, usa a demo mais recente da pasta demos\.
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo Rode setup.bat primeiro.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
cs2coach analyze %* --open
pause
