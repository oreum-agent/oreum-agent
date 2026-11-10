@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem 창 제목: 안내 글에서 이 창을 «오름 서버 창»이라 부름 (예전엔 «검은 창»이라고만 써서 무슨 창인지 헷갈렸음)
title 오름 서버 - 닫지 마세요
rem 오름 실행 파일. 관리자 권한 없이 실행합니다. 설치하는 것은 없습니다 (python, lib 폴더를 그대로 씀).
set "PYTHONPATH=%~dp0lib;%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
if not exist "python\python.exe" (
  echo [오름] python 폴더가 없습니다. zip 파일을 다시 풀어 주세요.
  pause
  exit /b 1
)
echo [오름] 시작합니다. 브라우저에 «불러오고 있습니다» 화면이 뜨고, 준비되면 오름으로 바뀝니다.
echo [오름] 이 창이 오름 서버입니다. 오름을 쓰는 동안 닫지 마세요. 끝낼 때 이 창을 닫으면 됩니다.
echo [오름] 처음 실행할 때는 준비하는 데 1분 가까이 걸릴 수 있습니다.
rem 불러오는 중 화면을 먼저 띄움 (서버가 뜨면 그 화면이 스스로 오름으로 넘어감). 예전엔 5초 뒤 빈 화면이 열렸음.
if exist "loading.html" (start "" "loading.html") else (start "" /b cmd /c "timeout /t 5 >nul & start http://127.0.0.1:8501")
rem 8501~8510 중 비어 있는 포트로 엶 (예전엔 8501을 다른 프로그램이 쓰면 오름이 뜨지 않았음)
"python\python.exe" app\launch.py
if errorlevel 1 pause
endlocal
