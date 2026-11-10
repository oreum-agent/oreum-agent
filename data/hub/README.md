# 내장 허브 데이터 (data/hub/)

제주데이터허브 공개 데이터를 행정동·일 합계로 줄여 앱·제출 zip에 함께 넣는 파일입니다. 허브 공개 데이터는 제출물에 넣어도 된다는 운영진 답변을 받았습니다(2026-11).

| 파일 | 내용 |
| --- | --- |
| `pop_daily.csv.gz` | 읍면동 단위 내국인 유동인구(data/583) 행정동·일 합계. 칼럼: date, emd_cd, visit(방문), resident(거주), worker(근무) |
| `rain_daily.csv.gz` | 기상청 ASOS 일강수, 관측소 4곳(제주 184·고산 185·성산 188·서귀포 189). 칼럼: date, stn_id, rain_mm (빈 값 = 강수 없음 0mm) |
| `manifest.json` | 기간, 빠진 날, 검사에서 뺀 날, 행 수 (`pop`·`rain`) |

- 원본은 하루 688행(행정동 43 × 성별 2 × 연령대 8, 2021년 이전 774행)이고, 성별·연령을 합쳐 하루 43행으로 줄였습니다.
- 행 수·행정동 이름·날짜가 맞지 않는 날은 묶음에서 빼고 `manifest.json`의 `rejected`에 적습니다.
- 출처 표기: 제주데이터허브, 읍면동 단위 내국인 유동인구(기간은 manifest.json).
- 강수 출처: 기상청 지상(종관, ASOS) 일자료 조회서비스 (공공데이터포털 Open API). 대회 규칙의 «외부 데이터»로 데이터 활용 명세에 적습니다. 비 온 날(1mm 이상) 민감도 검사에만 쓰고, 센터 PC에서는 부르지 않습니다.

다시 만들기 (원본 캐시 `data/cache/hub/pop/`가 있어야 함):

```powershell
uv run python scripts/hub_fetch.py pop --start 2023-11-01 --end 2026-08-31 --max-calls 950
uv run python scripts/build_hub_bundle.py
```

- 하루 한도(950회, 약 135일치) 안에서 받고 멈춥니다. 같은 명령을 다음 날 다시 실행하면 받은 날은 건너뛰고 이어 받습니다.
  쓴 호출은 `data/cache/hub/quota.json`에 하루치마다 적고, 남은 한도보다 많이 쓰지 않습니다.
- **앞에서부터 받으세요** (`--newest-first` 없이). 묶을 때는 첫날부터 끊기지 않고 이어지는 기간만 넣고
  (7일 넘게 비면 거기서 끊음), 떨어진 날은 캐시에만 둡니다. 화면의 «내장 데이터 기간»은 묶인 기간 그대로입니다.
- 허브의 유동인구는 2026-08-31까지 올라와 있습니다 (2026-11-10 확인, 2026-09-30은 아직 없음).
- 2025년치를 받기 시작한 날: 2026-11-10 (하루 한도로 나눠 받는 중, 쿼터 증량 승인 대기)

강수 다시 만들기 (`.env`에 `DATA_GO_KR_KEY`, 호출 약 32회):

```powershell
uv run python scripts/build_rain_bundle.py --start 2019-01-01
```

읽기: `oreum.data.bundle.load_pop("pop_visit")` → 표준 패널, `coverage()` → (첫날, 마지막 날), `load_rain(start, end)` → 강수, `rain_coverage()`.
