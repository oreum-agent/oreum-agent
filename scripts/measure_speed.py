"""NFR-04 응답 속도 실측: 시작·분석·보고서 단계 시간을 재서 docs/속도_실측.md에 씁니다.

목표 (요구사항 NFR-04): 시작 10초 · 계획 20초 · 분석 30초 · 보고서 10초.
분석·보고서는 AI를 끈 채로 잽니다(비용 없음). 계획 단계는 AI를 불러야 해서 --plan N을 줄 때만 실제 AI로
N번 재고(비용 발생, 기본 모델 rules.yaml llm.model), 주지 않으면 실제 앱의 실행 기록
(runs/*/run.json의 timings.plan)이 있을 때 그 값을 모아 적습니다.

    uv run python scripts/measure_speed.py              # 분석·보고서 5회씩 + 시작 3회 (개발 환경)
    uv run python scripts/measure_speed.py --package dist/oreum-<번호>   # 시작 시간을 제출 패키지로
    uv run python scripts/measure_speed.py --no-start          # 시작은 빼고
    uv run python scripts/measure_speed.py --plan 30           # AI 계획 30번 (키 필요, 비용 발생)
    uv run python scripts/measure_speed.py --ai-report 5       # AI 설명 문장 보고서, 사례마다 5번 (비용 발생)

- 분석 = 데이터 읽기 + 효과 판정 + 민감도 + 현황 (화면의 «분석 실행»)
- 보고서 = 설명 문장 + 보고서·그림 쓰기 (화면의 «보고서 만들기»)
- 시작 = start.bat이 부르는 app/launch.py를 띄운 때부터 오름 서버가 그림(oreum-ping.png)을 내줄 때까지.
  첫 화면 그리기(브라우저가 붙은 뒤 main.py 실행)는 들어가지 않습니다.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oreum.data.ingest import profile_csv  # noqa: E402
from oreum.pipeline import analyze, finish  # noqa: E402
from oreum.plan.check import plan_check  # noqa: E402
from oreum.plan.form import draft_from_form  # noqa: E402
from oreum.rules import default_rules  # noqa: E402

OUT = ROOT / "docs" / "속도_실측.md"
TARGETS = {"시작": 10.0, "계획": 20.0, "분석": 30.0, "보고서": 10.0}
ANALYZE_STAGES = ("load", "effect", "robust", "status")
REPORT_STAGES = ("explain", "render")

# 화면의 «추천 사례»와 같은 세 가지 (app/views/ask.py PRESETS)
SCENARIOS = {
    "방어축제 (효과 판정, 내장 허브 데이터)": {
        "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
        "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
    },
    "애월 추석 연휴 (효과 판정, 내장 허브 데이터)": {
        "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
        "targets": [{"emd_nm": "애월읍", "start": "2024-09-14", "end": "2024-09-18"}],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
    },
    "애월 외식업 현황 (센터 CSV 폴더 읽기, 가상 센터 데이터)": {
        "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
        # 포스 자료는 2025-10까지 (추천 카드와 같은 기간. 2026년 상반기로 두었더니 자료가 없어 멈췄음)
        "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-06-30"}],
    },
}  # fmt: skip
CENTER_FOLDER = ROOT / "data" / "synthetic" / "center" / "1-19"
# AI 계획 측정 질문 (추천 사례와 같은 내용을 사용자가 말로 묻는 모양)
PLAN_QUESTIONS = [
    "2024년 최남단 방어축제가 대정읍 방문객을 늘렸나요?",
    "애월읍 외식업 매출이 2026년 상반기에 어땠나요?",
    "2024년 추석 연휴에 애월읍 방문객이 평소보다 많았나요?",
]


def measure_plan(n: int) -> list[dict]:
    """실제 AI로 계획 루프를 n번 돌려 첫 응답(계획 제출·되묻기·폼으로 넘김)까지 걸린 시간을 잽니다."""
    from oreum.llm import make_client, provider_of
    from oreum.plan.loop import PlanSession

    rules = default_rules()
    client = make_client(provider_of(rules.llm.model))
    if client is None:
        raise SystemExit("AI 키가 없어 계획 단계를 잴 수 없습니다 (.env 확인).")
    out = []
    for i in range(n):
        q = PLAN_QUESTIONS[i % len(PLAN_QUESTIONS)]
        t0 = time.perf_counter()
        res = PlanSession(client, rules).start(q)
        sec = time.perf_counter() - t0
        tokens = sum(c.input_tokens + c.output_tokens for c in res.llm_calls)
        out.append({"question": q, "seconds": sec, "status": res.status, "tool_calls": res.tool_calls,
                    "llm_calls": len(res.llm_calls), "tokens": tokens})  # fmt: skip
        print(f"  계획 {i + 1}회: {sec:.1f}초, {res.status}, 도구 {res.tool_calls}번, 토큰 {tokens}")
    return out


def run_once(form: dict, runs_dir: Path, i: int) -> tuple[float, float, dict[str, float]]:
    """한 번 분석하고 보고서까지. (분석 초, 보고서 초, 단계별 초)."""
    rules = default_rules()
    draft = draft_from_form(form, "(속도 측정)")
    check = plan_check(draft, rules)
    manifest = profile_csv(CENTER_FOLDER, draft, check) if check.files.manual else None
    t0 = time.perf_counter()
    a = analyze(draft, check, rules, manifest=manifest)
    t1 = time.perf_counter()
    finish(a, rules, runs_dir=runs_dir, run_id=f"speed_{i}")
    t2 = time.perf_counter()
    rec = json.loads((runs_dir / f"speed_{i}" / "run.json").read_text(encoding="utf-8"))
    return t1 - t0, t2 - t1, rec.get("timings", {})


def measure_runs(repeat: int) -> list[dict]:
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        runs_dir = Path(tmp)
        n = 0
        for name, form in SCENARIOS.items():
            rows = []
            for _ in range(repeat):
                n += 1
                rows.append(run_once(form, runs_dir, n))
                print(f"  {name}: 분석 {rows[-1][0]:.2f}초, 보고서 {rows[-1][1]:.2f}초")
            stages = {k: [r[2].get(k, 0.0) for r in rows] for k in (*ANALYZE_STAGES, *REPORT_STAGES)}
            out.append({"name": name, "analyze": [r[0] for r in rows], "report": [r[1] for r in rows],
                        "stages": stages})  # fmt: skip
    return out


def measure_ai_report(repeat: int) -> list[dict]:
    """AI가 설명 문장을 쓰는 보고서 만들기를 사례마다 repeat번 (비용 발생). 분석은 사례마다 한 번만."""
    from oreum.llm import make_client, provider_of

    rules = default_rules()
    client = make_client(provider_of(rules.llm.model))
    if client is None:
        raise SystemExit("AI 키가 없어 AI 설명 문장을 잴 수 없습니다 (.env 확인).")
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        runs_dir = Path(tmp)
        n = 0
        for name, form in SCENARIOS.items():
            draft = draft_from_form(form, "(속도 측정)")
            check = plan_check(draft, rules)
            manifest = profile_csv(CENTER_FOLDER, draft, check) if check.files.manual else None
            a = analyze(draft, check, rules, manifest=manifest)
            for _ in range(repeat):
                n += 1
                t0 = time.perf_counter()
                res, _ = finish(a, rules, runs_dir=runs_dir, run_id=f"ai_{n}", client=client)
                sec = time.perf_counter() - t0
                ex = res.explanation
                calls = ex.llm_calls if ex else []
                out.append({"name": name, "seconds": sec, "source": ex.source if ex else "template",
                            "reason": ex.reason if ex else None,
                            "tokens": sum(c.input_tokens + c.output_tokens for c in calls)})  # fmt: skip
                r = out[-1]
                print(f"  {name}: 보고서 {sec:.1f}초, 설명 {r['source']}, 토큰 {r['tokens']}")
    return out


def _wait_port(proc: subprocess.Popen, timeout: float) -> int | None:
    """launch.py가 찍는 «주소: http://127.0.0.1:PORT» 줄에서 포트를 읽습니다."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                return None
            continue
        if m := re.search(r"127\.0\.0\.1:(\d+)", line):
            return int(m.group(1))
    return None


