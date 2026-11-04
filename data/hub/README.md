# 동봉 허브 데이터 (data/hub/)

제주데이터허브 공개 데이터를 행정동·일 합계로 줄여 앱·제출 zip에 함께 넣는 파일입니다. 허브 공개 데이터는 제출물에 넣어도 된다는 운영진 답변을 받았습니다(2026-11).

| 파일 | 내용 |
| --- | --- |
| `pop_daily.csv.gz` | 읍면동 단위 내국인 유동인구(data/583) 행정동·일 합계. 칼럼: date, emd_cd, visit(방문), resident(거주), worker(근무) |
| `manifest.json` | 기간, 빠진 날, 검사에서 뺀 날, 행 수 |

- 원본은 하루 688행(행정동 43 × 성별 2 × 연령대 8, 2021년 이전 774행)이고, 성별·연령을 합쳐 하루 43행으로 줄였습니다.
- 행 수·행정동 이름·날짜가 맞지 않는 날은 묶음에서 빼고 `manifest.json`의 `rejected`에 적습니다.
- 출처 표기: 제주데이터허브, 읍면동 단위 내국인 유동인구(기간은 manifest.json).

다시 만들기 (원본 캐시 `data/cache/hub/pop/`가 있어야 함):

```powershell
uv run python scripts/hub_fetch.py pop --start 2023-11-01 --end 2024-12-31 --max-calls 950 --newest-first
uv run python scripts/build_hub_bundle.py
```

읽기: `oreum.data.bundle.load_pop("pop_visit")` → 표준 패널, `coverage()` → (첫날, 마지막 날).
