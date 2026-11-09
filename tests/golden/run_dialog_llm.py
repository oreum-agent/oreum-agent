"""여러 턴 계획 골든셋 — 되묻기에 대본대로 답하며 끝까지 갑니다 (실제 LLM 호출, 비용 있음).

계획 골든셋(run_plan_llm.py)은 첫 질문 한 번만 봐서, 되묻기에 직접 쓴 답·방향을 바꾸는 답·
추천 요청에서 생기는 문제(2026-11-07 «카페 창업에 대해서»)를 잡지 못했습니다. 여기서는:

- hold_after: 이 번째 답을 보낸 뒤에는 제출하지 말고 다시 물어야 함 (몰래 제출 금지)
- expect: 마지막에 제출한 계획 (종류·데이터·지역[·날짜]·거르기 말·제주 전체 기간).
  first_ask_has: 첫 되묻기(질문+선택지)에 들어야 할 말 (예: 가장 최근 해 «2025», 2026-11-09)
- 대본을 다 써도 계속 묻거나 폼으로 넘어가면 실패 (expect.final이 ask_user인 대화는 계속 묻는 게 정답)

데이터 기간은 실제 내장 기간(bundle.coverage)과 오늘 날짜를 쓰고, 앱 기본값처럼 인터넷 보충을 끕니다.
실행: uv run python tests/golden/run_dialog_llm.py --runs 3   (리포트: report_dialog_<프롬프트>.md)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from oreum.data import bundle  # noqa: E402
from oreum.llm import make_client  # noqa: E402
from oreum.pipeline import offline_check  # noqa: E402
from oreum.plan.loop import PlanSession  # noqa: E402
from oreum.rules import load_rules  # noqa: E402
from oreum.spec import series_ids  # noqa: E402
from tests import llm_opts  # noqa: E402

CASES = ROOT / "tests" / "golden" / "dialog_cases.jsonl"
LOG = ROOT / "runs" / "golden_dialog_llm.jsonl"


def judge_plan(exp: dict, d) -> str | None:
    """계획이 기대와 다르면 까닭 한 줄, 맞으면 None."""
    if d.kind not in exp["kind"]:
        return f"종류 {d.kind}"
    if not set(series_ids(d.dataset_ids)) & set(series_ids(exp["dataset_ids"])):  # 판(_v01·_v02)은 같은 계열
        return f"데이터 {d.dataset_ids}"
    if "targets" in exp:
        got = sorted((t.emd_nm, t.start.isoformat(), t.end.isoformat()) for t in d.targets)
        want = exp["targets"]
        if len(got) != len(want):
            return f"지역 {[g[0] for g in got]}"
        for g, w in zip(got, sorted(want), strict=True):
            if g[: len(w)] != tuple(w):
                return f"지역·날짜 {g}"
    if "fetch_range" in exp:
        got = [d.fetch_range.start.isoformat(), d.fetch_range.end.isoformat()]
        if got != exp["fetch_range"]:
            return f"기간 {got}"
    if "commercial" in exp and d.commercial != exp["commercial"]:
        return f"영리 {d.commercial}"
    for word in exp.get("filters", []):
        if not any(word in f.contains for f in d.filters):
            return f"거르기 {[f.contains for f in d.filters]}"
    return None


SAID_CHECK = True  # main에서 --no-said-check로 바꿈


def run_case(client, rules, case: dict, today: date, coverage) -> dict:
    extra = None if case.get("network") else offline_check(rules)  # network: 인터넷 보충을 켠 대화
    s = PlanSession(
        client, rules, today=today, hub_coverage=coverage, extra_check=extra, said_check=SAID_CHECK
    )
    res = s.start(case["question"])
    turns, why = [res.status], None
    want = case["expect"].get("first_ask_has", [])  # 첫 되묻기(질문+선택지)에 들어야 할 말
    if want:
        first = f"{res.ask.question} {' '.join(res.ask.options)}" if res.ask else ""
        lost = [w for w in want if w not in first]
        why = f"첫 되묻기에 {', '.join(lost)} 없음" if lost else None
    for i, reply in enumerate(case["replies"] if why is None else [], start=1):
        if res.status != "ask_user":
            break
        res = s.answer(reply)
        turns.append(res.status)
        if i in case["hold_after"] and res.status == "submitted":
            why = f"{i}번째 답 뒤에 바로 제출함 (다시 물어야 함)"
            break
    if why is not None:
        pass
    elif case["expect"].get("final") == "ask_user":  # 끝까지 애매하면 묻는 게 정답
        why = None if res.status == "ask_user" else f"끝까지 물어야 하는데 {res.status}"
    elif why is None:
        if res.status == "submitted":
            why = judge_plan(case["expect"], res.draft)
        elif res.status == "ask_user":
            why = "대본을 다 써도 계속 물음"
        else:
            why = f"폼으로 넘어감 ({res.reason})"
    rec = {"id": case["id"], "prompt": rules.llm.plan_prompt, "model": rules.llm.model,
           "effort": rules.llm.effort, "said_check": SAID_CHECK,
           "ok": why is None, "why": why, "turns": turns,
           "log": res.log, "tokens": [sum(c.input_tokens for c in res.llm_calls),
                                       sum(c.output_tokens for c in res.llm_calls)]}  # fmt: skip
    if res.ask:
        rec["ask"] = {"question": res.ask.question, "options": res.ask.options}
    if res.draft:
        d = res.draft
        rec["draft"] = {"kind": d.kind, "dataset_ids": d.dataset_ids,
                        "targets": [[t.emd_nm, t.start.isoformat(), t.end.isoformat()] for t in d.targets],
                        "filters": [[f.column, f.contains] for f in d.filters]}  # fmt: skip
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    llm_opts.add(ap)
    args = ap.parse_args()
    client = make_client()
    if client is None:
        sys.exit(".env에 ANTHROPIC_API_KEY가 없습니다")
    rules, opt_tag = llm_opts.apply(load_rules(), args)
    today, coverage = date.today(), bundle.coverage()
    global SAID_CHECK
    SAID_CHECK = not args.no_said_check
    cases = [json.loads(line) for line in CASES.open(encoding="utf-8")]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    rows, total_in, total_out, passed_all = [], 0, 0, 0
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as log:
        for case in cases:
            passed, secs, notes = 0, 0.0, []
            for _ in range(args.runs):
                t = time.perf_counter()
                rec = run_case(client, rules, case, today, coverage)
                secs += time.perf_counter() - t
                log.write(json.dumps(rec, ensure_ascii=False) + "\n")
                passed += rec["ok"]
                total_in += rec["tokens"][0]
                total_out += rec["tokens"][1]
                notes.append("통과" if rec["ok"] else rec["why"])
            passed_all += passed
            n = args.runs
            rows.append(
                f"| {case['id']} | {case['what']} | {passed}/{n} | {secs / n:.1f} | {' / '.join(notes)} |"
            )
            print(rows[-1], flush=True)
    total = len(cases) * args.runs
    head = [
        f"# 여러 턴 계획 골든셋 ({date.today()}, 모델 {rules.llm.model}, 프롬프트 {rules.llm.plan_prompt})",
        "",
        f"반복 {args.runs}회 · 통과 {passed_all}/{total}"
        f" · 데이터 기간 {coverage[0]} ~ {coverage[1]} (실제 내장)"
        f" · 입력 토큰 {total_in:,} · 출력 토큰 {total_out:,}",
        "",
        "| 대화 | 무엇을 보나 | 통과 | 초 | 결과 |",
        "| --- | --- | --- | --- | --- |",
    ]
    print(f"통과 {passed_all}/{total} · 토큰 입력 {total_in:,} · 출력 {total_out:,}")
    if args.only:
        return
    report = (
        ROOT / "tests" / "golden" / f"report_dialog_{rules.llm.plan_prompt.removeprefix('plan.')}{opt_tag}.md"
    )
    report.write_text("\n".join(head + rows) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
