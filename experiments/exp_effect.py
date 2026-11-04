"""효과 엔진 실험: 시드별 판정 비율. 사용: uv run python experiments/exp_effect.py 크기 반복 [비온날만 0/1] [사전추세]"""

import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from oreum.analysis.effect import Event, estimate_effect, falsify  # noqa: E402
from oreum.data.synthetic import SynthConfig, default_event, make_panel  # noqa: E402
from oreum.rules import default_rules  # noqa: E402

size = float(sys.argv[1])
reps = int(sys.argv[2])
rain_only = len(sys.argv) > 3 and sys.argv[3] == "1"
pretrend = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
R = default_rules()
cfg = SynthConfig()
e = replace(default_event(cfg, size=size), rain_only=rain_only, pretrend=pretrend)
cfg = replace(cfg, effects=(e,))
ev = Event(e.targets, e.start, e.end)
verdicts, effects, pts, ps = Counter(), [], 0, []
t = time.time()
for seed in range(reps):
    sp = make_panel(cfg, seed)
    res = falsify(sp.panel, estimate_effect(sp.panel, ev, R), R, sp.rain)
    verdicts[res.verdict] += 1
    if res.effect_pct is not None:
        effects.append(res.effect_pct)
    if res.pretrend and not res.pretrend.passed:
        pts += 1
    if res.p is not None:
        ps.append(res.p)
print(f"size={size} reps={reps} {time.time() - t:.1f}s")
print(" verdicts", dict(verdicts), " median effect", round(median(effects), 2), " pretrend fail", pts / reps)
print(" p<=0.05", sum(p <= 0.05 for p in ps) / reps, " p<=0.10", sum(p <= 0.10 for p in ps) / reps)
