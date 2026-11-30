"""센터 가상 데이터(data/synthetic/)를 만듭니다. 값은 모두 지어낸 것입니다.

- data/synthetic/center/1-19/  외식업 포스 이용 현황(읍면동) 월별 CSV (센터에서 1달씩 받는 모양)
- data/synthetic/manifest.json  시드·기간·행 수·규모 출처

지역 규모는 내장 허브 유동인구(data/hub/)의 행정동별 일평균을 빌립니다 (데이터 설계 7장).
같은 시드·같은 허브 묶음이면 같은 파일이 나옵니다.

사용 예:
    uv run python scripts/gen_synthetic.py
    uv run python scripts/gen_synthetic.py --start 2024-01 --months 18 --seed 20261120
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oreum.config import SYNTHETIC_DIR  # noqa: E402
from oreum.data import bundle  # noqa: E402
from oreum.data.synthetic_center import POS_ID, write_pos  # noqa: E402
from oreum.rules import load_rules  # noqa: E402


def hub_scales() -> tuple[dict[str, float], str]:
    """행정동별 방문인구 일평균 (내장 허브). 내장 데이터가 없으면 빈 값 → 생성기가 분포에서 뽑음."""
    cov = bundle.coverage()
    if not cov:
        return {}, "로그정규 분포 (내장 허브 없음)"
    pop = bundle.load_pop("pop_visit")
    scales = pop.groupby("emd_cd")["value"].mean().round(2).to_dict()
    return scales, f"내장 허브 유동인구 행정동별 일평균 ({cov[0]}~{cov[1]})"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # 포스는 2025-10에 끝남 (명세의 끝 달). 2025 상반기 현황 + 전년 대비용 12개월이 되게 2024-01부터
    ap.add_argument("--start", default="2024-01", help="첫 달 YYYY-MM")
    ap.add_argument("--months", type=int, default=18)
    ap.add_argument("--seed", type=int, default=None, help="기본: rules.yaml seed")
    ap.add_argument("--out", type=Path, default=SYNTHETIC_DIR)
    args = ap.parse_args()
    seed = load_rules().seed if args.seed is None else args.seed

    scales, scale_source = hub_scales()
    pos_dir = args.out / "center" / "1-19"
    for old in pos_dir.glob("*.csv"):
        old.unlink()
    paths = write_pos(pos_dir, args.start, args.months, seed, scales)
    files = {p.name: sum(1 for _ in p.open(encoding="utf-8")) - 1 for p in paths}

    manifest = {
        "note": "가상 데이터. 센터 명세서(v12)의 칼럼 구조만 따르고 값은 지어낸 것입니다.",
        "generator": "scripts/gen_synthetic.py",
        "seed": seed,
        "scale_source": scale_source,
        "datasets": {
            POS_ID: {"dir": "center/1-19", "start": args.start, "months": args.months, "rows": files},
        },
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{POS_ID}: {len(paths)}개 파일, {sum(files.values())}행 → {pos_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