def measure_start(python: Path, app_root: Path, repeat: int, timeout: float = 120.0) -> list[float]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "PYTHONUNBUFFERED": "1"}
    if (app_root / "lib").is_dir():  # 제출 패키지: start.bat과 같은 경로 설정
        env["PYTHONPATH"] = f"{app_root / 'lib'};{app_root}"
    times = []
    for i in range(repeat):
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            [str(python), str(app_root / "app" / "launch.py")], cwd=app_root, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        try:
            port = _wait_port(proc, timeout)
            if port is None:
                raise SystemExit("오름 서버 주소를 읽지 못했습니다 (launch.py 출력 확인).")
            url = f"http://127.0.0.1:{port}/app/static/oreum-ping.png"
            while time.perf_counter() - t0 < timeout:
                try:
                    with urllib.request.urlopen(url, timeout=1) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise SystemExit("시간 안에 오름 서버가 뜨지 않았습니다.")
            times.append(time.perf_counter() - t0)
            print(f"  시작 {i + 1}회: {times[-1]:.1f}초 (포트 {port})")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            proc.wait(timeout=10)
    return times


def plan_times() -> list[float]:
    """실제 앱에서 AI로 계획을 세운 실행 기록의 계획 시간 (runs/*/run.json)."""
    out = []
    for f in sorted((ROOT / "runs").glob("*/run.json")):
        try:
            t = json.loads(f.read_text(encoding="utf-8")).get("timings", {}).get("plan")
        except (OSError, json.JSONDecodeError):
            continue
        if t:
            out.append(float(t))
    return out


