"""팀원용 센터 시험 CSV 묶음을 만듭니다 (docs/센터_CSV_시험.md). 값은 모두 가상입니다.

- 정상/: 센터 데이터 21종마다 폴더 하나. 달마다 CSV 하나 (센터 화면에서 한 달씩 받는 모양).
- 이상/: 이상 파일 23종. 월 단위는 외식업 포스(1-19), 행정동 코드 이상은 내국인 유동인구(4-10)로 만듭니다.
- README.txt: 폴더마다 앱에서 세울 계획(데이터·지역·기간)과 기대 결과.
- 오름_센터_시험_CSV.zip: 위 폴더를 묶은 것 (팀원에게 보내기용).

사용 예:
    uv run python scripts/gen_center_csv.py               # dist/센터_시험_CSV/
    uv run python scripts/gen_center_csv.py --only 1-07   # 정상 한 종만
    uv run python scripts/gen_center_csv.py --no-zip
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oreum.data.synthetic_center import ANOMALIES, anomaly_fits  # noqa: E402
from oreum.spec import get_spec, metric_label, series_name  # noqa: E402
from tests.center_fixture import TARGET, center_ids, status_plan, write_plan_files  # noqa: E402

OUT = ROOT / "dist" / "센터_시험_CSV"
EXPECT_KO = {
    "block": "분석 전에 막히고 까닭을 알림",
    "note": "알리고 진행 (받기 화면 또는 결과의 «분석 한계»에 표시)",
    "silent": "조용히 처리 (정상 폴더와 결과가 같아야 함)",
}


def _plan_text(ds_id: str, plan) -> str:
    d = get_spec(ds_id)
    t = plan.targets[0]
    return (f"데이터 «{series_name(d)}», 지표 «{metric_label(ds_id, plan.metric_id)}», 현황, "
            f"지역 {TARGET}, 기간 {t.start} ~ {t.end}")  # fmt: skip


def _folder(ds_id: str) -> str:
    d = get_spec(ds_id)
    return f"{ds_id.split(':')[1]}_{d.name_ko.replace(' ', '_').replace('(', '').replace(')', '')}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", nargs="*", help="정상 폴더만 이 번호들로 (예: 1-07 4-10)")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()
    if OUT.exists():
        shutil.rmtree(OUT)
    lines = [
        "오름 센터 시험 CSV (가상 데이터, 값은 모두 지어낸 것)",
        "",
        "쓰는 법: 앱에서 아래 «계획»대로 세운 뒤(AI 질문 또는 입력 폼), «② 받기»에서 폴더 경로를 넣거나",
        "그 폴더의 CSV를 끌어다 놓으세요. 사이드바 «가상 데이터로 미리 보기»는 꺼 두어야 CSV를 읽습니다.",
        "날짜는 데이터마다 다릅니다 (끝난 데이터는 끝난 달까지).",
        "",
        "[정상] 끝까지 분석되고, «분석 한계»에 빼거나 고친 행 이야기가 없어야 합니다.",
    ]
    ids = [i for i in center_ids() if not args.only or i.split(":")[1] in args.only]
    for ds_id in ids:
        plan, check = status_plan(ds_id, months=1)
        folder = OUT / "정상" / _folder(ds_id)
        n = len(write_plan_files(folder, ds_id, plan, check))
        lines.append(f"- 정상/{folder.name}  (파일 {n}개)  계획: {_plan_text(ds_id, plan)}")
        print(f"정상 {ds_id}: {n}개")
    lines += ["", "[이상] 폴더 이름의 기호는 docs/센터_CSV_시험.md 표의 번호입니다."]
    for name, (desc, expect, _phrase, spoil, _fit) in ANOMALIES.items():
        ds_id = "center:4-10" if not anomaly_fits(name, "center:1-19") else "center:1-19"
        plan, check = status_plan(ds_id, months=1)
        folder = OUT / "이상" / f"{name}_{ds_id.split(':')[1]}"
        write_plan_files(folder, ds_id, plan, check)
        spoil(folder, ds_id)
        lines.append(f"- 이상/{folder.name}: {desc} → 기대: {EXPECT_KO[expect]}")
        lines.append(f"    계획: {_plan_text(ds_id, plan)}")
        print(f"이상 {name}")
    (OUT / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    if not args.no_zip:
        zip_path = shutil.make_archive(str(OUT.parent / "오름_센터_시험_CSV"), "zip", OUT.parent, OUT.name)
        print(f"→ {Path(zip_path).relative_to(ROOT)} ({Path(zip_path).stat().st_size / 1e6:.0f}MB)")
    print(f"→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
