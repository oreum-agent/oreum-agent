@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem Oreum launcher. Keep this file ASCII only: after chcp 65001, cmd misreads lines with
rem multibyte (Korean) text and runs pieces of them as commands (2026-11-10).
rem Korean messages and the window title come from app\launch.py; start_error.txt below.
set "PYTHONPATH=%~dp0lib;%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
if not exist "python\python.exe" (
  if exist "start_error.txt" type "start_error.txt"
  pause >nul
  exit /b 1
)
rem Delete the port file of the last run BEFORE opening the loading page, so the page only ever
rem sees the port that this run writes (launch.py writes it right after picking a free port).
if exist "loading_port.js" del /q "loading_port.js"
rem Open the loading page first; it switches to Oreum by itself when the server is up.
if exist "loading.html" (start "" "loading.html") else (start "" /b cmd /c "timeout /t 5 >nul & start http://127.0.0.1:8501")
rem launch.py picks a free port in 8501-8510.
"python\python.exe" app\launch.py
rem pause prints English ("Press any key"), so hide it and show start_stopped.txt (Korean) instead.
if errorlevel 1 (
  if exist "start_stopped.txt" type "start_stopped.txt"
  pause >nul
)
endlocal
