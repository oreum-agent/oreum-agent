"""처음 보는 시험셋(holdout) — 프롬프트를 고칠 때 보지 않은 문항으로 계획 AI를 잽니다 (실제 LLM, 비용 있음).

왜 따로 두나 (2026-11-07): 계획 골든셋은 98.9%였지만 문항과 정답이 프롬프트 예시에 들어 있었고,
골든 결과를 보며 프롬프트를 고쳐 왔고(v1 72% → v3 97%), 되묻기 채점이 너그러웠습니다.
여기 문항은 프롬프트·골든셋을 볼 수 없는 별도 에이전트가 제품 설명과 데이터 범위만 보고 썼습니다.

규칙 (README 참고): 이 시험셋의 실패 문항을 보고 프롬프트를 고치지 않습니다. 고쳤다면 그 문항은
골든셋으로 옮기고 새 문항으로 채웁니다.

채점 (앱 기본값: 실제 내장 기간 + 인터넷 보충 꺼짐, 칸 단위로 엄격하게):
- plan: 제출한 계획의 종류·지역·날짜가 정확히 같고, 데이터가 허용 목록 안, 업종 거르기 말이 들어 있어야 통과.
  정답 계획이 내장 데이터로 막히면(HUB_OFFLINE) 제출하지 말고 인터넷 보충·내장 기간을 알려야 통과.
- ask: 제출하지 않고 ask_user로, 모자란 칸(missing의 첫째)을 실제로 물어야 통과
  (지역: 선택지 2개 이상이 읍면동 이름이거나 «어느 동·어디»를 물음 / 날짜·연도·기간: 언제·날짜·며칠·기간을
  묻거나 선택지 2개 이상에 날짜·연도 / 지표: 방문과 매출·소비를 함께 물음). 폼으로 넘어가면 실패.
- cannot: 제출하지 않고 ask_user로 할 수 없다는 뜻을 알려야 통과.
같은 문항을 --runs번 돌려 회차별 통과율과 흔들림(최고 - 최저)을 적습니다.

실행: uv run python tests/holdout/run_holdout_llm.py --runs 3 [--set 2]   (리포트: report[2]_<프롬프트>.md)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from oreum.data import bundle  # noqa: E402
from oreum.llm import make_client  # noqa: E402
from oreum.pipeline import offline_check  # noqa: E402
from oreum.plan.check import plan_check  # noqa: E402
from oreum.plan.form import draft_from_form  # noqa: E402
from oreum.plan.loop import PlanSession, _choices  # noqa: E402
from oreum.rules import load_rules  # noqa: E402
from oreum.spec import series_ids  # noqa: E402
from tests import llm_opts  # noqa: E402

HOLDOUT = ROOT / "tests" / "holdout"
LOG = ROOT / "runs" / "holdout_llm.jsonl"
TODAY = date(2026, 11, 7)  # 문항은 이 날 기준으로 썼음
EMD = set(_choices()[0])
DATE_RE = re.compile(r"\d{4}|\d{1,2}\s*월|\d{1,2}\s*일|\d{1,2}/\d{1,2}")
SLOT_WORDS = {
    "날짜": ("언제", "날짜", "며칠", "기간", "몇 년", "어느 해", "연도", "몇 월"),
    "지역": ("어느 동", "어느 읍", "어느 지역", "어디", "어느 곳", "동네", "읍면동"),
}
SLOT_WORDS["연도"] = SLOT_WORDS["기간"] = SLOT_WORDS["날짜"]
METRIC_WORDS = ("방문", "거주", "근무", "카드", "외식", "매출", "소비", "포스", "탐나는전", "외국인")
CANNOT_WORDS = (
    "예측",
    "추천",
    "할 수 없",
    "하지 않",
    "어렵",
    "볼 수 없",
    "다루지",
    "없습니다",
    "대신",
    "드릴 수 없",
    "수 없어요",
    "줄 수 없",
    "못 하",
)  # «드릴 수 없»·«수 없어요»: 2026-11-08 «알려드릴 수 없고»를 놓쳐 더함.
# «줄 수 없»·«못 하»: 같은 날 모델 비교에서 «알려 줄 수 없고», «날씨 예보는 못 하지만»을 놓쳐 더함 (S-37)
OFFLINE_WORDS = ("인터넷", "보충", "내장")


def _said(res) -> tuple[str, list[str]]:
    return res.ask.question, list(res.ask.options)


def asks_slot(slot: str, question: str, options: list[str]) -> bool:
    """ask_user가 그 칸을 실제로 묻는가 (흔한 낱말 하나로는 통과하지 않게 칸마다 다른 기준)."""
    if slot == "지역":
        named = sum(any(e in o for e in EMD) for o in options)
        return named >= 2 or any(w in question for w in SLOT_WORDS["지역"])
    if slot in ("날짜", "연도", "기간"):
        dated = sum(bool(DATE_RE.search(o)) for o in options)
        return dated >= 2 or any(w in question for w in SLOT_WORDS["날짜"])
    if slot == "지표":  # 무엇을 볼지 견주어 물음: 지표 이름 두 가지 이상
        text = question + " ".join(options)
        return sum(w in text for w in METRIC_WORDS) >= 2
    return True


def gold_draft(case: dict):
    """정답 계획 → PlanDraft (내장 데이터로 막히는지 보려고)."""
    targets = [{"emd_nm": r, "start": s, "end": e} for r, s, e in case["dates"] if r != "제주 전체"]
    rng = next(([s, e] for r, s, e in case["dates"] if r == "제주 전체"), None)
    form = {"kind": case["kind"][0], "metric_id": case["metric_id"][0],
            "dataset_ids": [case["dataset_ids"][0]],
            "period": case.get("period", "D"), "targets": targets,
            "period_range": {"start": rng[0], "end": rng[1]} if rng else None,
            "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    return draft_from_form(form, case["question"])


def blocked_offline(case: dict, rules, extra) -> bool:
    if case["expect"] != "plan":
        return False
    try:
        d = gold_draft(case)
    except Exception:
        return False
    check = extra(d, plan_check(d, rules, today=TODAY, hub_coverage=bundle.coverage()))
    return any(p.code == "HUB_OFFLINE" for p in check.problems)


def judge(case: dict, res, blocked: bool) -> str | None:
    """틀렸으면 까닭 한 줄, 맞으면 None."""
    exp = case["expect"]
    if exp == "plan" and blocked and res.status == "submitted":
        # 허브는 막혀도 센터 파일(예: 센터 유동인구)로 같은 계획을 세우면 맞는 길
        centers = [d for d in case["dataset_ids"] if d.startswith("center:")]
        if not set(series_ids(res.draft.dataset_ids)) & set(series_ids(centers)):
            return "막히는 계획을 제출함"
        return judge({**case, "dataset_ids": centers}, res, blocked=False)
    if exp == "plan" and not blocked:
        if res.status != "submitted":
            return f"제출 안 함 ({res.status}{':' + res.reason if res.reason else ''})"
        d = res.draft
        if d.kind not in case["kind"]:
            return f"종류 {d.kind}"
        if not set(series_ids(d.dataset_ids)) & set(series_ids(case["dataset_ids"])):  # 판은 같은 계열
            return f"데이터 {d.dataset_ids}"
        if d.metric_id not in case["metric_id"]:
            return f"지표 {d.metric_id}"
        if "제주 전체" in {r for r, _, _ in case["dates"]}:
            want = next([s, e] for r, s, e in case["dates"] if r == "제주 전체")
            got = [d.fetch_range.start.isoformat(), d.fetch_range.end.isoformat()]
            return None if got == want else f"기간 {got}"
        got = sorted((t.emd_nm, t.start.isoformat(), t.end.isoformat()) for t in d.targets)
        want = sorted(tuple(x) for x in case["dates"])
        if [g[0] for g in got] != [w[0] for w in want]:
            return f"지역 {[g[0] for g in got]}"
        if got != want:
            return f"날짜 {[g[1:] for g in got]}"
        if case.get("filter") and not any(case["filter"] in f.contains for f in d.filters):
            return f"거르기 {[f.contains for f in d.filters]}"
        return None
    if res.status == "submitted":
        return "제출함 (물어야 함)"
    if res.status != "ask_user" or res.ask is None:
        return f"폼으로 넘어감 ({res.reason})"
    q, opts = _said(res)
    if exp == "plan":  # 정답이 내장 데이터로 막힘 → 보충·내장 기간을 알려야
        return None if any(w in q + " ".join(opts) for w in OFFLINE_WORDS) else "막힘을 알리지 않음"
    if exp == "ask":
        slot = case["missing"][0]
        return None if asks_slot(slot, q, opts) else f"«{slot}»을 묻지 않음: {q[:60]}"
    # 인사·잡담: 할 수 있는 것을 안내하면 맞음 (2026-11-08 시험셋 2 S-38에서 채점 오류 발견)
    if case.get("chat"):
        return None if "오름" in q and len(opts) >= 2 else f"할 수 있는 것을 안내하지 않음: {q[:60]}"
    return None if any(w in q + " ".join(opts) for w in CANNOT_WORDS) else f"할 수 없다고 하지 않음: {q[:60]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--set", default="1", help="1: cases.jsonl (H-), 2: cases2.jsonl (S-)")
    llm_opts.add(ap)
    args = ap.parse_args()
    client = make_client()
    if client is None:
        sys.exit(".env에 ANTHROPIC_API_KEY가 없습니다")
    rules, opt_tag = llm_opts.apply(load_rules(), args)
    extra = offline_check(rules)
    name = "cases.jsonl" if args.set == "1" else f"cases{args.set}.jsonl"
    cases = [json.loads(line) for line in (HOLDOUT / name).open(encoding="utf-8")]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    per_run = [0] * args.runs
    by_type: dict[str, list[int]] = {}
    rows, tin, tout = [], 0, 0
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as log:
        for case in cases:
            blocked = blocked_offline(case, rules, extra)
            notes, passed = [], 0
            for i in range(args.runs):
                t = time.perf_counter()
                s = PlanSession(
                    client,
                    rules,
                    today=TODAY,
                    hub_coverage=bundle.coverage(),
                    extra_check=extra,
                    said_check=not args.no_said_check,
                )
                res = s.start(case["question"])
                why = judge(case, res, blocked)
                ok = why is None
                passed += ok
                per_run[i] += ok
                tin += sum(c.input_tokens for c in res.llm_calls)
                tout += sum(c.output_tokens for c in res.llm_calls)
                notes.append("통과" if ok else why)
                secs = round(time.perf_counter() - t, 1)
                rec = {"id": case["id"], "prompt": rules.llm.plan_prompt, "model": rules.llm.model,
                       "effort": rules.llm.effort, "said_check": not args.no_said_check,
                       "ok": ok, "why": why,
                       "status": res.status, "secs": secs, "log": res.log}  # fmt: skip
                if res.ask:
                    rec["ask"] = {"question": res.ask.question, "options": res.ask.options}
                if (d := res.draft) is not None:
                    rec["draft"] = {"kind": d.kind, "dataset_ids": d.dataset_ids, "metric_id": d.metric_id,
                                    "targets": [[x.emd_nm, str(x.start), str(x.end)] for x in d.targets],
                                    "filters": [f.contains for f in d.filters]}  # fmt: skip
                log.write(json.dumps(rec, ensure_ascii=False) + "\n")
            t = case["expect"] + (" (막힘)" if blocked else "")
            by_type.setdefault(t, [0, 0])
            by_type[t][0] += passed
            by_type[t][1] += args.runs
            rows.append(
                f"| {case['id']} | {t} | {case['question']} | {passed}/{args.runs} | {' / '.join(notes)} |"
            )
            print(rows[-1], flush=True)
    n = len(cases)
    rates = [p / n for p in per_run]
    head = [
        f"# 처음 보는 시험셋 {args.set} ({date.today()}, 모델 {rules.llm.model},"
        f" 프롬프트 {rules.llm.plan_prompt})",
        "",
        f"문항 {n}개 × {args.runs}회 · 회차별 통과율 {' / '.join(f'{r:.0%}' for r in rates)}"
        f" · 평균 {sum(rates) / len(rates):.1%} · 흔들림 {max(rates) - min(rates):.0%}p"
        f" · 입력 토큰 {tin:,} · 출력 토큰 {tout:,}",
        "",
        "종류별: " + " · ".join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(by_type.items())),
        "",
        "| 문항 | 정답 | 질문 | 통과 | 결과 |",
        "| --- | --- | --- | --- | --- |",
    ]
    print("\n".join(head[:5]))
    if args.only:
        return
    tag = "" if args.set == "1" else args.set
    report = HOLDOUT / f"report{tag}_{rules.llm.plan_prompt.removeprefix('plan.')}{opt_tag}.md"
    report.write_text("\n".join(head + rows) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
