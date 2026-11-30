"""사전 추세 기준 비교 실험: comparison(고른 5곳) vs pool(후보 전체 평균). 같은 시드로 두 방식을 돌립니다.

사용: uv run python experiments/exp_pretrend.py [반복 수]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "golden"))

from run_golden import R, single  # noqa: E402

reps = int(sys.argv[1]) if len(sys.argv) > 1 else 200
weak_up = ("strong", "weak")
for basis in sys.argv[2:] or ("comparison", "detrended"):
    rules = R.model_copy(update={"verdict": R.verdict.model_copy(update={"pretrend_basis": basis})})
    runs = {
        "E-01 +25%": [single(0.25, s, rules=rules) for s in range(reps)],
        "E-02 0%": [single(0.0, s, rules=rules) for s in range(reps)],
        "E-02b 고변동": [single(0.0, s, high_var=True, rules=rules) for s in range(reps)],
        "E-04a 추세": [single(0.0, s, pretrend=0.2, rules=rules) for s in range(reps)],
    }
    e1, e2, e2b, e4 = runs.values()
    share = lambda rs, f: sum(map(f, rs)) / len(rs)  # noqa: E731
    print(
        f"{basis:10s} | E-01 약함↑ {share(e1, lambda r: r.verdict in weak_up):.0%}"
        f" | E-02 강함 {share(e2, lambda r: r.verdict == 'strong'):.0%}"
        f" · 사전추세 실패 {share(e2, lambda r: not r.pretrend.passed):.0%}"
        f" | E-02b 강함 {share(e2b, lambda r: r.verdict == 'strong'):.0%}"
        f" | E-04a 판단불가 {share(e4, lambda r: r.verdict == 'undecidable'):.0%}",
        flush=True,
    )
