# 개발 컨벤션

오름을 함께 만들 때 지킨 규칙입니다. 대회 기간(2026-11-03 ~ 11-20)에 쓴 문서이고, 실제 진행이 규칙과 달랐던 곳은 1장 끝의 «실제로는»에 적었습니다.

본문에 나오는 노션 문서(«골든셋 설계», «요구사항 명세», 설계 문서)는 팀 내부용이라 공개돼 있지 않습니다.

처음이라면 [docs/setup.md](docs/setup.md)로 개발 환경부터 맞추세요.

## 1. 브랜치 전략 (축소판 Git Flow)

```mermaid
gitGraph
  commit id: "init"
  branch develop
  checkout develop
  commit id: "setup"
  branch "feat/#3-gate-rules"
  checkout "feat/#3-gate-rules"
  commit id: "gate"
  checkout develop
  merge "feat/#3-gate-rules"
  branch "feat/#5-planner"
  checkout "feat/#5-planner"
  commit id: "planner"
  checkout develop
  merge "feat/#5-planner"
  checkout main
  merge develop tag: "v0.1.0"
```

| 브랜치 | 역할 | 분기 → 머지 |
| --- | --- | --- |
| `main` | 제출본 (기본 브랜치) | `develop`에서만 머지 |
| `develop` | 개발 통합 | 작업 브랜치가 모이는 곳 |
| `feat/#이슈-내용` | 기능 개발 | develop → develop |
| `fix/#이슈-내용` | 버그 수정 | develop → develop |
| `docs/#이슈-내용` | 문서·기획서 | develop → develop |
| `hotfix/#이슈-내용` | 제출본 긴급 수정 | main → main, 이후 develop에도 반영 |

브랜치명 예시: `feat/#3-gate-rules`, `fix/#12-cp949-header`, `docs/#20-manual`

이슈 없이 작업할 때는 번호를 빼고 `feat/llm-adapter`처럼 씁니다.

**운영 규칙**

- `main`, `develop`에 직접 push하지 않습니다. PR + 리뷰 1명 + CI 통과가 필수입니다. 무료 플랜이라 GitHub가 막아 주지 않으니 팀이 스스로 지킵니다.
- 작업 브랜치 → develop, develop → main 모두 **Merge commit**으로 합니다 (Squash·Rebase 안 씀). 머지 후 작업 브랜치는 지웁니다.
- main에 머지할 때 버전 태그(`v0.1.0`)를 붙입니다. 문제가 생기면 이전 태그로 되돌립니다. 제출본은 `v1.0.0`.
- 한 이슈에 한 PR, PR은 +1000줄 이내로 합니다. 자동 생성 파일(`uv.lock`, `requirements.lock`)과 데이터 묶음(`data/hub/`, `data/synthetic/`)은 줄 수에서 뺍니다.
- 이슈 없이 시작한 작은 일은 브랜치명에서 번호를 빼도 됩니다.

**실제로는** (2026-11-30에 적음)

