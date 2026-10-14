@echo off
REM Instala o CS2 Coach num ambiente virtual (.venv). Rode uma vez.
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY (where python >nul 2>nul && set PY=python)
if not defined PY (
  echo Python nao encontrado. Instale o Python 3.10+ em https://www.python.org/downloads/
  echo e marque "Add python.exe to PATH" durante a instalacao.
  pause
  exit /b 1
)
%PY% -m venv .venv || (echo Falha ao criar o ambiente virtual & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -e ".[dev]" || (echo Falha ao instalar dependencias & pause & exit /b 1)
echo.
echo Pronto! Coloque uma demo em demos\ e rode analisar.bat
pause
