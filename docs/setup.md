# 개발 환경 세팅 (Windows)

Windows 10/11 기준입니다. 처음 한 번만 하면 됩니다. 노션 «개발환경 세팅 가이드» 페이지와 내용이 같습니다.

> 이 문서는 **개발용**입니다. 센터 PC에서 쓰는 제출본은 설치 없이 `start.bat`으로 실행됩니다(노션 «기술 설계» 9장).

## 1. 설치할 것

| 도구 | 버전 | 설치 |
| --- | --- | --- |
| Git | 최신 | `winget install --id Git.Git -e` |
| Python | **3.11** (제출본과 같은 버전) | `winget install --id Python.Python.3.11 -e` |
| VS Code | 최신 | `winget install --id Microsoft.VisualStudioCode -e` |
| GitHub CLI (선택) | 최신 | `winget install --id GitHub.cli -e` |

- 설치 후 터미널을 새로 열고 `git --version`, `py -3.11 --version`이 나오는지 확인합니다.
- VS Code 확장: **Python**(Microsoft), **Ruff**(Astral). 설정에서 «Format On Save»를 켜고 기본 포매터를 Ruff로 둡니다.

## 2. Git 설정

```powershell
git config --global user.name "이름"
git config --global user.email "깃허브 이메일"
git config --global core.autocrlf true
git config --global core.quotepath false   # 한글 파일명이 \354\230\244처럼 깨지지 않게
```

## 3. 저장소 받기

경로에 한글·공백이 없는 곳을 권합니다 (예: `C:\oreum-agent`). `C:\Windows\System32`처럼 권한이 없는 곳에서는 clone이 실패합니다.

```powershell
cd C:\
git clone https://github.com/oreum-agent/oreum-agent.git
cd oreum-agent
git switch develop
```

비공개 레포라 처음 clone할 때 브라우저로 GitHub 로그인 창이 뜹니다. Organization 멤버로 초대를 수락해야 받을 수 있습니다.

## 4. 가상 환경과 패키지

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

- `Activate.ps1`이 «스크립트를 실행할 수 없으므로»로 막히면 한 번만:
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
- `requirements-dev.txt`는 스켈레톤 작업(11.06)에서 추가됩니다. 그 전에는 이 단계를 건너뜁니다 (지금 있는 `scripts/hub_fetch.py`는 표준 라이브러리만 씁니다).
- VS Code에서 `Ctrl+Shift+P` → «Python: Select Interpreter» → `.venv`를 고릅니다.

## 5. 한글 깨짐 방지

Windows 기본 인코딩(cp949) 때문에 한글 출력이 깨지는 것을 막습니다. 사용자 환경 변수에 한 번 등록합니다.

```powershell
[Environment]::SetEnvironmentVariable("PYTHONUTF8", "1", "User")
```

터미널을 새로 열어야 적용됩니다.

## 6. API 키 (.env)

```powershell
Copy-Item .env.example .env
notepad .env
```

| 키 | 어디서 | 없으면 |
| --- | --- | --- |
| `JEJU_HUB_KEY` | 제주데이터허브 → 마이페이지 → 프로젝트 키 | 허브 데이터를 새로 받을 수 없음 (동봉본은 쓸 수 있음) |
| `ANTHROPIC_API_KEY` | Claude Console → API Keys | 계획은 폼 모드, 설명은 템플릿으로 동작 |

- `.env`는 `.gitignore`에 있어 커밋되지 않습니다. 메신저·스크린샷으로 키를 공유하지 않습니다.
- 허브 키로 데이터를 받으려면 허브에서 해당 데이터를 «프로젝트 담기»해야 합니다 (안 하면 HTTP 403). 지금 담긴 것: 유동인구(583), 버스 이용자(613), 정류소(612).

## 7. 잘 되는지 확인

```powershell
# 허브 데이터 하루치 받기 (호출 7회 정도)
python scripts/hub_fetch.py pop --start 2024-12-01 --end 2024-12-01 --max-calls 10
```

`scripts/hub_fetch.py`와 `.env.example`의 `JEJU_HUB_KEY` 줄은 `feat/hub-fetch` 브랜치가 `develop`에 머지되면 들어옵니다. 그 전에는 그 브랜치에서 확인합니다.

`끝: 1일 저장`이 나오면 됩니다. 받은 파일은 `data/cache/hub/pop/`에 쌓이고 커밋되지 않습니다.

스켈레톤 이후에는 아래도 확인합니다.

```powershell
ruff check .
pytest -m "not golden_llm"
streamlit run app/main.py --server.address 127.0.0.1
```

## 8. 자주 막히는 곳

| 증상 | 해결 |
| --- | --- |
| `git clone`이 Permission denied | `cd C:\` 처럼 쓰기 권한이 있는 곳에서 다시 |
| 허브 API가 HTTP 403 | 허브에서 그 데이터를 «프로젝트 담기» 했는지, 키가 맞는지 |
| 허브 API가 HTTP 500 | `limit`을 100 넘게 줬는지 (최대 100) |
| 하루 호출 한도에 걸림 | 다음 날 같은 명령을 다시 실행 — 받은 날짜는 건너뛰고 이어서 받습니다 |
| 한글이 `?`나 `占쏙옙`으로 나옴 | 5장 `PYTHONUTF8=1` 등록 후 터미널 재시작 |
| `py -3.11`을 못 찾음 | Python 3.11 설치 시 «Add to PATH» 체크, 또는 `winget`으로 다시 설치 |
