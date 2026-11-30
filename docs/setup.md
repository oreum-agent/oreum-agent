# Windows 개발 환경 세팅 가이드

> Git만 설치된 Windows 10/11 PC 기준입니다. 이 순서대로 하면 같은 개발 환경이 됩니다. 노션 «개발환경 세팅 가이드» 페이지와 내용이 같습니다.
>
> 이 문서는 **개발용**입니다. 센터 PC에서 쓰는 제출본은 설치 없이 `start.bat`으로 실행됩니다 (노션 «기술 설계» 9장).

## 0. 한눈에 보기

| 단계 | 할 일 | 관리자 권한 | 재부팅 |
| --- | --- | --- | --- |
| 1 | Git·환경 변수 설정 | 아니요 | 아니요 |
| 2 | uv 설치 | 아니요 | 아니요 (터미널만 다시 열기) |
| 3 | 레포 클론 → `uv sync` | 아니요 | 아니요 |
| 4 | API 키(.env) 넣기 | 아니요 | 아니요 |
| 5 | 실행·테스트 확인 | 아니요 | 아니요 |
| 6 | VS Code 확장 설치 | 아니요 | 아니요 |

도구 버전은 레포에서 관리합니다: Python은 `.python-version`(3.11, 제출본과 같은 버전), 패키지는 `pyproject.toml`·`uv.lock`. **Python을 따로 설치하지 말고 uv가 깔게 두세요.** Docker·DB·Node는 쓰지 않습니다.

## 1. Git·환경 변수 설정

일반 PowerShell에서 실행합니다. **클론하기 전에** 하세요.

```powershell
git config --global core.autocrlf false
git config --global core.longpaths true
git config --global core.quotepath false
setx PYTHONUTF8 1
```

- `autocrlf false`: 레포는 줄바꿈을 LF로 고정합니다(`.gitattributes`). 이미 클론했다면 레포에서 `git add --renormalize .`
- `longpaths true`: 긴 경로 오류를 막습니다.
- `quotepath false`: 한글 파일명이 `\354\235\264`처럼 깨져 보이지 않게 합니다.
- `PYTHONUTF8=1`: Windows 기본 인코딩(cp949) 대신 UTF-8로 한글 파일·로그를 다룹니다. 새 터미널부터 적용됩니다.

커밋 작성자도 한 번 설정합니다.

```powershell
git config --global user.name "이름"
git config --global user.email "깃허브 이메일"
```

## 2. uv 설치

```powershell
winget install -e --id astral-sh.uv
```

터미널을 완전히 닫았다가 다시 열고 `uv --version`이 나오는지 확인합니다 (VS Code를 쓰면 에디터도 재시작).

## 3. 레포 클론 → 설치

경로에 한글·공백이 없는 곳을 권합니다. `C:\Windows\System32`처럼 쓰기 권한이 없는 곳에서는 클론이 실패합니다.

```powershell
cd C:\
git clone https://github.com/oreum-agent/oreum-agent.git
cd oreum-agent
git switch develop
uv sync
```

- 비공개 레포라 첫 클론 때 브라우저로 GitHub 로그인 창이 뜹니다. Organization 초대를 먼저 수락해야 합니다.
- `uv sync`: `.python-version`의 Python 3.11을 내려받고 `.venv`를 만든 뒤 `uv.lock`대로 패키지를 설치합니다 (1분 정도).

## 4. API 키 (.env)

```powershell
Copy-Item .env.example .env
notepad .env
```

| 키 | 어디서 | 없으면 |
| --- | --- | --- |
| `JEJU_HUB_KEY` | 제주데이터허브 → 마이페이지 → 프로젝트 키 | 허브 데이터를 새로 받을 수 없음 (내장 데이터는 쓸 수 있음) |
| `ANTHROPIC_API_KEY` | Claude Console → API Keys | 계획은 폼 모드, 설명은 템플릿으로 동작 |
| `OPENAI_API_KEY` | OpenAI Platform → API keys | 위와 같음. Anthropic·OpenAI 중 하나만 있어도 AI가 켜집니다 |

- `.env`는 절대 커밋하지 않습니다(`.gitignore`). 메신저·스크린샷으로 키를 공유하지 않습니다.
- 허브에서 쓸 데이터를 «프로젝트 담기»해야 받을 수 있습니다 (안 하면 HTTP 403). 지금 담긴 것: 유동인구(583), 버스 이용자(613), 정류소(612).

