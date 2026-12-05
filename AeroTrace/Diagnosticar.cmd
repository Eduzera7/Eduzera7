@echo off
setlocal
cd /d "%~dp0"
if not exist "AeroTrace.exe" (
  echo Extraia a pasta completa da distribuicao para Windows e coloque este arquivo ao lado de AeroTrace.exe.
  pause
  exit /b 1
)
set "REPORT=%TEMP%\AeroTrace-%RANDOM%-%RANDOM%.json"
start "" /wait "%~dp0AeroTrace.exe" --autoteste "%REPORT%"
if errorlevel 1 goto failed
if not exist "%REPORT%" goto failed
echo O teste com exemplos sinteticos terminou. Resultado:
echo "%REPORT%"
pause
exit /b 0
:failed
echo O programa encontrou um problema. Detalhes, quando disponiveis:
echo "%REPORT:.json=.erro.txt%"
if exist "%REPORT:.json=.erro.txt%" type "%REPORT:.json=.erro.txt%"
pause
exit /b 1
