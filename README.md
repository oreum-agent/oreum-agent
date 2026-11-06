# 오름 — 제주 사업·행사 효과 판독 AI Agent

「제주 AI·빅데이터 활용 AI Agent 개발 챌린지」 제출작입니다.

"이 행사나 사업 뒤에 이 지역이 정말 달라졌나?"를 한국어로 물으면 Agent가 다음 일을 합니다.

1. 어떤 데이터를 몇 개 파일로 받아야 하는지 계획합니다.
2. 받은 CSV를 비교 지역과 대조해 효과가 있었는지, 근거가 얼마나 강한지 판정합니다.
3. 반출 기준 사전 점검까지 마친 한 장짜리 보고서를 만듭니다.

- 아이디어 전문: [docs/idea.md](docs/idea.md)
- 화면 시안(클릭형, 가상 데이터): [docs/prototype/oreum-prototype.html](docs/prototype/oreum-prototype.html). 내려받아 브라우저로 열면 됩니다.
- 개발 환경 세팅: [docs/setup.md](docs/setup.md)
- 개발 컨벤션: [CONTRIBUTING.md](CONTRIBUTING.md)

## 일정

| 항목 | 날짜 |
| --- | --- |
| 제출 마감 | 2026-11-20(금) 10:00 KST |
| 제출물 | 기획서(15쪽 이내) + 결과물 zip(소스 코드, 실행환경·매뉴얼, 데이터 활용 명세, 결과 설명자료) |

## 센터 PC에서 실행하기 (제출 패키지)

설치하는 프로그램이 없습니다. zip을 **짧은 경로(예: `C:\oreum`)에 풀고** `start.bat`을 더블클릭하면 브라우저(127.0.0.1:8501, 쓰이고 있으면 8502~8510 중 빈 포트)가 열립니다. 경로가 길면 Windows 경로 길이 제한으로 일부 파일이 풀리지 않습니다. 처음 실행은 화면이 뜨기까지 1분 가까이 걸릴 수 있습니다. 관리자 권한·인터넷 없이 실행되고, AI 키가 없으면 입력 폼으로 진행합니다(판정 결과는 같음).

화면 사용법은 zip 안의 [`사용설명서.md`](사용설명서.md)에 있습니다.

| 폴더 | 내용 |
| --- | --- |
| `python/` | Python 3.11.16 독립 실행형 배포판 (python-build-standalone, uv가 설치한 것을 그대로 복사) |
| `lib/` | 실행 패키지 56개. 버전·해시는 `requirements.lock` 그대로 |
| `app/`, `oreum/` | 오름 코드 |
| `data/` | 내장 허브 데이터, 참조표, 가상 데이터 (센터 데이터 없음) |
| `runs/` | 실행 결과(보고서·그림·run.json). 실행하면 생깁니다 |

외부로 나가는 주소는 AI(`api.anthropic.com` 또는 `api.openai.com`, 키가 있을 때만)와 허브 보충(`open.jejudatahub.net`, 설정에서 «인터넷으로 허브 데이터 보충»을 켜고 허브 키가 있을 때만)입니다. 주소 목록은 노션 «도구(API) 설계» 7.3에 있습니다. Streamlit 사용 통계는 껐습니다.

패키지 만들기 (개발 PC, 새로 내려받는 파일 없음):

```powershell
uv export --format requirements-txt --no-dev --no-emit-project -o requirements.lock   # 의존성을 바꿨을 때만
uv run python scripts/build_package.py                                                  # dist/oreum-<번호>.zip
```

패키지 번호는 앱 버전과 따로, 묶을 때마다 `dist/`의 가장 큰 번호에서 0.1씩 올라갑니다 (0.1 → 0.2 → … → 0.9 → 1.0). `dist/`에는 zip을 최근 3개까지만 두고, 넘으면 가장 오래된 번호의 zip과 그 폴더를 스크립트가 지웁니다.

`.env`(키), `data/cache/`, `runs/`, `refdata/`, `tests/`는 넣지 않고, 키 모양 문자열이 있으면 zip을 만들지 않습니다. 기획서 부록의 설치 프로그램 목록은 «Python 3.11.16 (zip에 포함)»과 `requirements.lock` 전문입니다.

## 브랜치 규칙

| 브랜치 | 용도 |
| --- | --- |
| `main` | 제출본. `develop`에서만 PR로 머지합니다 |
| `develop` | 개발 통합 브랜치. 작업 브랜치에서 PR로 머지합니다 |
| `feat/#이슈번호-설명` | 기능 작업 (예: `feat/#3-gate-rules`) |
| `fix/#이슈번호-설명` | 버그 수정 |
| `docs/#이슈번호-설명` | 기획서·문서 작업 |

- 이슈를 먼저 만들고, 이슈 번호로 브랜치를 땁니다.
- `main`과 `develop`에는 직접 push하지 않습니다. 무료 플랜 프라이빗 레포라 GitHub가 막아 주지 않으니 둘이 지킵니다.
- PR은 상대가 한 번 보고 머지합니다.

## 데이터 규칙 (반드시 지킬 것)

센터 데이터 반출 정책을 어기면 결과물을 들고 나갈 수 없습니다. 레포에 올리는 것도 반출입니다.

| 데이터 | 레포에 올려도 되나 | 둘 곳 |
| --- | --- | --- |
| 제주데이터허브 공개 데이터 | 됩니다 (출처 표기) | `data/hub/` |
| 공개 정보로 만든 참조표 (행정동·법정동·인접·관측소 등) | 됩니다 | `data/ref/` |
| 명세 구조를 따른 가상 데이터 | 됩니다 | `data/synthetic/` |
| 데이터 명세 사전 (센터 공개 명세서의 칼럼 정의만, 값 없음) | 됩니다 | `spec_dict.json` (`scripts/build_spec_dict.py`) |
| 센터 데이터 (반출 가능·불가 모두) | **안 됩니다** | 센터 PC 안에서만 |
| API Key | **안 됩니다** | `.env` (`.env.example`만 올림) |

- 위 세 폴더 밖의 CSV는 `.gitignore`로 막고, CI(`security`)에서도 한 번 더 검사합니다.
- 코드에 `df.head()`처럼 데이터 샘플을 출력하는 줄을 남기지 않습니다. 반출 심사에서 걸립니다.
- 커밋에 API Key가 들어가면 CI의 gitleaks 검사가 실패합니다.

## 권리 표기

이 프로젝트는 「제주 AI·빅데이터 활용 AI Agent 개발 챌린지」 제출작입니다. 대회 동의사항에 따라 제출물은 제주빅데이터센터에 비독점적으로 이용 허락되며, 대회 후 계속 개발하거나 다른 용도로 쓸 때도 이 표기를 함께 남깁니다.

- 데이터 출처: 제주데이터허브(공개 데이터), 제주빅데이터센터(명세서 구조를 따른 가상 데이터)
- 사용 AI: Anthropic Claude (계획·설명 단계), 개발 도구 Claude Code
- 화면 글꼴: Pretendard 1.3.9 (Kil Hyung-jin, SIL Open Font License 1.1) — `app/static/fonts/`, 라이선스 전문은 `Pretendard-LICENSE.txt`
- AI 모델별 역할, 데이터별 이용 조건, 오픈소스 패키지 전체와 라이선스는 [`출처와_라이선스.md`](출처와_라이선스.md)에 있습니다. 패키지를 바꾸면 `uv run python scripts/build_notice.py`로 표를 다시 만듭니다.