## 5. 실행·테스트 확인

```powershell
# 허브 데이터 하루치 받기 (호출 7회 정도)
uv run python scripts/hub_fetch.py pop --start 2024-12-01 --end 2024-12-01 --max-calls 10
```

`끝: 1일 저장`이 나오면 됩니다. 받은 파일은 `data/cache/hub/pop/`에 쌓이고 커밋되지 않습니다.

앱과 테스트 (기본 `pytest`는 비용이 드는 `golden_llm`과 오래 걸리는 `golden_full`을 뺍니다):

```powershell
uv run ruff check .
uv run pytest
uv run streamlit run app/main.py --server.address 127.0.0.1   # http://localhost:8501
```

그 밖의 명령:

| 하는 일 | 명령 |
| --- | --- |
| 가상 데이터 다시 만들기 | `uv run python scripts/gen_synthetic.py` |
| 전체 골든 (효과 판정, 약 10분) | `uv run python tests/golden/run_golden.py --reps 200` |
| LLM 골든 (키·비용 필요) | `uv run python tests/golden/run_plan_llm.py --runs 3` |
| 제출 zip 만들기 | `uv run python scripts/build_package.py` |

자주 쓰는 명령·규칙은 [README.md](../README.md), [CONTRIBUTING.md](../CONTRIBUTING.md)를 보세요.

## 6. VS Code 확장 프로그램

레포의 린트·포맷 도구와 맞춰 저장할 때 자동으로 정리되게 하려면 아래를 설치합니다. 확장 탭에서 ID로 검색하거나 `code --install-extension <ID>`로 설치합니다.

| 확장 프로그램 | ID | 용도 |
| --- | --- | --- |
| Python | `ms-python.python` | 실행·디버깅 |
| Pylance | `ms-python.vscode-pylance` | 타입 검사·자동완성 |
| Ruff | `charliermarsh.ruff` | 린트·포맷 (`pyproject.toml`) |
| EditorConfig | `EditorConfig.EditorConfig` | UTF-8·LF 등 `.editorconfig` 적용 |
| YAML | `redhat.vscode-yaml` | `rules.yaml` 편집 |
| Markdown Preview Mermaid (선택) | `bierner.markdown-mermaid` | 문서의 다이어그램 미리보기 |

- 설정에서 «Format On Save»를 켜고 Python 기본 포매터를 Ruff로 둡니다.
- Python 인터프리터는 `.venv`를 고릅니다 (`Ctrl+Shift+P` → «Python: Select Interpreter». `uv sync` 후에 생깁니다).
- 오른쪽 아래 줄바꿈 표시가 LF인지 확인합니다. CRLF면 1장의 `core.autocrlf false`를 확인하세요.

## 7. 트러블슈팅

| 증상 | 해결 |
| --- | --- |
| `git clone`이 Permission denied | `cd C:\`처럼 쓰기 권한이 있는 곳에서 다시 |
| `uv`를 찾을 수 없음 | 터미널(과 VS Code)을 완전히 닫았다 다시 열기. 그래도 안 되면 `winget install`을 다시 |
| Anaconda·Microsoft Store의 python이 잡힘 | `python` 대신 `uv run python`을 씁니다. uv는 `.python-version`의 3.11을 따로 씁니다 |
| 한글이 `?`나 깨진 글자로 나옴 | 1장 `setx PYTHONUTF8 1` 후 터미널 재시작 |
| 경로가 너무 길다는 오류 | 1장 `core.longpaths true`, 레포를 `C:\oreum-agent`처럼 짧은 경로에 |
| 허브 API가 HTTP 403 | 그 데이터를 «프로젝트 담기» 했는지, 키가 맞는지 |
| 허브 API가 HTTP 500 | `limit`을 100 넘게 줬는지 (최대 100) |
| 하루 호출 한도에 걸림 | 다음 날 같은 명령을 다시 실행 — 받은 날짜는 건너뛰고 이어서 받습니다 |
| 줄바꿈 때문에 파일 전체가 바뀐 것으로 나옴 | `git config --global core.autocrlf false` 후 `git add --renormalize .` |