def _fmt(xs: list[float]) -> str:
    if not xs:
        return "—"
    return f"{statistics.median(xs):.1f}초 (최대 {max(xs):.1f}초, {len(xs)}회)"


def _ok(xs: list[float], target: float) -> str:
    if not xs:
        return "재지 않음"
    return "충족" if max(xs) <= target else "넘음"


def _os_name() -> str:
    """platform.release()는 Windows 11도 «10»으로 알려 줘서 빌드 번호로 가립니다."""
    if platform.system() == "Windows":
        build = int(platform.version().split(".")[-1] or 0)
        return f"Windows {'11' if build >= 22000 else '10'} (빌드 {build})"
    return f"{platform.system()} {platform.release()}"


STATUS_KO = {"submitted": "계획 제출", "ask_user": "되묻기", "form_mode": "입력 폼으로 넘김"}


def _counts(rows: list[dict], key: str, names: dict[str, str]) -> str:
    """결과 종류별 횟수 (예: «계획 제출 10번»)."""
    seen: dict[str, int] = {}
    for r in rows:
        seen[r[key]] = seen.get(r[key], 0) + 1
    return ", ".join(f"{names.get(k, k)} {v}번" for k, v in seen.items())


def _over(xs: list[float], target: float) -> str:
    """목표를 넘은 횟수와, 한 번도 넘지 않았을 때 넘는 비율의 95% 상한(3의 법칙: 3/n)."""
    over = sum(x > target for x in xs)
    if over:
        return f"{len(xs)}번 중 {over}번 넘음"
    return f"{len(xs)}번 모두 목표 안 (넘는 비율은 95% 신뢰로 {3 / len(xs):.0%} 이하)"


