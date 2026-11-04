"""사전 추세 경계(warn_p) 실험: 값마다 검출력·오판. 사용: uv run python experiments/exp_border.py [반복] [warn_p ...]"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "golden"))

from run_golden import R, single  # noqa: E402

reps = int(sys.argv[1]) if len(sys.argv) > 1 else 200
for warn in [float(x) for x in sys.argv[2:]] or [0.0, 0.2]:
    rules = R.model_copy(update={"verdict": R.verdict.model_copy(update={"pretrend_warn_p": warn})})
    out = []
    for name, kw in [("+25%", {"size": 0.25}), ("0%", {"size": 0.0}),
                     ("추세+10%", {"size": 0.0, "pretrend": 0.1}), ("추세+20%", {"size": 0.0, "pretrend": 0.2})]:  # fmt: skip
        size = kw.pop("size")
        c = Counter(single(size, s, rules=rules, **kw).verdict for s in range(reps))
        out.append(f"{name} 효과있음 {(c['strong'] + c['weak']) / reps:.0%}(강함 {c['strong'] / reps:.0%})")
    print(f"warn_p {warn:.2f} | " + " | ".join(out), flush=True)
