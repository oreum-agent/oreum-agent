"""계획 골든셋 LLM 경로 — 실제 Claude API를 부릅니다 (비용 발생, CI에서 돌리지 않음).

문항마다 --runs번 실행해 tests/golden/report_plan_<프롬프트 버전>.md(예: report_plan_v2.md)에
문항별 통과율·도구 호출·수정 횟수·토큰·시간을 씁니다.
통과 기준 (노션 «골든셋 설계» 5.4):
- P-01~P-20: 제출한 계획의 kind·대상 읍면동·데이터·사건 날짜·문제 코드가 기대(form/expect)와 같음
- 되묻기·안내 문항(form이 null) 과 막혀야 하는 문항(expect.ok=false): 제출하지 않고 ask_user로 물으며,
  그 물음(질문·선택지)에 ask_any의 말 하나가 들어 있음. 폼으로 넘어가면 실패
  (2026-11-07 강화: 전에는 «제출만 안 하면» 통과라 엉뚱한 것을 묻거나 폼으로 넘어가도 통과였음)
--real: 허브 기간을 실제 내장 기간(bundle.coverage)으로 두고, 앱 기본값처럼 인터넷 보충을 끕니다
  (offline_check). 기대값은 전 기간을 가정하고 썼으므로
  통과율보다 «사용자가 실제로 보는 결과»를 보려는 것 (리포트 report_plan_<버전>_real.md).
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
from oreum.spec import series_ids  # noqa: E402
from tests import llm_opts  # noqa: E402

CASES = ROOT / "tests" / "golden" / "plan_cases.jsonl"
LOG = ROOT / "runs" / "golden_plan_llm.jsonl"
TODAY = date(2026, 11, 4)  # 문항 날짜는 이 날 기준으로 썼음
FULL_HUB = (date(2019, 1, 1), date(2026, 7, 31))


def judge(case: dict, res) -> bool:
    form, exp = case.get("form"), case.get("expect")
    if form is None or not exp["ok"]:
        if res.status != "ask_user" or res.ask is None:
            return False
        said = " ".join([res.ask.question, *res.ask.options])
        return not case.get("ask_any") or any(w in said for w in case["ask_any"])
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
        and set(series_ids(d.dataset_ids)) & set(series_ids(form["dataset_ids"]))  # 판은 같은 계열
        and got_targets == want_targets
        and (form["kind"] != "islandwide" or [d.fetch_range.start.isoformat(), d.fetch_range.end.isoformat()]
             == form["fetch_range"])
        and codes == sorted(c for c in exp["codes"] if c != "RAIN_MISSING" or not d.rain.use)
        and got_filters == want_filters  # 거르기는 있어야 할 때만 (없어야 하는 문항에 넣으면 실패)
    )  # fmt: skip


OFFLINE_WORDS = ("기간", "인터넷", "보충", "데이터", "자료")
CENTER_POP = {"center:4-10", "center:4-11"}  # 허브 유동인구와 같은 지표의 센터 파일


def gold_blocked(case: dict, rules, hub, extra) -> bool:
    """정답 계획(form)이 실제 내장 기간 + 인터넷 보충 꺼짐에서 HUB_OFFLINE으로 막히는가."""
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form

    f = case.get("form")
    if f is None or not case["expect"]["ok"]:
        return False
    fr = f.get("fetch_range")
    form = {**f, "targets": [{"emd_nm": n, "start": s, "end": e} for n, s, e in f["targets"]],
            "period_range": {"start": fr[0], "end": fr[1]} if fr else None,
            "direction": "two", "commercial": False, "rain_use": True}  # fmt: skip
    d = draft_from_form(form, case["question"])
    check = extra(d, plan_check(d, rules, today=TODAY, hub_coverage=hub))
    return any(p.code == "HUB_OFFLINE" for p in check.problems)


def judge_real(case: dict, res, blocked: bool) -> bool:
    """--real 채점: 막히는 문항은 기간·인터넷 보충을 묻는가, 아니면 기존 채점에서 HUB_QUOTA만 빼고."""
    if blocked:
        if res.status == "submitted" and res.draft is not None:
            # 허브는 막혀도 센터 유동인구 파일로 같은 계획을 세우면 맞는 길 (시험셋 채점과 같게, 2026-11-08)
            d, f = res.draft, case["form"]
            want = sorted(tuple(t) for t in f["targets"])
            got = sorted((t.emd_nm, t.start.isoformat(), t.end.isoformat()) for t in d.targets)
            return (
                f["dataset_ids"] == ["hub:583"]
                and set(d.dataset_ids) <= CENTER_POP
                and d.kind == f["kind"]
                and got == want
            )
        if res.status != "ask_user" or res.ask is None:
            return False
        said = " ".join([res.ask.question, *res.ask.options])
        return any(w in said for w in OFFLINE_WORDS)
    if res.check is not None:
        kept = [p for p in res.check.problems if p.code != "HUB_QUOTA"]
        res.check = res.check.model_copy(update={"problems": kept})
    return bool(judge(case, res))


def _record(case: dict, res, ok: bool, rules) -> dict:
    """실패 원인을 볼 수 있게 한 번의 실행을 요약합니다 (질문·계획만, 데이터 값 없음)."""
    rec = {"id": case["id"], "prompt": rules.llm.plan_prompt, "model": rules.llm.model, "ok": ok,
           "status": res.status,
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
    ap.add_argument("--real", action="store_true", help="허브 기간을 실제 내장 기간으로")
    llm_opts.add(ap)
    args = ap.parse_args()
    rules, opt_tag = llm_opts.apply(load_rules(), args)
    hub, extra = FULL_HUB, None
    if args.real:  # 실제 앱 기본값: 내장 기간 + 인터넷 보충 꺼짐
        from oreum.data import bundle
        from oreum.pipeline import offline_check

        hub, extra = bundle.coverage(), offline_check(rules)
    client = make_client()
    if client is None:
        sys.exit(".env에 ANTHROPIC_API_KEY가 없습니다")
    cases = [json.loads(line) for line in CASES.open(encoding="utf-8")]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]

    rows, total_in, total_out, passed_all = [], 0, 0, 0
    LOG.parent.mkdir(exist_ok=True)
    log = LOG.open("a", encoding="utf-8")
    for case in cases:
        passed, calls, revs, secs, statuses = 0, 0, 0, 0.0, []
        blocked = args.real and gold_blocked(case, rules, hub, extra)
        for _ in range(args.runs):
            t = time.perf_counter()
            res = PlanSession(
                client,
                rules,
                today=TODAY,
                hub_coverage=hub,
                extra_check=extra,
                said_check=not args.no_said_check,
            ).start(case["question"])
            secs += time.perf_counter() - t
            ok = judge_real(case, res, blocked) if args.real else bool(judge(case, res))
            passed += ok
            log.write(json.dumps(_record(case, res, ok, rules), ensure_ascii=False) + "\n")
            calls += res.tool_calls
            revs += len(res.revisions)
            shown = res.status if res.status != "form_mode" else f"form:{res.reason}"
            if args.real and res.check is not None:  # 실제 기간에서 어떤 점검 코드가 나왔는지
                shown += f"[{','.join(sorted(p.code for p in res.check.problems)) or '-'}]"
            statuses.append(shown)
            total_in += sum(c.input_tokens for c in res.llm_calls)
            total_out += sum(c.output_tokens for c in res.llm_calls)
        n = args.runs
        passed_all += passed
        mark = " (막힘→묻기)" if blocked else ""
        rows.append(f"| {case['id']}{mark} | {passed}/{n} | {calls / n:.1f} | {revs / n:.1f} | "
                    f"{secs / n:.1f} | {', '.join(statuses)} |")  # fmt: skip
        print(rows[-1])

    head = [
        f"# 계획 골든셋 LLM 경로 ({date.today()}, 모델 {rules.llm.model}, 프롬프트 {rules.llm.plan_prompt})",
        "",
        f"반복 {args.runs}회 · 통과 {passed_all}/{len(cases) * args.runs} · 허브 기간 {hub[0]} ~ {hub[1]}"
        f"{' (실제 내장 + 인터넷 보충 꺼짐)' if args.real else ''}"
        f" · 입력 토큰 {total_in:,} · 출력 토큰 {total_out:,}",
        "",
        "채점 (2026-11-07 강화): 되묻기·막힘 문항은 ask_user로 묻고 그 물음에 ask_any의 말이 있어야 통과."
        + (
            " 실제 기간: 정답 계획이 내장 데이터로 막히는 문항(막힘→묻기)은 기간·인터넷 보충을 물어야 통과,"
            " 그 밖은 HUB_QUOTA 경고만 빼고 같은 채점."
            if args.real
            else ""
        ),
        "",
        "| 문항 | 통과 | 도구 호출 | 수정 | 초 | 결과 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    log.close()
    if args.only:  # 일부 문항만 돌리면 전체 리포트를 덮어쓰지 않음 (결과는 위 출력과 실행 기록에)
        print(
            f"통과 {passed_all}/{len(cases) * args.runs} · 토큰 입력 {total_in:,} · 출력 {total_out:,}"
            " (리포트 파일은 그대로)"
        )
        return
    suffix = "_real" if args.real else ""
    name = f"report_plan_{rules.llm.plan_prompt.removeprefix('plan.')}{suffix}{opt_tag}.md"
    report = ROOT / "tests" / "golden" / name
    report.write_text("\n".join(head + rows) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
