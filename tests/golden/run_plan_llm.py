"""계획 골든셋 LLM 경로 — 실제 Claude API를 부릅니다 (비용 발생, CI에서 돌리지 않음).

문항마다 --runs번 실행해 tests/golden/report_plan_<프롬프트 버전>.md(예: report_plan_v2.md)에
문항별 통과율·도구 호출·수정 횟수·토큰·시간을 씁니다.
통과 기준 (노션 «골든셋 설계» 5.4):
- P-01~P-20: 제출한 계획의 kind·대상 읍면동·데이터·사건 날짜·문제 코드가 기대(form/expect)와 같음
- 되묻기·안내 문항(form이 null) 과 막혀야 하는 문항(expect.ok=false): 계획을 제출하지 않음
실행마다 무엇을 물었고 무엇을 제출했는지는 runs/golden_plan_llm.jsonl에 남깁니다
(레포 제외, 실패 원인 보기용).
실측 (2026-11-04, Haiku 5.5, 90번): 입력 약 30만 · 출력 약 9만 토큰.

사용 예 (.env에 ANTHROPIC_API_KEY 필요):
    uv run python tests/golden/run_plan_llm.py --runs 3
    uv run python tests/golden/run_plan_llm.py --runs 1 --only P-01 P-21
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

from oreum.llm import make_client  # noqa: E402
from oreum.plan.loop import PlanSession  # noqa: E402
from oreum.rules import load_rules  # noqa: E402

CASES = ROOT / "tests" / "golden" / "plan_cases.jsonl"
LOG = ROOT / "runs" / "golden_plan_llm.jsonl"
TODAY = date(2026, 11, 4)  # 문항 날짜는 이 날 기준으로 썼음
FULL_HUB = (date(2019, 1, 1), date(2026, 7, 31))


def judge(case: dict, res) -> bool:
    form, exp = case.get("form"), case.get("expect")
    if form is None or not exp["ok"]:
        return res.status != "submitted"
    if res.status != "submitted":
        return False
    d = res.draft
    want_targets = {(n, s, e) for n, s, e in form["targets"]}
    got_targets = {(t.emd_nm, t.start.isoformat(), t.end.isoformat()) for t in d.targets}
    codes = sorted(p.code for p in res.check.problems)
    want_filters = {(f["column"], f["contains"]) for f in form.get("filters", [])}
    got_filters = {(f.column, f.contains) for f in d.filters}
    return (
        d.kind == form["kind"]
        and set(d.dataset_ids) & set(form["dataset_ids"])
        and got_targets == want_targets
        and (form["kind"] != "islandwide" or [d.fetch_range.start.isoformat(), d.fetch_range.end.isoformat()]
             == form["fetch_range"])
        and codes == sorted(c for c in exp["codes"] if c != "RAIN_MISSING" or not d.rain.use)
        and got_filters == want_filters  # 거르기는 있어야 할 때만 (없어야 하는 문항에 넣으면 실패)
    )  # fmt: skip


def _record(case: dict, res, ok: bool, rules) -> dict:
    """실패 원인을 볼 수 있게 한 번의 실행을 요약합니다 (질문·계획만, 데이터 값 없음)."""
    rec = {"id": case["id"], "prompt": rules.llm.plan_prompt, "ok": ok, "status": res.status,
           "reason": res.reason}  # fmt: skip
    if res.ask:
        rec["ask"] = {"question": res.ask.question, "options": res.ask.options}
    if res.draft:
        d = res.draft
        rec["draft"] = {
            "kind": d.kind,
            "dataset_ids": d.dataset_ids,
            "period": d.period,
            "commercial": d.commercial,
            "targets": [[t.emd_nm, t.start.isoformat(), t.end.isoformat()] for t in d.targets],
            "fetch_range": [d.fetch_range.start.isoformat(), d.fetch_range.end.isoformat()],
            "filters": [[f.column, f.contains] for f in d.filters],
        }
    if res.check:
        rec["codes"] = sorted(p.code for p in res.check.problems)
    rec["log"] = res.log
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    client = make_client()
    if client is None:
        sys.exit(".env에 ANTHROPIC_API_KEY가 없습니다")
    rules = load_rules()
    cases = [json.loads(line) for line in CASES.open(encoding="utf-8")]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]

    rows, total_in, total_out = [], 0, 0
    LOG.parent.mkdir(exist_ok=True)
    log = LOG.open("a", encoding="utf-8")
    for case in cases:
        passed, calls, revs, secs, statuses = 0, 0, 0, 0.0, []
        for _ in range(args.runs):
            t = time.perf_counter()
            res = PlanSession(client, rules, today=TODAY, hub_coverage=FULL_HUB).start(case["question"])
            secs += time.perf_counter() - t
            ok = bool(judge(case, res))
            passed += ok
            log.write(json.dumps(_record(case, res, ok, rules), ensure_ascii=False) + "\n")
            calls += res.tool_calls
            revs += len(res.revisions)
            statuses.append(res.status if res.status != "form_mode" else f"form:{res.reason}")
            total_in += sum(c.input_tokens for c in res.llm_calls)
            total_out += sum(c.output_tokens for c in res.llm_calls)
        n = args.runs
        rows.append(f"| {case['id']} | {passed}/{n} | {calls / n:.1f} | {revs / n:.1f} | {secs / n:.1f} | "
                    f"{', '.join(statuses)} |")  # fmt: skip
        print(rows[-1])

    head = [
        f"# 계획 골든셋 LLM 경로 ({date.today()}, 모델 {rules.llm.model}, 프롬프트 {rules.llm.plan_prompt})",
        "",
        f"반복 {args.runs}회 · 입력 토큰 {total_in:,} · 출력 토큰 {total_out:,}",
        "",
        "| 문항 | 통과 | 도구 호출 | 수정 | 초 | 결과 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    log.close()
    if args.only:  # 일부 문항만 돌리면 전체 리포트를 덮어쓰지 않음 (결과는 위 출력과 실행 기록에)
        print(f"토큰 입력 {total_in:,} · 출력 {total_out:,} (리포트 파일은 그대로)")
        return
    report = ROOT / "tests" / "golden" / f"report_plan_{rules.llm.plan_prompt.removeprefix('plan.')}.md"
    report.write_text("\n".join(head + rows) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
