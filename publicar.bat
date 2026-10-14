@echo off
REM Publica o projeto num repositorio PRIVADO no seu GitHub (ThiagoCastagnazzi/cs2-coach).
REM Usa o git (e o gh, se tiver) do seu Windows, com o seu login.
REM Demos, mapas extraidos, tools\, relatorios e jogador.txt ficam de fora (.gitignore).
cd /d "%~dp0"
setlocal
set REPO=cs2-coach
set OWNER=ThiagoCastagnazzi

where git >nul 2>nul || (
  echo Git nao encontrado. Instale em https://git-scm.com/download/win e rode de novo.
  pause & exit /b 1
)

if not exist .git (
  git init -b main || (pause & exit /b 1)
)
git add -A
git diff --cached --quiet || git commit -m "CS2 Coach: analise mecanica de demos de CS2" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01NREg6QNyV6RHjHMmgJyAqG"

git remote get-url origin >nul 2>nul
if errorlevel 1 (
  where gh >nul 2>nul
  if not errorlevel 1 (
    gh repo create %OWNER%/%REPO% --private --source . --remote origin --description "Analise mecanica de demos de CS2" || (pause & exit /b 1)
  ) else (
    echo.
    echo Vou abrir o GitHub para criar o repositorio PRIVADO "%REPO%" ^(deixe vazio, sem README^).
    start "" "https://github.com/new?name=%REPO%&visibility=private"
    echo Depois de clicar em "Create repository", aperte uma tecla aqui.
    pause >nul
    git remote add origin https://github.com/%OWNER%/%REPO%.git
  )
)

git push -u origin main || (
  echo.
  echo O push falhou. Se pedir login, entre com sua conta do GitHub e rode de novo.
  pause & exit /b 1
)
echo.
echo Pronto: https://github.com/%OWNER%/%REPO%
pause
