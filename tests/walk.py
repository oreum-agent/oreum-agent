"""화면을 무작위로 누비는 시험 도구 (2026-11-07, 골든셋 보강 1).

골든셋과 화면 시험은 «한 동작이 맞게 되는가»만 봐서, 사용자가 직접 써 보다 찾은 버그
(저장 직후 표시, 두 번째 되묻기, 확인 뒤 경로 바꾸기, 천천히 여러 번 답하기)는 모두
«무엇을 한 다음에 다른 것을 했을 때» 났습니다. 그래서 사람이 할 법한 동작을 무작위 순서로 섞어
누르고, 매번 아래를 확인합니다.

- 앱이 멈추지 않는다 (AppTest의 exception 없음)
- 오류 상자에 영어 예외 이름·Traceback이 보이지 않는다
- 단계(step)가 알려진 값이다

AI는 가짜(비용 없음)이고, 되묻기와 제출을 무작위로 섞습니다. 파일 열기·기록 지우기·키 저장·
인터넷 보충처럼 PC나 바깥을 바꾸는 동작은 누르지 않습니다.

직접 오래 돌리기: uv run python -m tests.walk --seeds 50 --steps 40
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "app" / "main.py"
STEPS = {"landing", "ask", "review", "get", "result"}
ENGLISH_ERROR = re.compile(r"Traceback|Error\b|Exception\b|KeyError|NoneType|object has no attribute")
# 화면 글에 보이면 안 되는 것: 빈 값이 그대로 찍힌 None·nan, 채우지 못한 문구 자리표시 {name}
RAW_TEXT = re.compile(r"(?<![\w.])(None|nan|NaN)(?!\w)|\{[a-z_]+\}")

PLAN = {
    "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
}  # fmt: skip
CENTER_PLAN = {  # 센터 파일을 받아야 하는 계획 → ② 받기 화면을 지나감
    "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
    "targets": [{"emd_nm": "애월읍", "start": "2026-01-01", "end": "2026-06-30"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
}  # fmt: skip
QUESTIONS = [
    "",
    "카페 창업에 대해서",
    "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나",
    "애월 매출",
    "  ",
]
ANSWERS = ["애월로 보여줘", "", "작년", "그거 말고 다른 거", "네"]
WORDS = ["카페", "", "한식", "  ", "없는업종"]
CODES = ["", "XXXX", "ABCD-EFGH-IJKL-MNOP", "abcd efgh"]
# 누르지 않는 것: 이 PC의 파일을 열거나 지우거나 키를 쓰거나 인터넷을 부르는 것
SKIP_KEYS = re.compile(r"^(open_|save_|past_doc_|key_)|^open_dir$|^allow_network$|^clear_ok$|^leave_ok$")


def _skip_label(label: str) -> bool:
    from oreum.report import messages as msg

    return label in {msg.CLEAR_RUNS_GO, msg.LEAVE_GO, msg.FILE_OPEN, msg.FOLDER_OPEN}


class FakeLLM:
    """대화 모양만 맞춰 되묻기·검색·제출을 무작위로 돌려주는 가짜 AI (설명 생성 호출은 실패 → 템플릿)."""

    def __init__(self, rng: random.Random, center_only: bool = False) -> None:
        self.rng, self.messages, self.calls, self.center_only = rng, self, 0, center_only

    def create(self, **kw):
        self.calls += 1
        if kw.get("tool_choice") is None and "tools" not in kw:
            raise RuntimeError("가짜 AI는 설명을 쓰지 않음")  # explain → 템플릿으로
        last = kw["messages"][-1]["content"]
        answered = isinstance(last, list) and any('"answer"' in str(b.get("content", "")) for b in last)
        roll = self.rng.random()
        if roll < 0.15:
            block = NS(type="tool_use", id=f"s{self.calls}", name="search_spec",
                       input={"query": "방문", "source": "any"})  # fmt: skip
        elif roll < (0.45 if answered else 0.7):
            q = self.rng.choice(["어느 곳인가요?", "언제인가요?", "무엇을 볼까요?"])
            block = NS(type="tool_use", id=f"a{self.calls}", name="ask_user",
                       input={"question": q, "options": ["애월읍", "대정읍"]})  # fmt: skip
        else:
            plan = CENTER_PLAN if self.center_only or self.rng.random() < 0.5 else PLAN
            block = NS(type="tool_use", id=f"p{self.calls}", name="submit_plan", input=plan)
        return NS(content=[block], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))


@dataclass
class Walk:
    seed: int
    ai: bool
    center: bool = False  # 센터 집중: 센터 계획만 내고 가상 데이터는 켜지 않음 (② 받기를 많이 지나게)
    actions: list[str] = field(default_factory=list)
    failure: str | None = None
    visited: dict[str, int] = field(default_factory=dict)  # 단계별로 머문 횟수 (얼마나 깊이 갔나)


def _folders(tmp: Path) -> dict[str, Path]:
    """센터 폴더 후보: 정상, 헤더 바꾼 파일 하나, 빈 폴더, 없는 폴더."""
    import pandas as pd

    from oreum.config import SYNTHETIC_DIR

    src = SYNTHETIC_DIR / "center" / "1-19"
    mixed = tmp / "mixed"
    if not mixed.exists():
        mixed.mkdir(parents=True)
        for f in src.glob("*.csv"):
            df = pd.read_csv(f, dtype=str, encoding="utf-8")
            if "202601" in f.name:
                df = df.rename(columns={"sale_amt": "매출"})
            df.to_csv(mixed / f.name, index=False, encoding="utf-8")
    (tmp / "empty").mkdir(exist_ok=True)
    return {"ok": src, "mixed": mixed, "empty": tmp / "empty", "none": tmp / "없는폴더"}


def _check(at, walk: Walk) -> str | None:
    if at.exception:
        return "앱이 멈춤: " + str(at.exception[0].value)[:300]
    for e in at.error:
        if ENGLISH_ERROR.search(str(e.value)):
            return "영어 오류 문구: " + str(e.value)[:300]
    step = at.session_state["step"] if "step" in at.session_state else "ask"  # noqa: SIM401 (AppTest에는 get이 없음)
    if step not in STEPS:
        return f"모르는 단계: {step}"
    need = {"review": ("draft", "check"), "get": ("draft", "check"), "result": ("analysis",)}.get(step, ())
    if missing := [k for k in need if k not in at.session_state]:
        return f"{step} 단계인데 상태가 없음: {missing}"
    for kind in ("markdown", "caption", "info", "warning", "error", "success", "subheader", "metric"):
        for el in getattr(at, kind):
            text = " ".join(str(x) for x in (getattr(el, "label", ""), el.value) if x is not None)
            if m := RAW_TEXT.search(text):
                return f"화면 글에 날것 «{m.group(0)}»: {text[:200]}"
    return None


def _day(v, default: date) -> date:
    if not v:
        return default
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


_NOT_FOUND = object()


def _raw_pool() -> list:
    """보이는 이름 → 실제 값을 거꾸로 찾을 후보: 데이터 id, 칸 영문 이름, 모델 id."""
    from oreum.llm import model_options
    from oreum.spec import load_spec

    pool: list = list(model_options())
    for d in load_spec():
        pool.append(d.id)
        pool.extend(c.en for c in d.columns)
    return pool


def _raw_value(s, shown: str):
    """선택 상자에서 화면 이름 shown에 해당하는 실제 값. 시험 도구의 select_index는 화면 이름을
    값으로 넣어서, 이름과 값이 다른 상자(거를 칸 등)에서는 틀린 값이 들어감 (앱 문제 아님)."""
    try:
        fmt = s.format_func
    except Exception:
        return shown
    try:
        if str(fmt(shown)) == shown:
            return shown
    except Exception:
        pass
    for raw in _raw_pool():
        try:
            if str(fmt(raw)) == shown:
                return raw
        except Exception:
            continue
    return _NOT_FOUND


def _radio_values(r) -> list:
    """라디오의 실제 값. 보이는 이름을 바꾸는(format_func) 것은 앱이 쓰는 값 목록에서."""
    if r.format_func is None:
        return list(r.options)
    if r.key == "f_kind":
        from oreum.report import messages as msg

        return list(msg.FORM_HOW_OPTIONS)
    return []


def _actions(
    at, rng: random.Random, folders: dict[str, Path], center: bool = False
) -> list[tuple[str, callable]]:
    """지금 화면에서 할 수 있는 동작 목록 (이름, 실행)."""
    acts: list[tuple[str, callable]] = []
    for b in at.button:
        if b.disabled or (b.key and SKIP_KEYS.search(b.key)) or _skip_label(b.label):
            continue
        if center and b.key and (b.key.startswith("past_plan_") or b.key == "revisit_go"):
            continue  # 센터 집중: 허브 계획을 불러와 ② 받기를 건너뛰는 버튼은 빼기
        acts.append((f"누르기 «{b.label}»" + (f" [{b.key}]" if b.key else ""), b.click))
    for t in at.text_area:
        acts.append((f"질문 칸 ← {(v := rng.choice(QUESTIONS))!r}", lambda t=t, v=v: t.input(v)))
    for t in at.text_input:
        if t.key and SKIP_KEYS.search(t.key):
            continue
        if t.key == "center_dir":
            name = rng.choice(list(folders))
            v = str(folders[name]) if rng.random() < 0.8 else f'"{folders[name]}"'
            acts.append((f"센터 폴더 ← {name}", lambda t=t, v=v: t.input(v)))
        elif t.key == "ask_other":
            acts.append((f"직접 입력 ← {(v := rng.choice(ANSWERS))!r}", lambda t=t, v=v: t.input(v)))
        elif t.key == "filter_word":
            acts.append((f"거르기 말 ← {(v := rng.choice(WORDS))!r}", lambda t=t, v=v: t.input(v)))
        else:
            acts.append((f"칸 «{t.label}» ← {(v := rng.choice(CODES))!r}", lambda t=t, v=v: t.input(v)))
    # 선택지 글자(options)는 화면에 보이는 이름이라, format_func가 있으면 값으로 쓰면 안 됨 → 순번으로 고름
    for s in at.selectbox:
        if s.options:
            i = rng.randrange(len(s.options))
            raw = _raw_value(s, s.options[i])
            if raw is not _NOT_FOUND:
                acts.append((f"고르기 «{s.label}» ← {s.options[i]}", lambda s=s, raw=raw: s.set_value(raw)))
    for m in at.multiselect:
        if m.options and m.format_func is None:
            vs = rng.sample(m.options, k=min(len(m.options), rng.choice([0, 1, 2, 3, 5])))
            acts.append((f"여러 개 «{m.label}» ← {vs}", lambda m=m, vs=vs: m.set_value(vs)))
    for r in at.radio:
        raw = _radio_values(r)
        if raw:
            v = rng.choice(raw)
            acts.append((f"하나 고르기 «{r.label}» ← {v}", lambda r=r, v=v: r.set_value(v)))
    for d in at.date_input:
        lo, hi = _day(d.min, date(2023, 1, 1)), _day(d.max, date(2026, 12, 31))
        v = lo + timedelta(days=rng.randint(0, max(0, (hi - lo).days)))
        acts.append((f"날짜 «{d.label}» ← {v}", lambda d=d, v=v: d.set_value(v)))
    for w in [*at.toggle, *at.checkbox]:
        if w.key and SKIP_KEYS.search(w.key):
            continue
        if center and w.key == "synthetic":
            continue
        v = not w.value
        acts.append((f"켜고 끄기 «{w.label}» ← {v}", lambda w=w, v=v: w.set_value(v)))
    if "manifest" in at.session_state:  # 폴더 확인 뒤에 사용자가 파일을 지우거나 되살리기
        mixed = folders["mixed"]
        files = sorted(mixed.glob("*.csv"))
        if files:
            f = rng.choice(files)
            acts.append((f"파일 지우기 {f.name}", lambda f=f: f.unlink()))
    return acts


def walk(seed: int, steps: int, tmp: Path, ai: bool | None = None, center: bool = False) -> Walk:
    from streamlit.testing.v1 import AppTest

    import oreum.llm
    import oreum.pipeline

    rng = random.Random(seed)
    w = Walk(seed=seed, ai=(rng.random() < 0.5 if ai is None else ai) or center, center=center)
    fake = FakeLLM(random.Random(seed + 1), center_only=center)
    old_client, old_runs = oreum.llm.make_client, oreum.pipeline.RUNS_DIR
    oreum.llm.make_client = (lambda *_a, **_k: fake) if w.ai else (lambda *_a, **_k: None)
    oreum.pipeline.RUNS_DIR = tmp / "runs"
    run_tmp = tmp / f"seed{seed}"
    try:
        folders = _folders(run_tmp)
        at = AppTest.from_file(str(MAIN), default_timeout=120).run()
        if (fail := _check(at, w)) is not None:
            w.failure = fail
            return w
        for _ in range(steps):
            acts = _actions(at, rng, folders, center)
            if not acts:
                break
            buttons = [a for a in acts if a[0].startswith("누르기")]
            here = at.session_state["step"] if "step" in at.session_state else "ask"  # noqa: SIM401
            center_acts = [
                a for a in acts if any(k in a[0] for k in ("센터 폴더", "폴더 확인", "파일 지우기", "map_"))
            ]
            if center and here == "get" and center_acts and rng.random() < 0.6:
                name, do = rng.choice(center_acts)
            else:
                name, do = rng.choice(buttons if buttons and rng.random() < 0.5 else acts)
            w.actions.append(name)
            do()
            try:
                at.run()
            except Exception as e:  # 시험 도구(AppTest) 쪽 오류는 앱 멈춤과 따로 적음
                w.failure = f"시험 도구 오류: {type(e).__name__}: {e}"[:300]
                return w
            if (
                "[end_use_go]" in name
            ):  # «이용 마치기»는 브라우저 화면을 새로 엶 (새 session). 걷기도 새 화면으로
                at = AppTest.from_file(str(MAIN), default_timeout=120).run()
            step = at.session_state["step"] if "step" in at.session_state else "ask"  # noqa: SIM401 (AppTest에는 get이 없음)
            w.visited[step] = w.visited.get(step, 0) + 1
            if (fail := _check(at, w)) is not None:
                w.failure = fail
                return w
            answered = "«보내기»" in name or "[opt_" in name
            other = [t for t in at.text_input if t.key == "ask_other"]
            if answered and other and other[0].value:  # 답을 보낸 뒤 새 되묻기 칸에 앞 답이 남음 (#54)
                w.failure = f"되묻기 직접 입력칸에 앞 답이 남음: {other[0].value!r}"
                return w
    finally:
        oreum.llm.make_client, oreum.pipeline.RUNS_DIR = old_client, old_runs
        shutil.rmtree(run_tmp, ignore_errors=True)
    return w


def main() -> None:
    import tempfile

    ap = argparse.ArgumentParser(
        description="화면을 무작위로 누비며 멈춤·영어 오류를 찾습니다 (AI 비용 없음)"
    )
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--center", action="store_true", help="센터 집중 (② 받기를 많이 지나게)")
    args = ap.parse_args()
    fails, seen = [], {}
    with tempfile.TemporaryDirectory() as d:
        for seed in range(args.start, args.start + args.seeds):
            w = walk(seed, args.steps, Path(d), center=args.center)
            mark = "통과" if w.failure is None else "실패"
            for k, v in w.visited.items():
                seen[k] = seen.get(k, 0) + v
            print(
                f"seed {seed} ({'AI' if w.ai else '폼'}) {mark} · 동작 {len(w.actions)}개 · {w.visited}",
                flush=True,
            )
            if w.failure:
                fails.append({"seed": seed, "ai": w.ai, "failure": w.failure, "actions": w.actions})
    print(f"\n{args.seeds}개 중 실패 {len(fails)}개 · 단계별 머문 횟수 {seen}")
    for f in fails:
        print(json.dumps(f, ensure_ascii=False, indent=1))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
