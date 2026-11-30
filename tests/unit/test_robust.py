"""다르게 해 봐도 같은가 (민감도, 고도화 6). 판정 규칙은 그대로, 입력만 바꿔 다시 판정."""

from oreum.analysis.effect import Event, estimate_effect, falsify
from oreum.analysis.robust import agreement, robustness
from oreum.data.synthetic import SynthConfig, default_event, make_panel
from oreum.rules import default_rules

R = default_rules()


def _case(size: float):
    cfg = SynthConfig()
    e = default_event(cfg, size=size)
    sp = make_panel(SynthConfig(effects=(e,)), 0)
    ev = Event(e.targets, e.start, e.end)
    return sp, ev, falsify(sp.panel, estimate_effect(sp.panel, ev, R), R, sp.rain)


def test_비교_지역_빼기와_사건_기간_바꾸기를_모두_해_본다():
    sp, ev, base = _case(0.4)
    vs = robustness(sp.panel, ev, base, R, sp.rain)
    labels = [v.label for v in vs]
    assert sum(v.startswith("비교 지역에서") for v in labels) == min(5, len(base.comparison))
    assert {"하루 일찍 시작", "하루 더 길게", "하루 늦게 시작"} <= set(labels)
    same, n = agreement(base, vs)
    assert n == len(vs) and 0 <= same <= n


def test_뺀_지역은_다시_비교_지역으로_뽑히지_않는다():
    sp, ev, base = _case(0.4)
    drop = base.comparison[0].emd_cd
    p = sp.panel[sp.panel["emd_cd"] != drop]
    again = falsify(p, estimate_effect(p, ev, R), R, sp.rain)
    assert drop not in {c.emd_cd for c in again.comparison}


def test_판단_불가면_견주지_않는다():
    sp, ev, base = _case(0.4)
    und = base.model_copy(update={"verdict": "undecidable", "undecidable_reasons": ["PRETREND_FAIL"]})
    assert robustness(sp.panel, ev, und, R, sp.rain) == []
