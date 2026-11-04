# ruff: noqa: E501  — 골든 사례 표는 한 줄에 한 사례로 둡니다
"""골든셋 E(효과 판정) 전체 실행 → tests/golden/report_effect.md (노션 «골든셋 설계» 3장).

시드를 바꿔 같은 설정을 여러 번 돌려 판정 비율을 셉니다. CI에서는 빠른 골든(tests/unit/test_effect.py)만 돌고,
이 스크립트는 판정 코드나 rules.yaml을 바꾼 뒤, 그리고 제출 전에 손으로 돌립니다.
기본 시험 효과는 +25%(4일)입니다 (2026-11-04 결정: 실제 허브 방문인구의 일별 변동이 약 7.6%라
4일짜리 +15%는 가짜 사건 분포의 약 2σ. +15%의 검출력은 «검출력 표»로 따로 냅니다).
E-08~E-10은 단위 테스트(tests/unit/test_effect.py, test_status.py, test_plan_check.py)로 확인합니다.

사용 예:
    uv run python tests/golden/run_golden.py --reps 200     # 10~20분
    uv run python tests/golden/run_golden.py --reps 20      # 빠르게 훑기
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from oreum.analysis.effect import Event, estimate_effect, estimate_staggered, falsify  # noqa: E402
from oreum.data import refs  # noqa: E402
from oreum.data.synthetic import Effect, SynthConfig, default_event, make_panel  # noqa: E402
from oreum.rules import load_rules  # noqa: E402

REPORT = ROOT / "tests" / "golden" / "report_effect.md"
R = load_rules()
CFG = SynthConfig()
SIZE = 0.25  # 기본 시험 효과
WEAK_UP = ("strong", "weak")


def single(
    size: float, seed: int, *, rain: bool = True, high_var: bool = False, days: int = 4, rules=R, **kw
):
    e = replace(default_event(CFG, size=size), days=days, **kw)
    cfg = replace(CFG, effects=(e,), high_var=e.targets if high_var else ())
    sp = make_panel(cfg, seed)
    ev = Event(e.targets, e.start, e.end)
    return falsify(sp.panel, estimate_effect(sp.panel, ev, rules), rules, sp.rain if rain else None)


def staggered(size: float, seed: int):
    effects = tuple(
        Effect((refs.emd_code(n),), date(2024, m, 1), 30, size)
        for n, m in [("구좌읍", 3), ("성산읍", 4), ("표선면", 5)]
    )
    sp = make_panel(replace(CFG, effects=effects), seed)
    return estimate_staggered(sp.panel, [Event(e.targets, e.start, e.end) for e in effects], R, sp.rain)


def temporal_rules():
    return R.model_copy(update={"placebo": R.placebo.model_copy(update={"spatial_min_n": 100})})


@dataclass
class Case:
    id: str
    what: str
    setting: str
    run: Callable[[int], object]
    judge: Callable[[list], tuple[str, bool]]  # 결과 목록 → (요약, 통과)
    reps_factor: float = 1.0


def share(results, pred) -> float:
    return sum(1 for r in results if pred(r)) / len(results)


def pct(x: float) -> str:
    return f"{x:.0%}"


CASES = [
    Case("E-01", "심은 효과를 찾고 크기를 맞히는가", f"+{SIZE:.0%}, 4일", lambda s: single(SIZE, s),
         lambda rs: (f"추정 중앙값 {median(r.effect_pct for r in rs):.1f}% · 약함 이상 {pct(share(rs, lambda r: r.verdict in WEAK_UP))}",
                     20 <= median(r.effect_pct for r in rs) <= 30 and share(rs, lambda r: r.verdict in WEAK_UP) >= 0.8)),
    Case("E-02a", "효과가 없을 때 속지 않는가 (보통 지역)", "0%", lambda s: single(0.0, s),
         lambda rs: (f"강함 {pct(share(rs, lambda r: r.verdict == 'strong'))}", share(rs, lambda r: r.verdict == "strong") <= 0.08)),
    Case("E-02b", "효과가 없을 때 속지 않는가 (고변동 지역)", "0%, 잡음 3배", lambda s: single(0.0, s, high_var=True),
         lambda rs: (f"강함 {pct(share(rs, lambda r: r.verdict == 'strong'))}", share(rs, lambda r: r.verdict == "strong") <= 0.08)),
    Case("E-03", "줄어드는 효과의 부호", f"−{SIZE:.0%}, 4일", lambda s: single(-SIZE, s),
         lambda rs: (f"부호 음수 {pct(share(rs, lambda r: r.sign == '-'))} · 약함 이상 {pct(share(rs, lambda r: r.verdict in WEAK_UP))}",
                     share(rs, lambda r: r.sign == "-") >= 0.95 and share(rs, lambda r: r.verdict in WEAK_UP) >= 0.8)),
    Case("E-04a", "사전 추세가 어긋나면 판단 불가", "0%, 사건 전 6개월 +20% 추세", lambda s: single(0.0, s, pretrend=0.2),
         lambda rs: (f"판단 불가 {pct(share(rs, lambda r: r.verdict == 'undecidable'))}", share(rs, lambda r: r.verdict == "undecidable") >= 0.8)),
    Case("E-04b", "추세 없는 무효 데이터에서 사전 추세 실패율", "0%", lambda s: single(0.0, s),
         lambda rs: (f"사전 추세 실패 {pct(share(rs, lambda r: r.pretrend is not None and not r.pretrend.passed))}",
                     0.06 <= share(rs, lambda r: r.pretrend is not None and not r.pretrend.passed) <= 0.14)),
    Case("E-05a", "비 온 날에만 효과가 있으면 판정이 내려가는가", f"+{SIZE:.0%}, 비 온 날만", lambda s: single(SIZE, s, rain_only=True),
         lambda rs: (f"강함 {pct(share(rs, lambda r: r.verdict == 'strong'))}", share(rs, lambda r: r.verdict == "strong") <= 0.2)),
    Case("E-05b", "강수 자료가 없으면 «약함» 상한", f"+{SIZE:.0%}, 강수 없음", lambda s: single(SIZE, s, rain=False),
         lambda rs: (f"강함 {pct(share(rs, lambda r: r.verdict == 'strong'))} · RAIN_MISSING {pct(share(rs, lambda r: 'RAIN_MISSING' in r.downgrades or r.verdict == 'undecidable'))}",
                     share(rs, lambda r: r.verdict == "strong") == 0)),
    Case("E-06a", "시차 시행, 효과 없음", "3개 코호트 30일, 0%", lambda s: staggered(0.0, s),
         lambda rs: (f"강함 {pct(share(rs, lambda r: r.verdict == 'strong'))}", share(rs, lambda r: r.verdict == "strong") <= 0.08), 0.25),
    Case("E-06b", "시차 시행, 효과 있음", f"3개 코호트 30일, +{SIZE:.0%}", lambda s: staggered(SIZE, s),
         lambda rs: (f"약함 이상 {pct(share(rs, lambda r: r.verdict in WEAK_UP))}", share(rs, lambda r: r.verdict in WEAK_UP) >= 0.7), 0.25),
    Case("E-07", "공간 N 부족 → 시간 경로", "0%, 14일, 공간 경로 막음", lambda s: single(0.0, s, days=14, rules=temporal_rules()),
         lambda rs: (f"시간 경로 {pct(share(rs, lambda r: r.route == 'temporal'))} · 창 {median(r.n_placebo for r in rs):.0f}개 · 약함 {pct(share(rs, lambda r: r.verdict == 'weak'))} · 강함 {pct(share(rs, lambda r: r.verdict == 'strong'))}",
                     share(rs, lambda r: r.route == "temporal") == 1 and share(rs, lambda r: r.verdict == "strong") == 0
                     and 0.02 <= share(rs, lambda r: r.verdict == "weak") <= 0.14)),
]  # fmt: skip
POWER = [(0.15, 4), (0.25, 4), (0.15, 14), (0.25, 14)]  # 검출력 표 (효과 크기, 사건 일수)
TRENDS = [0.0, 0.1, 0.2, 0.4]  # 사전 추세 표: 효과 0%, 사건 전 6개월 추세 크기


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reps", type=int, default=200)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    rows, power_rows, trend_rows = [], [], []
    for case in CASES:
        if args.only and case.id not in args.only:
            continue
        n = max(10, int(args.reps * case.reps_factor))
        t = time.perf_counter()
        results = [case.run(s) for s in range(n)]
        sec = (time.perf_counter() - t) / n
        summary, ok = case.judge(results)
        rows.append(
            f"| {case.id} | {case.what} | {case.setting} | {n} | {summary} | {'✅' if ok else '❌'} | {sec:.2f} |"
        )
        print(rows[-1], flush=True)
    if not args.only:
        for size, days in POWER:
            rs = [single(size, s, days=days) for s in range(args.reps)]
            power_rows.append(f"| +{size:.0%} | {days}일 | {pct(share(rs, lambda r: r.verdict in WEAK_UP))} | "
                              f"{pct(share(rs, lambda r: r.verdict == 'strong'))} |")  # fmt: skip
            print(power_rows[-1], flush=True)
        for trend in TRENDS:
            rs = [single(0.0, s, pretrend=trend) for s in range(args.reps)]
            trend_rows.append(
                f"| {'없음' if trend == 0 else f'+{trend:.0%}'} | {pct(share(rs, lambda r: r.verdict == 'undecidable'))} | "
                f"{pct(share(rs, lambda r: r.verdict in WEAK_UP))} | {pct(share(rs, lambda r: r.verdict == 'strong'))} | "
                f"{pct(share(rs, lambda r: r.verdict == 'none'))} |"
            )  # fmt: skip
            print(trend_rows[-1], flush=True)
    lines = [
        f"# 골든셋 E — 효과 판정 ({date.today()}, 규칙 v{R.version} {R.hash}, 반복 {args.reps}회)",
        "",
        "기본 설정: 대정읍, 사건 4일, 공간 경로, 강수 자료 있음, 시드 0부터. 시차 시행은 반복의 1/4 (한 번에 가짜 배정 200개).",
        "통과 기준은 노션 «골든셋 설계» 3장, 기본 시험 효과는 +25% (2026-11-04 결정).",
        "",
        "| ID | 무엇을 보나 | 설정 | 반복 | 결과 | 통과 | 1회(초) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *rows,
    ]
    if power_rows:
        lines += [
            "",
            "## 검출력 표 (대정읍, 공간 경로, 강수 있음)",
            "",
            "| 심은 효과 | 사건 길이 | 약함 이상 | 강함 |",
            "| --- | --- | --- | --- |",
            *power_rows,
        ]
    if trend_rows:
        lines += [
            "",
            "## 사전 추세가 있을 때 판정 분포 (행사 효과 0%, 사건 전 6개월 추세)",
            "",
            "| 사건 전 추세 | 판단 불가 (잡아냄) | 잘못된 «효과 있음» (강함+약함) | 그중 강함 | 근거 없음 |",
            "| --- | --- | --- | --- | --- |",
            *trend_rows,
            "",
            "- 서비스에서 위험한 것은 «원래 늘던 동네를 행사 효과라고 말하는 것»(가운데 열)입니다. 추세가 뚜렷하면 잡아내고,",
            "  놓친 경우도 대부분 «근거 없음»으로 나갑니다 (행사 효과가 0이므로 결론은 맞음).",
            "- 완만한 추세(+10%)는 데이터만으로 구분하기 어려워 오판이 추세 없을 때보다 늘어납니다. 사전 추세 p가 0.10~0.20인",
            "  «경계»이면 판정을 한 단계 낮추고 화면에 «행사 전 흐름: 약간 다름»으로 알립니다 (rules.yaml pretrend_warn_p).",
        ]
    lines += [
        "",
        "E-08(경계 사례)·E-09(도 전체)·E-10(읍면동별 조회 R등급)은 단위 테스트로 확인합니다.",
        "",
        "**사전 추세 검사 (E-04a)**: 효과용 비교 지역은 사건 전 경로가 대상과 가까운 곳이라, 대상에 추세가 있으면",
        "같은 추세를 따라가는 지역이 뽑혀 격차에서 추세가 지워집니다 (그 방식만으로는 52%). 그래서 사전 추세 검사에는",
        "추세를 뺀 경로로 따로 고른 비교 지역의 기울기를 함께 봅니다 (rules.yaml verdict.pretrend_basis=combined).",
        "효과 추정은 그대로라 검출력·오탐은 거의 같습니다. 목표 80%에는 못 미쳐 기획서 «한계»에 적습니다.",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
