@echo off
rem Gera o executável do Windows em dist\CartasINPI.exe (rode num PC com Windows e Python 3.10-3.13)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( py -3 -m venv .venv || python -m venv .venv )
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt pyinstaller || goto erro
".venv\Scripts\pyinstaller.exe" --onefile --console --name CartasINPI --noconfirm cartas_inpi.py || goto erro
set CARTAS_INPI_DADOS=%TEMP%\cartas_inpi_teste
"dist\CartasINPI.exe" --verificar
echo Pronto: dist\CartasINPI.exe
pause
exit /b 0
:erro
echo Falha ao gerar o executavel.
pause
