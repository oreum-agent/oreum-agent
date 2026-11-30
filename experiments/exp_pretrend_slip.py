"""사전 추세가 있을 때 판정 분포 (놓친 경우가 어떤 판정으로 나가는지). 사용: uv run python experiments/exp_pretrend_slip.py [반복] [추세]"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "golden"))

from run_golden import R, single  # noqa: E402

reps = int(sys.argv[1]) if len(sys.argv) > 1 else 200
for trend in [float(x) for x in sys.argv[2:]] or [0.1, 0.2, 0.4]:
    rs = [single(0.0, s, pretrend=trend) for s in range(reps)]
    c = Counter(r.verdict for r in rs)
    print(f"추세 +{trend:.0%}: " + " · ".join(f"{k} {c[k] / reps:.0%}" for k in ("undecidable", "strong", "weak", "none")), flush=True)