def write(
    results: list[dict],
    start: list[float],
    start_note: str,
    plans: list[float],
    plan_rows: list[dict],
    ai_reports: list[dict],
) -> None:
    all_a = [x for r in results for x in r["analyze"]]
    all_r = [x for r in results for x in r["report"]]
    ai_r = [r["seconds"] for r in ai_reports]
    if plan_rows:
        plan_note = (
            f"- 계획: 실제 AI({default_rules().llm.model})로 질문을 넣고"
            " 첫 응답(계획 제출·되묻기·입력 폼으로 넘김)이 나올 때까지."
            " 되묻기에 사용자가 답하는 시간은 들어가지 않습니다."
            " AI 없이 입력 폼으로 가면 이 단계가 없습니다."
        )
    else:
        plan_note = (
            "- 계획: 실제 앱에서 AI로 계획을 세운 실행 기록"
            "(`runs/*/run.json`의 `timings.plan`)을 모은 값입니다."
            " AI 없이 입력 폼으로 가면 이 단계가 없습니다."
        )
    lines = [
        "# 응답 속도 실측 (NFR-04)",
        "",
        f"`scripts/measure_speed.py`로 잰 값입니다. 측정일 {date.today()}, {_os_name()}, "
        f"{platform.processor() or platform.machine()}, CPU {os.cpu_count()}개. "
        "AI를 쓰는 단계(계획, AI 설명 문장)는 실제 AI로, 나머지는 AI를 끈 채로 쟀습니다.",
        "",
        "| 단계 | 목표 | 실측 (중앙값) | 판정 |",
        "| --- | --- | --- | --- |",
        f"| 시작 | {TARGETS['시작']:.0f}초 | {_fmt(start)} | {_ok(start, TARGETS['시작'])} |",
        f"| 계획 (AI) | {TARGETS['계획']:.0f}초 | {_fmt(plans)} | {_ok(plans, TARGETS['계획'])} |",
        f"| 분석 | {TARGETS['분석']:.0f}초 | {_fmt(all_a)} | {_ok(all_a, TARGETS['분석'])} |",
        f"| 보고서 (문장 틀) | {TARGETS['보고서']:.0f}초 | {_fmt(all_r)} | {_ok(all_r, TARGETS['보고서'])} |",
    ]
    if ai_reports:
        t = TARGETS["보고서"]
        lines.append(f"| 보고서 (AI 설명 문장) | {t:.0f}초 | {_fmt(ai_r)} | {_ok(ai_r, t)} |")
    lines += [
        "",
        f"- 시작: {start_note}",
        plan_note,
        "- 분석: 데이터 읽기 + 효과 판정(가짜 사건 검사 포함) + 민감도 + 현황.",
        "- 보고서: 설명 문장 + 보고서(docx)·그림(png) 쓰기. «문장 틀»은 AI 없이 정해진 문장으로,"
        " «AI 설명 문장»은 AI가 설명을 쓰고 문장 속 숫자를 결과와 대조하는 시간까지 포함합니다.",
        "",
        "## 사례별",
        "",
        "| 사례 | 분석 | 보고서 |",
        "| --- | --- | --- |",
    ]
    for r in results:
        lines.append(f"| {r['name']} | {_fmt(r['analyze'])} | {_fmt(r['report'])} |")
    lines += ["", "## 단계별 (중앙값, 초)", "", "| 사례 | 읽기 | 효과 | 민감도 | 현황 | 설명 | 보고서 쓰기 |",
              "| --- | --- | --- | --- | --- | --- | --- |"]  # fmt: skip
    for r in results:
        cells = [f"{statistics.median(r['stages'][k]):.2f}" for k in (*ANALYZE_STAGES, *REPORT_STAGES)]
        lines.append(f"| {r['name']} | " + " | ".join(cells) + " |")
    if plan_rows:
        lines += ["", "## 계획 (AI) 질문별", "", f"전체: {_over(plans, TARGETS['계획'])}.", "",
                  "| 질문 | 걸린 시간 | 결과 | 도구 호출 (중앙값) | 토큰 (중앙값) |",
                  "| --- | --- | --- | --- | --- |"]  # fmt: skip
        for q in dict.fromkeys(p["question"] for p in plan_rows):
            rows = [p for p in plan_rows if p["question"] == q]
            lines.append(
                f"| {q} | {_fmt([p['seconds'] for p in rows])} | {_counts(rows, 'status', STATUS_KO)} "
                f"| {statistics.median(p['tool_calls'] for p in rows):.0f}번 "
                f"| {statistics.median(p['tokens'] for p in rows):,.0f} |"
            )
    if ai_reports:
        src_ko = {"llm": "AI가 씀", "template": "문장 틀로 대체"}
        lines += ["", "## 보고서 (AI 설명 문장) 사례별", "", f"전체: {_over(ai_r, TARGETS['보고서'])}.",
                  "", "| 사례 | 걸린 시간 | 설명 문장 | 토큰 (중앙값) |",
                  "| --- | --- | --- | --- |"]  # fmt: skip
        for name in dict.fromkeys(r["name"] for r in ai_reports):
            rows = [r for r in ai_reports if r["name"] == name]
            lines.append(
                f"| {name} | {_fmt([r['seconds'] for r in rows])} | {_counts(rows, 'source', src_ko)} "
                f"| {statistics.median(r['tokens'] for r in rows):,.0f} |"
            )
        fallback = sorted({r["reason"] for r in ai_reports if r["source"] != "llm" and r["reason"]})
        if fallback:
            lines.append(f"\n문장 틀로 대체된 이유: {', '.join(fallback)}")
        lines += [
            "",
            "AI가 쓴 문장 속 숫자가 결과와 맞지 않으면 한 번 다시 쓰게 해서(틀린 숫자를 막기 위한 설계),"
            " 그 회차는 AI를 두 번 불러 시간과 토큰이 두 배 안팎으로 늘어납니다."
            " 목표 10초를 넘는 경우는 주로 이때이며, 정확도를 위해 그대로 둡니다 (2026-11-06 결정).",
        ]
    rerun = "uv run python scripts/measure_speed.py --package dist/oreum-<번호> --plan 30 --ai-report 5"
    lines += ["", f"다시 재기: `{rerun}` (`--plan`·`--ai-report`는 AI 비용 발생)", ""]
    OUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"→ {OUT.relative_to(ROOT)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repeat", type=int, default=5, help="사례마다 분석·보고서 반복 횟수")
    ap.add_argument("--start-repeat", type=int, default=3, help="시작 시간 반복 횟수")
    ap.add_argument("--package", type=Path, help="시작 시간을 잴 제출 패키지 폴더 (python/, lib/ 포함)")
    ap.add_argument("--no-start", action="store_true", help="시작 시간은 재지 않음")
    ap.add_argument("--plan", type=int, default=0, help="실제 AI로 계획을 N번 잼 (키 필요, 비용 발생)")
    ap.add_argument(
        "--ai-report", type=int, default=0, help="AI 설명 문장 보고서를 사례마다 N번 잼 (키 필요, 비용 발생)"
    )
    args = ap.parse_args()

    plan_rows: list[dict] = []
    if args.plan:
        print("계획(AI) 재는 중")
        plan_rows = measure_plan(args.plan)
    ai_reports: list[dict] = []
    if args.ai_report:
        print("보고서(AI 설명 문장) 재는 중")
        ai_reports = measure_ai_report(args.ai_report)

    print("분석·보고서 재는 중")
    results = measure_runs(args.repeat)
    start: list[float] = []
    note = "재지 않음."
    if not args.no_start:
        if args.package:
            root = args.package.resolve()
            python = root / "python" / "python.exe"
            note = f"제출 패키지(`{args.package.as_posix()}`)의 Python으로 launch.py를 띄워 잼."
        else:
            root, python = ROOT, Path(sys.executable)
            note = "개발 환경 Python으로 launch.py를 띄워 잼."
        note += (
            " 서버가 응답할 때까지이며, 첫 화면 그리기는 들어가지 않습니다."
            " 첫 회는 디스크 캐시가 비어 있으면 더 느립니다."
            " zip을 막 푼 PC에서 처음 실행하면 백신 검사 등으로 더 걸릴 수 있어(사용설명서: 1분 가까이),"
            " 깨끗한 Windows 재시험에서 따로 잽니다."
        )
        print("시작 시간 재는 중")
        start = measure_start(python, root, args.start_repeat)
    plans = [p["seconds"] for p in plan_rows] if plan_rows else plan_times()
    write(results, start, note, plans, plan_rows, ai_reports)


if __name__ == "__main__":
    main()
