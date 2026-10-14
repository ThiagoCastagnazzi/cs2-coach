@echo off
REM Abre o visualizador 3D da demo no navegador, com o modo "Meus erros".
REM Uso: arraste um .dem em cima deste arquivo, ou rode:
REM   ver.bat demos\partida.dem --player "seu nick"
REM Sem argumentos, usa a demo mais recente da pasta demos\.
REM Na primeira vez de cada mapa, extrai o mapa 3D do seu CS2 (leva ~1 min).
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo Rode setup.bat primeiro.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
cs2coach view %* --errors
pause
