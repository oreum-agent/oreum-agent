@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem 오름 실행 파일. 관리자 권한 없이 실행합니다. 설치하는 것은 없습니다 (python, lib 폴더를 그대로 씀).
set "PYTHONPATH=%~dp0lib;%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
if not exist "python\python.exe" (
  echo [오름] python 폴더가 없습니다. zip 파일을 다시 풀어 주세요.
  pause
  exit /b 1
)
echo [오름] 시작합니다. 잠시 뒤 브라우저가 열립니다. 끝내려면 이 창을 닫으세요.
echo [오름] 처음 실행할 때는 화면이 뜨기까지 1분 가까이 걸릴 수 있습니다. 빈 화면이면 잠시 기다려 주세요.
start "" /b cmd /c "timeout /t 5 >nul & start http://127.0.0.1:8501"
"python\python.exe" -m streamlit run app\main.py --server.port 8501
endlocal