- CI는 2026-11-16에 GitHub Actions 무료 분량이 떨어져 꺼졌습니다. 그 뒤로는 같은 검사(시험, 데이터 위치, 키 검사)를 개발 PC에서 돌린 뒤 머지했습니다.
- `main`에는 대회가 끝난 뒤 2026-11-30에 한 번 올렸습니다 (PR #195). 버전 태그는 붙이지 않았습니다.
- 머지한 작업 브랜치를 지우지 않아 그대로 남아 있습니다.
- 이슈는 만들지 않고 PR만 썼습니다. 그래서 브랜치 이름에 이슈 번호가 없습니다.
- +1000줄을 넘긴 PR이 있었습니다. 2026-11-11 점검 뒤 «한 PR에 한 가지» 규칙을 [CLAUDE.md](CLAUDE.md)에 따로 적었습니다.

## 2. 커밋 · PR · 이슈

형식: `type(scope): 무엇을 왜` (요약은 한국어, 50자 안쪽)

| type | 용도 |
| --- | --- |
| `feat` | 기능 추가 |
| `fix` | 버그 수정 |
| `refactor` | 동작 변화 없는 코드 개선 (파일명 변경·삭제 포함) |
| `style` | 포맷·린트만 수정 |
| `docs` | 문서 수정 |
| `test` | 테스트·골든셋 추가·수정 |
| `chore` | 설정·패키지·빌드·패키징 |
| `ci` | GitHub Actions |

| scope | 대상 |
| --- | --- |
| `app` | `app/` 화면 |
| `engine` | `oreum/analysis/`, `oreum/gate/`, `rules.yaml` (판정·반출 점검) |
| `agent` | `oreum/plan/`, `oreum/llm/` (계획 루프·설명·프롬프트) |
| `data` | `oreum/data/`, `scripts/`, `data/` (수집·참조표·묶음·가상 데이터) |
| `report` | `oreum/report/` (그림·보고서·재방문 코드·문구) |
| `infra` | `.github/`, `packaging/` |
| (생략) | 문서 |

예시

```
feat(engine): gate G3 증감률·수준 동시 반출 차단
fix(data): cp949 센터 CSV 헤더 인식 오류 수정
test(engine): E-02 효과 0% 오탐률 골든셋 추가
feat(agent)!: AnalysisPlan 필드 구조 변경
chore(infra): 제출 zip 패키징 스크립트 추가
```

- 큰 호환성 변경(스키마·재방문 코드 비트 구조 등)은 type 뒤에 `!`를 붙입니다.
- 한 커밋에는 한 가지 일만. 서식 정리와 동작 변경을 섞지 않습니다.
- AI 도구로 만든 커밋은 `Co-Authored-By:` 줄을 남깁니다 (대회 규칙: 사용 AI 명시).
- PR·이슈 제목은 커밋과 같은 형식, 접두어는 소문자.
- PR 본문은 템플릿(관련 이슈 `closes #12`, 변경 내용, 확인 방법, 데이터 점검 3개)을 채웁니다. `engine`·`agent` PR은 골든셋 결과를 첨부합니다 (6장).

**AI 리뷰 (CodeRabbit) — 보류**

> 대회 기간에는 레포가 비공개였고, 비공개 레포는 유료라 설치하지 않았습니다. `.coderabbit.yaml`은 남겨 두어, 나중에 앱만 설치하면 아래대로 동작합니다.

- PR을 열면 CodeRabbit이 요약과 줄별 리뷰를 한국어로 답니다. 설정은 `.coderabbit.yaml` (프로젝트 규칙 위반·판정·반출 점검 위주, 데이터 폴더 제외).
- 리뷰 댓글은 반영하거나, 반영하지 않으면 이유를 답글로 남깁니다. 댓글에 `@coderabbitai`를 붙여 질문할 수 있습니다.
- CodeRabbit 리뷰는 사람 리뷰를 대신하지 않습니다. 머지 조건은 그대로 리뷰 1명 + CI 통과입니다.

## 3. 레포 구조

```
oreum-agent/
├─ app/                 # Streamlit 화면 (main.py, launch.py, views/, static/)
├─ oreum/
│  ├─ schema/           # pydantic 모델 (스키마 설계 1:1)
│  ├─ spec/             # spec_dict 로드, search_spec
│  ├─ plan/             # check(plan_check), loop(LLM 루프), form(폼 모드), mask([수치] 가리기)
│  ├─ data/             # hub(보충·한도), bundle, ingest(profile_csv), refs, synthetic, synthetic_center
│  ├─ analysis/         # effect(estimate_effect·falsify·staggered), status(현황·이례성)
│  ├─ gate/             # G1~G6, strip_for_llm·gate_llm(화이트리스트)
│  ├─ report/           # figures, render, revisit, messages
│  ├─ llm/              # make_client, providers(Anthropic·OpenAI), explain, models.yaml, prompts/
│  ├─ keylock.py        # AI·허브 키를 담당자 암호로 잠금
│  └─ pipeline.py       # 화면이 부르는 실행 흐름 (load_panel → analyze → finish)
├─ data/
│  ├─ hub/  ref/  synthetic/   # 레포에 올림
│  └─ cache/                    # 레포 제외
├─ rules.yaml  spec_dict.json
├─ scripts/             # 수집·가공·패키징 (앱이 import하지 않음)
├─ experiments/         # 실험 코드·노트북 (앱이 import하지 않음)
├─ tests/  unit/ golden/ holdout/ fixtures/
├─ packaging/           # start.bat, 불러오는 화면, 가림막 (standalone Python은 scripts/build_package.py가 복사)
└─ docs/
```

## 4. 코드 (Python)

| 대상 | 규칙 | 예시 |
| --- | --- | --- |
| 파일·모듈 | snake_case | `profile_csv.py` |
| 함수·변수 | snake_case | `estimate_effect`, `placebo_count` |
| 클래스 | PascalCase | `AnalysisPlan` |
| 상수 | UPPER_SNAKE_CASE | `HUB_PAGE_LIMIT` |
| pydantic 모델 | 용도 접미사 | `PlanDraft`, `EffectResult`, `GateReport` |
| 도구 함수 | 도구(API) 설계의 이름 그대로 | `search_spec`, `plan_check`, `fetch_hub` |
| 오류 코드 | UPPER_SNAKE_CASE, 도구 설계 9장 | `PER_EMD_ONLY` |
| 테스트 | `test_` + 무엇을 확인하는지 (한국어 가능) | `test_증감률과_수준그림_동시반출_차단` |

**구조 규칙**

- 호출 방향은 화면(`app/`) → 실행 관리 → 도구 한 방향입니다. 도구끼리 서로 부르지 않습니다. 예외는 `render_report`가 `gate`를 부르는 것 하나.
- 입·출력은 `oreum/schema/`의 pydantic 모델입니다. dict를 주고받지 않습니다.
- 숫자 기준값(19, 0.05, 10 미만 등)은 `rules.yaml`에만 둡니다. 값마다 근거(문서 절·출처)를 주석으로 적습니다.
- 화면 문구는 `oreum/report/messages.py` 한 곳에만 둡니다.
- 같은 입력·시드면 같은 출력. 무작위는 `numpy.random.default_rng(seed)`를 인자로 받습니다.
- 주석·docstring·화면 문구는 한국어, 이름은 영어.

도구: ruff(포맷·린트), pytest, uv

## 5. AI (계획 루프·설명)

| 대상 | 규칙 | 이유 |
| --- | --- | --- |
| 프롬프트 | 코드에 문자열로 쓰지 않고 `oreum/llm/prompts/`에 파일로 둡니다 (`plan.v1.md`처럼 버전을 파일명에). 바꾸면 버전을 올리고 PR 리뷰 | 프롬프트 변경은 동작 변경이므로 추적 필요 |
| 모델명 | 코드에 직접 쓰지 않습니다. 기본값은 `rules.yaml`의 `llm.model`, 고를 수 있는 목록(회사·이름·비용)은 `oreum/llm/models.yaml` (테스트로 강제) | 모델 교체가 설정 한 줄 |
| LLM 입력 | `oreum/gate`의 `strip_for_llm`·`gate_llm`(화이트리스트)을 거친 것만. 질문은 `mask_numbers`로 숫자를 가린 뒤 | 센터 데이터가 밖으로 나가지 않게 (테스트로 강제) |
| 샘플링 파라미터 | temperature 등을 보내지 않습니다 | 최신 모델은 400 오류. 재현성은 잠긴 계획으로 보장 |
| 평가 세트 | `tests/golden/`. 모델·프롬프트·`rules.yaml` 변경 PR에 결과 첨부 | 성능이 떨어지는 변경을 머지 전에 확인 |
| 실험 코드 | `experiments/`에 두고 `oreum/`·`app/`에서 import 금지 | 노트북 코드가 제출 코드에 섞이지 않게 |
| 시험 데이터 | 센터 데이터 금지, 가상 데이터만 | 반출 규정 |

## 6. 테스트

| 종류 | 명령 | 언제 |
| --- | --- | --- |
| 단위 테스트 | `uv run pytest tests/unit` | PR마다 CI |
| 빠른 골든셋 | `uv run pytest -m golden_fast` | PR마다 CI |
| 전체 골든셋 | `uv run python tests/golden/run_golden.py --reps 200` | `engine` 변경 후, 제출 전 |
| LLM 골든셋 | `uv run python tests/golden/run_plan_llm.py --runs 3` | `agent` 변경 후 (키 필요, 비용 발생 — 돌리기 전에 팀에 알림) |
| 린트 | `uv run ruff check . && uv run ruff format --check .` | PR마다 CI |

- 판정(`analysis/`)과 반출 점검(`gate/`)은 단위 테스트 없이 머지하지 않습니다.
- 골든셋 ID(E-, G-, P-, S-)와 요구사항 ID(FR-, NFR-)는 노션 «골든셋 설계», «요구사항 명세»를 따릅니다.

## 7. 데이터·보안 (반드시)

- 센터 데이터(반출 가능·불가 모두)는 레포에 올리지 않습니다. 데이터 파일은 `data/hub/`, `data/ref/`, `data/synthetic/`에만 둡니다. CI가 검사합니다.
- `data/cache/`는 커밋하지 않습니다.
- API 키(`JEJU_HUB_KEY`·`ANTHROPIC_API_KEY`·`OPENAI_API_KEY`)는 `.env`에만. 제출 zip을 만들 때 `build_package.py`가 키 모양을 검사합니다. 코드·로그·오류 메시지·스크린샷에 남기지 않습니다. 보여야 하면 앞 4자리만.
- `df.head()`, `print(df)` 같은 데이터 샘플 출력 금지. 로그에는 행 수·기간·해시·스칼라만.

## 8. 문서

- 설계가 바뀌면 노션 설계 문서를 먼저 고치고, PR 본문에 어느 문서를 고쳤는지 적습니다.
- 버전 표기: 앱 `app_version`, `rules.yaml`의 `version`, `spec_dict` 해시. 셋 다 보고서 바닥글에 나옵니다.

## 9. 패키징 (제출 zip)

- zip은 `uv run python scripts/build_package.py`로만 만듭니다. 번호를 손으로 정하지 않습니다.
- 이름은 `oreum-<번호>.zip`(안의 폴더도 `oreum-<번호>/`). 번호는 앱 버전(`app_version`)과 따로, 묶을 때마다 `dist/`의 가장 큰 번호에서 0.1씩 올라갑니다: 0.1 → 0.2 → … → 0.9 → 1.0 → 1.1.
- `dist/`에는 zip을 최근 3개까지만 둡니다. 넘으면 스크립트가 가장 오래된 번호의 zip과 그 폴더를 지웁니다 (예: 0.1~0.3이 있을 때 0.4를 만들면 0.1을 지우고 0.2~0.4만 남음).
- 재시험·제출 기록에는 zip 번호를 함께 적습니다.
