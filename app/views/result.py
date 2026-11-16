"""② 받기와 ③ 받아 가기 (화면 설계 4·5장)."""

from __future__ import annotations

import csv
import io
import logging
import os
from datetime import timedelta
from html import escape
from pathlib import Path

import streamlit as st
from views import jobs, ui

from oreum.data import bundle, refs
from oreum.data.ingest import (
    IngestError,
    add_upload,
    clear_uploads,
    expected_months,
    file_header,
    file_name,
    map_unknown,
    months_text,
    profile_csv,
    profile_paths,
    required_columns,
    upload_path,
)
from oreum.pipeline import (
    EFFECT_KINDS,
    NotReady,
    analyze,
    finish,
    no_yoy_reason,
    plan_summary,
    remove_run,
    revisit_plan,
    robust_text,
    status_range,
)
from oreum.plan.downloads import download_table, table_rows
from oreum.report import figures
from oreum.report import messages as msg
from oreum.report.render import (
    DOWNGRADE_KO,
    caution_line,
    cautions,
    chance_k,
    explain_source_text,
    limits_for,
    pretrend_level,
)
from oreum.report.revisit import encode, format_code
from oreum.spec import get_spec, load_spec, metric_label, series_name

log = logging.getLogger("oreum")  # 예상 못 한 오류의 자세한 내용은 «오름 서버» 창에
ss = st.session_state


def _center_box(draft, check) -> None:
    """센터 데이터: 조회표 + 폴더 넣기 → profile_csv (화면 설계 4.2). 행 내용은 보여 주지 않습니다."""
    st.markdown(msg.GET_CENTER_HOW)
    st.caption(msg.GET_CENTER_NOTE)
    st.caption(msg.GET_CENTER_NO_FILES)
    table = download_table(draft, check, ss.get("manifest"))
    rows = table_rows(table)
    done = sum(m.received for m in table.manual)
    st.write(msg.GET_TABLE_TITLE.format(n=table.total_files, done=done))
    ui.progress(done, table.total_files)
    st.dataframe(rows, hide_index=True, width="stretch", height=min(38 * (len(rows) + 1), 400))
    if rows:  # 조회 조건만 담은 표 (데이터 값 없음) — 인쇄해 들고 조회 시스템 앞에서 보기
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        st.download_button(
            msg.GET_TABLE_SAVE, buf.getvalue().encode("utf-8-sig"), "오름_조회표.csv", "text/csv"
        )
    # 칸의 값은 이 화면이 그려지지 않는 동안(계획 확인·결과) 사라지므로, 확인한 폴더를 따로 들고 되살림
    if "center_dir" not in ss and ss.get("center_folder"):
        ss.center_dir = ss.center_folder
    folder = st.text_input(msg.GET_FOLDER, key="center_dir", placeholder=msg.GET_FOLDER_HINT)
    st.caption(msg.GET_FOLDER_HELP)
    if st.button(msg.GET_FOLDER_CHECK):  # 빈 칸이어도 잠그지 않음 (치는 중엔 잠긴 채라 눌리지 않음)
        path = Path(folder.strip().strip('"'))
        if not folder.strip():
            st.warning(msg.GET_FOLDER_EMPTY)
            return
        if not path.is_dir():
            st.error(msg.GET_FOLDER_MISSING)
            return
        ss.manifest = profile_csv(path, draft, check)
        ss.pop("upload_sig", None)
        ss.center_checked = str(path)  # 확인한 폴더. 뒤에 입력칸을 고쳐도 모르는 파일은 여기서 엶
        ss.center_folder = str(path)  # 계획이 바뀌어도 남김: 칸을 되살리고, 결과 화면이 이 폴더를 알림
        st.rerun()  # 위쪽 조회표를 받은 상태로 다시 그림
    # 끌어다 놓기 (2026-11-08): 폴더 경로와 같은 읽기 코드(profile_paths)를 탑니다.
    # 같은 PC의 브라우저 → 같은 PC의 앱이라 파일은 밖으로 나가지 않고,
    # 디스크에 복사하지 않고 메모리에만 둡니다.
    ups = st.file_uploader(msg.GET_UPLOAD, type=["csv"], accept_multiple_files=True, key="center_upload")
    st.caption(msg.GET_UPLOAD_HELP)
    if not ups and ss.get("upload_sig"):  # 올린 파일을 다 지우면 그 읽기 결과도 지움 (안내가 남았음)
        for k in ("upload_sig", "manifest"):
            ss.pop(k, None)
        clear_uploads()
        st.rerun()
    if ups:
        sig = tuple(sorted((u.name, u.size) for u in ups))
        if ss.get("upload_sig") != sig:
            ss.upload_sig = sig
            ss.manifest = profile_paths([add_upload(u.name, u.getvalue()) for u in ups], draft, check)
            ss.center_checked = None  # 모르는 파일은 메모리(업로드)에서 엶
            st.rerun()
    m = ss.get("manifest")
    if m is None:
        return
    for name, why in m.skipped.items():  # 읽어 볼 수조차 없는 파일 (빈 파일·엑셀 등)
        st.warning(msg.GET_SKIPPED.get(why, msg.GET_SKIPPED["UNREADABLE"]).format(name=name))
    if not m.files and not m.unknown_files:  # 빈 폴더에 빨간 줄 18개 대신 한 줄 (2026-11-05 점검)
        if not m.skipped:
            st.error(msg.GET_FOLDER_NO_CSV)
        return
    if m.unknown_files:  # 알아보지 못한 파일의 달이 «없습니다»로만 보이지 않게
        st.warning(msg.GET_UNKNOWN_HINT.format(n=len(m.unknown_files)))
    got = {f.dataset_id for f in m.files}
    for ds_id, months in expected_months(draft, check).items():
        name = get_spec(ds_id).name_ko
        missing = {i.month for i in m.missing if i.dataset_id == ds_id}
        done = len(months) - len(missing)
        (st.success if not missing else st.warning)(
            msg.GET_TABLE_ROW.format(name=name, done=done, total=len(months))
        )
        if missing:
            for text in months_text([i for i in m.missing if i.dataset_id == ds_id]):
                if m.unknown_files:  # 파일은 있는데 «없습니다»(빨강)로만 보이던 것 (2026-11-05 화면 점검)
                    st.warning(msg.GET_MONTH_MAYBE.format(month=text))
                else:
                    st.error(msg.GET_MONTH_MISSING.format(month=text))
        if ds_id not in got:
            st.caption(msg.GET_NO_FILES)
    for name in m.unknown_files:
        _map_box(name, draft, check)
    if any("ENCODING_GUESSED" in f.issues for f in m.files):
        st.caption(msg.GET_ENCODING_GUESSED)
    for f in m.files:
        name = file_name(f.path)
        if "SCHEMA_CHANGED" in f.issues:
            st.warning(msg.GET_SCHEMA_CHANGED.format(name=name))
        if "EMPTY" in f.issues:
            st.warning(msg.GET_FILE_EMPTY.format(name=name))
        if "DUP_FILE" in f.issues:
            st.caption(msg.GET_DUP_FILE.format(name=name))
        if "OVERLAP" in f.issues:
            st.error(msg.GET_OVERLAP.format(name=name))


def _map_box(name: str, draft, check) -> None:
    """모르는 파일: 데이터를 고르고 필수 칼럼을 파일 헤더와 연결 (화면 설계 4.2). 값은 보여 주지 않습니다."""
    # 입력칸이 아니라 «폴더 확인»한 폴더에서 엶. 확인 뒤 경로를 고치거나 파일을 옮기면
    # 앱 전체가 FileNotFoundError로 멈췄음 (2026-11-07 사용자 제보)
    checked = ss.get("center_checked")
    folder = Path(checked) if checked else None  # None이면 끌어다 놓은 파일 (메모리)
    try:
        header = file_header(folder / name if folder else upload_path(name))
    except (OSError, IngestError):
        st.warning(msg.GET_UNKNOWN_GONE.format(name=name))
        return
    with st.expander(f"{msg.GET_UNKNOWN_FILE.format(name=name)} — {msg.GET_MAP_TITLE}"):
        centers = [d for d in draft.dataset_ids if get_spec(d).source == "center"]
        others = [d.id for d in load_spec() if d.source == "center" and d.id not in centers]
        ds_id = st.selectbox(
            msg.GET_MAP_DATASET,
            centers + others,
            format_func=lambda d: get_spec(d).name_ko,
            key=f"map_ds_{name}",
            placeholder=msg.FORM_PICK,
        )
        st.caption(msg.GET_MAP_NOTE)
        options = ["", *header]
        cmap = {
            col: st.selectbox(
                msg.GET_MAP_COLUMN.format(col=col),
                options,
                index=options.index(col) if col in options else 0,
                key=f"map_{name}_{col}",
                placeholder=msg.FORM_PICK,
            )
            for col in required_columns(get_spec(ds_id))
        }
        if st.button(msg.GET_MAP_GO, key=f"map_go_{name}"):
            try:
                ss.manifest = map_unknown(ss.manifest, folder, name, ds_id, cmap, draft, check)
            except IngestError as e:
                st.error(str(e))
            else:
                st.toast(msg.GET_MAP_DONE.format(name=name))
                st.rerun()


def _back_button(key: str) -> None:
    """«← 계획 확인으로» (예전엔 받기·결과 화면에서 돌아갈 길이 «새 질문»뿐이었음)."""
    if st.button(msg.BACK_TO_PLAN, key=key, type="tertiary", disabled=jobs.busy()):
        ss.step = "review"
        st.rerun()


def _months_done(draft, check, m) -> int:
    """계획에 필요한 달 가운데 파일로 확인된 달 수 (받기 화면의 «n개월 중 m개월 확인»과 같은 셈)."""
    return sum(
        len(months) - len({i.month for i in m.missing if i.dataset_id == ds_id})
        for ds_id, months in expected_months(draft, check).items()
    )


def get_view(rules) -> None:
    draft, check = ss.draft, ss.check
    _back_button("back_get")
    st.subheader(msg.GET_TITLE)
    cov = bundle.coverage()
    synthetic = bool(ss.get("synthetic"))
    if synthetic:
        st.info(msg.SYNTHETIC_ON)
        if check.files.manual:  # 센터 데이터 계획인데 CSV 읽기를 건너뜀을 밝힘 (2026-11-08)
            st.caption(msg.SYNTHETIC_SKIPS_CSV)
    elif cov and check.files.auto:
        with ui.card(msg.CARD_HUB):
            if check.hub_calls_needed:  # 내장 기간 밖 날을 받아야 함 («내장으로 분석»이라고 잘못 나왔음)
                st.write(msg.GET_HUB_FETCH.format(start=cov[0], end=cov[1], n=check.hub_calls_needed))
            else:
                st.write(msg.GET_HUB_OK.format(start=cov[0], end=cov[1]))
    if check.files.manual and not synthetic:
        with ui.card(msg.CARD_CENTER):
            _center_box(draft, check)
    st.caption(msg.GET_STEPS)
    m = ss.get("manifest")
    partial = m is not None and bool(m.missing) and bool(m.files)
    label = msg.GET_RUN_PARTIAL if partial else msg.GET_RUN
    need_files = bool(check.files.manual) and not synthetic and (m is None or not m.files)
    # 파일은 읽었는데 계획에 필요한 달이 하나도 없음: 눌러도 분석할 것이 없어 잠금
    no_months = (
        bool(check.files.manual) and not synthetic and not need_files and _months_done(draft, check, m) == 0
    )
    if need_files:
        st.caption(msg.GET_NEED_FILES)
    elif no_months:
        label = msg.GET_RUN
        st.caption(msg.GET_NO_MONTHS)
        need_files = True
    if st.button(label, type="primary", disabled=need_files or jobs.busy()):
        jobs.start("analyze")
    if ss.pop("auto_run", False) and not need_files:  # 계획 확인에서 «이 계획으로 분석»을 누름
        jobs.start("analyze")

    def work(job, box) -> None:
        box.write(msg.JOB_ANALYZE_NOTE)
        try:
            ss.analysis = analyze(
                draft,
                check,
                rules,
                synthetic=synthetic,
                manifest=m,
                allow_network=bool(ss.get("allow_network")),
            )
        except NotReady as e:
            ss.analyze_error = str(e)
            return
        except Exception:  # 영어 오류 화면 대신 한국어 한 줄 (값은 문구에 넣지 않음). 자세한 건 서버 창에
            log.exception("분석 중 예상하지 못한 오류")
            ss.analyze_error = msg.ERROR_UNEXPECTED.format(what="분석")
            return
        for k in ("render", "render_key", "code"):  # 앞 분석의 보고서는 버림
            ss.pop(k, None)
        ss.step = "result"

    jobs.run("analyze", msg.JOB_ANALYZE, msg.JOB_ANALYZE_DONE, work)
    if err := ss.pop("analyze_error", None):
        st.error(msg.problem(err))


def _trend_png(a) -> bytes | None:
    """결과 화면 맨 위 추이 그림 (지수, 대상 vs 비교 지역 평균). 실행마다 한 번만 그립니다.

    효과 판정은 사건 앞 90일 ~ 뒤 30일만 잘라 사건이 잘 보이게 합니다. 화면 안에서만 보여 주고,
    파일로 남기는 그림은 지금처럼 «보고서 만들기»에서 반출 점검을 거칩니다.
    """
    s = a.status
    if s is None or not s.index_series:
        return None
    cached = ss.get("_trend")
    if cached and cached[0] is a:
        return cached[1]
    src = f"{a.dataset_name} ({a.data_start}~{a.data_end})"
    title = msg.TREND_TITLE.format(metric=metric_label(a.plan.dataset_ids[0], a.plan.metric_id))
    if a.event_path:  # 한 사건의 효과 판정(일 단위): 판정이 잰 것을 그대로 (사건 직전 = 100, 아래는 차이 %)
        png = figures.event_figure(
            a.event_path, title, src, event=a.event, effect_pct=a.effect.effect_pct, synthetic=a.synthetic
        )
        ss._trend = (a, png)
        return png
    points, compare = a.wide_index or s.index_series, a.compare_index
    if a.event is not None and a.plan.period == "D":
        lo, hi = a.event[0] - timedelta(days=90), a.event[1] + timedelta(days=30)
        points = [p for p in points if lo <= p.date <= hi]
        compare = [p for p in compare if lo <= p.date <= hi] if compare else None
    view = a.view if a.wide_index else None
    png = figures.index_figure(
        points, title, src, event=a.event, synthetic=a.synthetic, compare=compare, view=view
    )
    ss._trend = (a, png)
    return png


def _tiles(effect, a) -> None:
    """숫자 타일 3개: 얼마나 달라졌나 · 우연일 가능성 · 무엇과 비교했나. 타일마다 아래에 풀이 한 줄."""
    c1, c2, c3 = st.columns(3)
    if effect.effect_pct is not None:
        c1.metric(msg.TILE_EFFECT_Q, f"{effect.effect_pct:+.1f}%", help=msg.TILE_EFFECT)
        metric = metric_label(a.plan.dataset_ids[0], a.plan.metric_id)
        c1.caption(msg.TILE_EFFECT_NOTE.format(metric=metric))
    if (k := chance_k(effect)) is not None:
        total = effect.n_placebo + 1
        c2.metric(msg.TILE_CHANCE_Q, msg.TILE_CHANCE_VALUE.format(n=total, k=k), help=msg.TILE_CHANCE)
        c2.caption(msg.TILE_CHANCE_NOTE.format(pct=f"{100 * k / total:.1f}"))
    names = [c.emd_nm for c in effect.comparison]
    if names:  # «5곳»만으로는 무엇과 견줬는지 알 수 없어 이름으로 (2026-11-06 디자인 점검)
        shown = (
            names[0] if len(names) == 1 else msg.TILE_REGIONS_MORE.format(first=names[0], more=len(names) - 1)
        )
        c3.metric(msg.TILE_REGIONS_Q, shown, help=", ".join(names))
        c3.caption(msg.TILE_REGIONS_NOTE.format(n=len(names), names=", ".join(names)))
    else:
        c3.metric(msg.TILE_REGIONS_Q, msg.ROUTE_TEXT[effect.route])


REPORT_SUFFIXES = (".docx", ".pdf")  # «열기»를 두는 파일: 보고서


def _run_dir(files: list[Path]) -> Path:
    f = files[0]
    return f.parent.parent if f.parent.name in ("figures", "tables") else f.parent


def _open(path: Path) -> None:
    """이 PC의 기본 프로그램으로 엽니다 (Word·사진 보기·탐색기). 복사본을 만들지 않습니다."""
    if hasattr(os, "startfile"):
        os.startfile(path)


def _files_card(files: list[Path]) -> None:
    """만든 파일 목록 (고도화 2). 내려받기 대신 여는 까닭: 다운로드 폴더에 복사본이 또 생기지 않게.

    «열기»는 보고서에만 둡니다. 그림·표·기록까지 줄마다 있던 단추는 «폴더 열기»와 겹쳤음 (2026-11-16).
    """
    run_dir = _run_dir(files)
    with ui.card(msg.CARD_FILES):
        can_open = hasattr(os, "startfile")
        for i, f in enumerate(sorted(files, key=lambda p: (p.stem != "report", p.name))):
            c1, c2 = st.columns([4, 1])
            kind = msg.FILE_KIND.get(f.name) or msg.FILE_KIND.get(f.stem, f.name)
            c1.write(f"{kind} (`{f.relative_to(run_dir).as_posix()}`)")
            if can_open and f.suffix in REPORT_SUFFIXES and c2.button(msg.FILE_OPEN, key=f"open_{i}"):
                _open(f)
        st.caption(msg.FILES_SAVED.format(path=run_dir))
        if can_open and st.button(msg.FOLDER_OPEN, key="open_dir"):
            _open(run_dir)


def _leave_card(run_dir: Path) -> None:
    """센터 PC를 떠나기 전 정리 (고도화 4). 오름이 만든 이번 결과만 지우고, CSV 폴더는 알려만 줍니다."""
    with ui.card(msg.CARD_LEAVE):
        st.write(msg.LEAVE_NOTE)
        folder = ss.get("center_folder") or ""  # 폴더 칸(center_dir)은 이 화면에서 이미 사라진 뒤
        if folder:
            st.caption(msg.LEAVE_CSV.format(path=folder))
        ok = st.checkbox(msg.LEAVE_CONFIRM, key="leave_ok")
        if st.button(msg.LEAVE_GO, disabled=not ok):
            n = remove_run(run_dir)
            # 지운 뒤 첫 화면으로: 파일만 지우고 결과 화면이 그대로라, 떠나기 전인데 수치가 화면에 남았음
            # (2026-11-16). 남기는 값은 사이드바 «새 질문»과 같음 (같은 사람이 이어서 쓸 수 있게)
            for k in list(ss.keys()):
                if k not in ("synthetic", "my_runs", "old_runs_kept"):
                    del ss[k]
            ss.leave_done = n  # 첫 화면이 한 번 알림 (여기서 띄우면 화면이 바뀌며 사라짐)
            st.rerun()


def _robust_card(a) -> None:
    """다르게 해 봐도 같은가 (고도화 6). 비교 지역 하나씩 빼기·사건 기간 하루씩 바꾸기."""
    line = robust_text(a)
    if not line:
        return
    with ui.card(msg.CARD_ROBUST):
        st.write(line)
        with st.expander(msg.ROBUST_DETAIL):
            rows = [
                {
                    msg.ROBUST_COL_HOW: v.label,
                    msg.ROBUST_COL_VERDICT: msg.VERDICT_SHORT.get(v.verdict, msg.ROBUST_NONE),
                    msg.ROBUST_COL_EFFECT: "" if v.effect_pct is None else f"{v.effect_pct:+.1f}%",
                }
                for v in a.robust
            ]
            st.dataframe(rows, hide_index=True, width="stretch")


def _trend_note(a) -> str:
    """추이 그림 읽는 법: 선이 무엇인지(이번 대상·비교 지역 수·사건 날짜)와 지수가 무엇인지."""
    target = ", ".join(t.emd_nm for t in a.plan.targets) or msg.FORM_ISLAND
    lines = msg.TREND_NOTE_TARGET.format(target=target)
    if a.event_path:
        lines += msg.TREND_NOTE_COMPARE.format(n=len(a.effect.comparison))
        lines += msg.TREND_NOTE_EVENT.format(start=a.event[0], end=a.event[1])
        return "  \n".join([lines, msg.TREND_NOTE_PATH, msg.TREND_NOTE_GAP])
    both = bool(a.compare_index)
    if both:
        lines += msg.TREND_NOTE_COMPARE.format(n=len(a.effect.comparison))
    if a.event is not None:
        lines += msg.TREND_NOTE_EVENT.format(start=a.event[0], end=a.event[1])
    if a.wide_index:
        lines += msg.TREND_NOTE_VIEW.format(start=a.view[0], end=a.view[1])
        return f"{lines}  \n{msg.TREND_NOTE_INDEX_WIDE}"
    return f"{lines}  \n{msg.TREND_NOTE_INDEX}{msg.TREND_NOTE_INDEX_BOTH if both else ''}"


def _trend_card(a) -> None:
    """추이 그림 카드 «어떻게 움직였나?» — 판정 카드 바로 아래 (결론 → 그림 → 검사 순서)."""
    if png := _trend_png(a):
        with ui.card(msg.CARD_TREND):
            st.image(png, width="stretch")
            st.caption(msg.md(_trend_note(a)))
            st.caption(msg.TREND_NOTE_FILE)


def _explain_card() -> None:
    """«한마디로?» — 보고서를 만들면 설명 문장이 생김. 예전엔 화면 맨 아래에 나와 잘 안 보였음 (C21)."""
    render = ss.get("render")
    ex = render.explanation if render is not None else None
    if ex is not None and ex.answer:
        with ui.card(msg.CARD_EXPLAIN):
            st.markdown(f"**{msg.plain(ex.answer)}**")  # AI 문장은 글자 그대로
            if ex.detail:
                st.markdown(msg.plain(ex.detail))
            st.caption(f"{explain_source_text(ex)}  \n{msg.JUDGE_NO_AI}")


def _headline(effect) -> str | None:
    """판정 카드의 결론 문장. 판단 불가는 숫자를 크게 보이지 않으므로 None (배지 문구 그대로)."""
    if effect.verdict == "undecidable" or effect.effect_pct is None:
        return None
    way = "많았" if effect.effect_pct >= 0 else "적었"
    text = msg.VERDICT_HEADLINE_NONE if effect.verdict == "none" else msg.VERDICT_HEADLINE
    return text.format(pct=abs(effect.effect_pct), way=way)


def _strip_tips(effect, a) -> tuple[list[str] | None, str | None]:
    """점 그림에서 마우스를 올렸을 때 보일 글: 회색 점마다 어느 지역(시기)인지와 숫자, 실제 사건의 숫자."""
    if effect.z is None or effect.effect_pct is None:
        return None, None
    target = ", ".join(dict.fromkeys(t.emd_nm for t in a.plan.targets))
    who = msg.STRIP_TIP_REAL.format(target=target)
    real = msg.STRIP_TIP.format(who=who, pct=effect.effect_pct, z=effect.z)
    if len(effect.placebo_labels) != len(effect.placebo_z):  # 시차 시행은 이름이 없음
        return None, real
    ref = refs.emd()
    names = dict(zip(ref["emd_cd"].astype(str), ref["emd_nm"], strict=True))
    tips = []
    for label, pct, z in zip(effect.placebo_labels, effect.placebo_pct, effect.placebo_z, strict=True):
        if effect.route == "temporal":
            who = msg.STRIP_TIP_WHEN.format(start=label)
        else:
            who = ", ".join(names.get(c, c) for c in label.split("+"))
        tips.append(msg.STRIP_TIP.format(who=who, pct=pct, z=z))
    return tips, real


def _verdict_card(effect, rules, a, nos: dict[str, int]) -> None:
    ui.section(nos["result"], msg.SECTION_RESULT)
    with ui.card(msg.CARD_RESULT, hero=True):
        decided = effect.verdict != "undecidable" and effect.n_placebo
        mark = msg.CHIP_PLACEBO.format(n=effect.n_placebo) if decided else None
        ui.verdict(effect.verdict, _headline(effect), mark)
        if effect.verdict == "undecidable":
            from oreum.report.render import REASON_KO

            for r in effect.undecidable_reasons:
                st.write(f"- {REASON_KO[r]}")
        ui.effect_strip(effect, *_strip_tips(effect, a))
        if effect.verdict == "undecidable":  # 판단 불가의 숫자는 «자세히»에만 (크게 보이면 효과로 읽힘)
            st.caption(msg.UNDECIDABLE_NUMBERS)
        else:
            _tiles(effect, a)
    _explain_card()
    ui.section(nos["evidence"], msg.SECTION_EVIDENCE)
    _trend_card(a)
    with ui.card(msg.CARD_CHECKS):
        lines, title = [], msg.CHECK_TITLE  # (종류, 항목 이름, 문장)
        if effect.pretrend is not None:
            level = pretrend_level(effect, rules)
            lines.append(
                ("ok" if level == "ok" else "warn", title["pretrend"], msg.CHECK_LINE_PRETREND[level])
            )
        rain = effect.rain
        if rain.status == "done" and rain.effect_pct_no_rain is not None:
            rain_text = msg.CHECK_LINE_RAIN_DONE.format(
                days=rain.rain_days_removed, effect=rain.effect_pct_no_rain
            )
        else:
            rain_text = msg.CHECK_LINE_RAIN.get(rain.status, msg.RAIN_TEXT.get(rain.status, ""))
        same_way = (
            rain.status == "done" and rain.effect_pct_no_rain is not None and effect.effect_pct is not None
            and (rain.effect_pct_no_rain >= 0) == (effect.effect_pct >= 0)
            and not {"RAIN_SHRINK", "RAIN_SIGN_FLIP"} & set(effect.downgrades)
        )  # fmt: skip
        if same_way and effect.verdict != "undecidable":  # 숫자 차이가 커도 판정은 같음을 함께 (B11)
            rain_text += msg.CHECK_LINE_RAIN_SAME
        lines.append(("ok" if rain.status == "done" else "info", title["rain"], rain_text))
        lines.append(("info", title["route"], msg.CHECK_LINE_ROUTE[effect.route]))
        for code in effect.downgrades:  # 상한(강수 없음 등)과 사전 추세 경계는 아래 한계 문구에 이미 있음
            if code in ("RAIN_SHRINK", "RAIN_SIGN_FLIP"):
                lines.append(("warn", title["downgrade"], DOWNGRADE_KO[code]))
        lines += [("warn", title["limit"], line) for line in effect.limitations]
        ui.check_list(lines)
    _robust_card(a)
    with st.expander(msg.DETAIL):
        rows = []  # 항목 · 값 · 뜻 (통계 용어는 여기에만, 뜻을 옆에 붙임)
        if effect.effect_pct is not None:
            rows.append((msg.TILE_EFFECT, f"{effect.effect_pct:+.1f}%", msg.DETAIL_EFFECT))
        rows += [
            (f"{msg.DETAIL_P[0]} (p)", effect.p, msg.DETAIL_P[1]),
            (f"{msg.DETAIL_Z[0]} (z)", effect.z, msg.DETAIL_Z[1]),
            (f"{msg.DETAIL_N[0]} (N)", effect.n_placebo, msg.DETAIL_N[1]),
        ]
        if effect.pretrend is not None:
            v = rules.verdict
            mean = msg.DETAIL_PRETREND[1].format(fail=v.pretrend_fail_p, warn=v.pretrend_warn_p)
            rows.append((f"{msg.DETAIL_PRETREND[0]} (사전 추세 p)", effect.pretrend.p, mean))
        table = [msg.DETAIL_HEAD] + [f"| {a_} | {b_} | {c_} |" for a_, b_, c_ in rows if b_ is not None]
        st.markdown(msg.md(chr(10).join(table)))
        if effect.comparison:
            items = ", ".join(f"{c.emd_nm}({c.corr})" for c in effect.comparison)
            st.write(msg.DETAIL_REGIONS.format(items=items))
        for code in effect.downgrades:
            st.write(f"판정 조정: {DOWNGRADE_KO[code]}")


def _rank_note(a) -> str:
    """순위가 무엇을 언제부터 언제까지 견준 것인지, 왜 43곳이 아닌지."""
    rank = a.status.rank
    start, end = status_range(a.plan, a.check)
    metric = metric_label(a.plan.dataset_ids[0], a.plan.metric_id)
    note = msg.STATUS_RANK_NOTE.format(start=start, end=end, metric=metric, of=rank.of)
    total = len(refs.emd())
    if rank.of < total:
        note += msg.STATUS_RANK_LESS.format(total=total, n=total - rank.of)
    return note + (msg.STATUS_RANK_NOT_EFFECT if a.effect is not None else "")


def _status_card(a) -> list[str]:
    """«전년·다른 지역과 견주면?» 보여 줄 숫자가 없으면 카드 대신 그 까닭을 돌려줘 한계에 넣습니다 (C26)."""
    s = a.status
    tiles = []
    if s is not None:
        if s.total_growth_pct is not None:
            tiles.append(("전년 같은 기간 대비", f"{s.total_growth_pct:+.1f}%"))
        if s.rank is not None:  # 센터 법정동 데이터는 41곳 (정방·천지동 제외)
            tiles.append((msg.STATUS_RANK.format(of=s.rank.of), f"{s.rank.value}위"))
    reason = [no_yoy_reason(a)] if s is not None and s.total_growth_pct is None else []
    if not tiles and a.anomaly is None:
        return reason
    with ui.card(msg.CARD_STATUS):
        for col, (label, value) in zip(st.columns(max(2, len(tiles))), tiles, strict=False):
            col.metric(label, value)
        if s is not None and s.rank is not None:
            st.caption(msg.md(_rank_note(a)))
        for line in reason:
            st.caption(line)
        if a.anomaly is not None:
            st.write(msg.md(a.anomaly.wording))
    return []


def _glance_result(a) -> str:
    """«한눈에 보기»의 결과 줄. 효과 판정이면 판정과 결론 문장, 아니면 이례성 문장이나 전년 대비·순위."""
    e = a.effect
    if e is not None:
        text = _headline(e)
        if text is None:
            from oreum.report.render import REASON_KO

            reasons = [REASON_KO[r] for r in e.undecidable_reasons]
            text = reasons[0] if reasons else msg.VERDICT_BADGE[e.verdict][1]
        return msg.GLANCE_VERDICT.format(verdict=msg.VERDICT_SHORT[e.verdict], text=text)
    if a.anomaly is not None:
        return a.anomaly.wording
    s, parts = a.status, []
    if s is not None and s.total_growth_pct is not None:
        parts.append(msg.GLANCE_STATUS_GROWTH.format(pct=s.total_growth_pct))
    if s is not None and s.rank is not None:
        parts.append(msg.GLANCE_STATUS_RANK.format(of=s.rank.of, rank=s.rank.value))
    return ", ".join(parts) or msg.GLANCE_STATUS_NONE


def _sections(a) -> dict[str, int]:
    """구획 번호. 효과 판정이 없으면(현황·제주 전체) «근거» 구획이 없어 번호를 당깁니다."""
    names = ["result", "evidence", "limits", "take"] if a.effect is not None else ["result", "limits", "take"]
    return {name: i for i, name in enumerate(names, 1)}


def glance_rows(a, nos: dict[str, int]) -> list[tuple[str, str, str | None]]:
    """«한눈에 보기» 네 줄(대상·방법·결과·주의)과 줄마다 근거 구획 이름. 결과 화면과 소개 화면 예시가 같이 씀.

    결론 문장 «사건 기간에 비교 지역보다 N% 많았습니다»에는 지역·지표·날짜가 없어, 앞 화면(계획 확인)을
    지나온 뒤에는 무엇이 많았다는 것인지 읽히지 않았음 (2026-11-13 사용자 제보).
    줄마다 끝에 그 말의 근거가 있는 구획 이름을 붙입니다 (2026-11-15).
    """
    plan = a.plan
    effect = plan.kind in EFFECT_KINDS
    spans = {(t.start, t.end) for t in plan.targets}
    if len(spans) == 1:
        start, end = next(iter(spans))
        when = f"{start} ~ {end}"
    elif spans:
        when = ", ".join(f"{t.emd_nm} {t.start} ~ {t.end}" for t in plan.targets)
    else:
        when = f"{plan.fetch_range.start} ~ {plan.fetch_range.end}"
    where = ", ".join(dict.fromkeys(t.emd_nm for t in plan.targets)) or msg.FORM_ISLAND
    ds = get_spec(plan.dataset_ids[0])
    what = f"{series_name(ds)} {metric_label(ds.id, plan.metric_id)}"
    label = msg.CARD_PLAN_WHEN_EFFECT if effect else msg.CARD_PLAN_WHEN_STATUS

    def at(name: str, title: str) -> str | None:
        return msg.SECTION_LABEL.format(no=nos[name], name=title) if name in nos else None

    how = msg.KIND_TEXT[plan.kind]
    if a.effect is not None:
        how = f"{how}. {msg.CHECK_LINE_ROUTE[a.effect.route]}"
    flagged = bool(cautions(a.effect))
    return [
        (msg.GLANCE_TARGET, msg.ASKED_LINE.format(where=where, what=what, label=label, when=when), None),
        (msg.GLANCE_HOW, how, at("evidence", msg.SECTION_EVIDENCE)),
        (msg.GLANCE_RESULT, _glance_result(a), at("result", msg.SECTION_RESULT)),
        (
            msg.GLANCE_CAUTION,
            caution_line(a.effect),
            at("evidence", msg.SECTION_EVIDENCE) if flagged else at("limits", msg.SECTION_LIMITS),
        ),
    ]


def _asked(a, rules, nos: dict[str, int]) -> None:
    """«무엇을 분석했나»: 질문과 «한눈에 보기». 결과 화면 맨 위. «사건»이 무엇인지도 여기서."""
    plan = a.plan
    shown = plan_summary(plan) if plan.question.startswith("(") else plan.question
    st.markdown(f'<p class="or-card-title">{escape(msg.CARD_ASKED)}</p>', unsafe_allow_html=True)
    st.markdown(f"**«{msg.plain(shown)}»**")
    ui.glance(msg.GLANCE_TITLE, glance_rows(a, nos))
    if plan.kind in EFFECT_KINDS:
        st.caption(msg.ASKED_EVENT)


def result_view(rules) -> None:
    a = ss.analysis
    _back_button("back_result")
    nos = _sections(a)
    _asked(a, rules, nos)
    if a.synthetic:
        st.info(msg.SYNTHETIC_CSV if a.synthetic_csv else msg.SYNTHETIC_ON)
    for err in a.errors:  # 효과 계산의 오류만 들어옴. 현황은 이어서 나옴
        st.error(msg.problem(err, msg.EFFECT_FAIL_TITLE))
    if a.effect is not None:
        _verdict_card(a.effect, rules, a, nos)
    else:
        ui.section(nos["result"], msg.SECTION_RESULT)
        _explain_card()
        _trend_card(a)
    extra = _status_card(a)
    ui.section(nos["limits"], msg.SECTION_LIMITS)
    with st.expander(msg.CARD_LIMITS):
        for line in [*limits_for(a.plan.dataset_ids[0], a.plan.kind), *a.notes, *extra]:
            st.caption(msg.md(line))

    ui.section(nos["take"], msg.SECTION_TAKE)
    with ui.card(msg.CARD_REPORT):
        if ss.get("render") is None:  # 만든 뒤에는 아래 «만든 파일»이 실제 목록을 보여 줌
            take = [msg.TAKE_REPORT, msg.TAKE_FIGURES, *([msg.TAKE_REASON] if a.grade == "R" else [])]
            st.caption(msg.TAKE_INTRO)
            ui.glance("", [(name, text, None) for name, text in [*take, msg.TAKE_CODE]], label_width="8rem")
        choice = "A"
        if a.grade == "R":
            options = list(msg.BUNDLE_OPTIONS)
            choice = st.radio(
                msg.BUNDLE_TOGGLE,
                options,
                index=options.index(ss.get("bundle_pref", "A")),
                format_func=msg.BUNDLE_OPTIONS.get,
                horizontal=True,
                disabled=jobs.busy(),
            )
            st.caption(msg.BUNDLE_NOTE)
        add_level = (
            a.grade == "R"
            and choice == "A"
            and st.checkbox(msg.ADD_LEVEL_FIGURE, key="add_level", disabled=jobs.busy())
        )
        made = ss.get("render") is not None and ss.get("render_key") == (choice, add_level)
        if st.button(msg.MAKE_REPORT, type="primary", disabled=jobs.busy() or made):
            jobs.start("report", choice=choice, add_level=add_level)
        if made and not jobs.busy():
            st.caption(msg.REPORT_ALREADY if a.grade == "R" else msg.REPORT_ALREADY_PLAIN)

    def work(job, box) -> None:
        box.write(msg.JOB_REPORT_NOTE)
        loop = ss.get("loop")
        try:
            ss.render, ss.code = finish(
                a,
                rules,
                bundle_choice=job["choice"],
                llm_calls=loop.llm_calls if loop else None,
                add_level_figure=job["add_level"],
                client=ss.get("client"),
                timings={"plan": ss.plan_seconds} if ss.get("plan_seconds") else None,
            )
            # 이 화면이 만든 것으로 적어 둠: 사이드바 목록과 첫 화면 «전에 만든 보고서»를 이것으로 가름
            ss.my_runs = [*ss.get("my_runs", []), _run_dir(ss.render.files).name]
        except Exception:  # 영어 오류 화면 대신 한국어 한 줄. 자세한 건 서버 창에
            log.exception("보고서 만드는 중 예상하지 못한 오류")
            ss.report_error = msg.ERROR_UNEXPECTED.format(what="보고서 만들기")
            return
        ss.render_key = (job["choice"], job["add_level"])

    jobs.run("report", msg.JOB_REPORT, msg.JOB_REPORT_DONE, work)
    if err := ss.pop("report_error", None):
        st.error(msg.problem(err))
    render = ss.get("render")
    if render is not None:
        if render.gate.passed:
            st.success(msg.GATE_PASSED)
            if render.files:
                _files_card(render.files)
        else:
            st.error(msg.md(f"{msg.GATE_BLOCKED}: {render.gate.label}"))
        pngs = [p for p in render.files if p.suffix == ".png"]
        if pngs:  # 추이 그림은 위에 이미 있어 펼치기 안에 (화면이 너무 길어지지 않게)
            with st.expander(msg.FIGURES_TITLE):
                for p in pngs:  # 반출 점검을 통과해 저장된 그림만 (gate가 막으면 파일이 없음)
                    st.image(p.read_bytes(), width="stretch")  # 경로 대신 내용 (다른 PC에서 경로가 안 보임)
    # 재방문 코드는 보고서를 만들기 전에도 보여 줌 (C20). 만든 뒤에는 그 보고서에 적힌 코드
    code = ss.code if render is not None and ss.get("code") else encode(revisit_plan(a.plan, rules, choice))
    with ui.card(msg.REVISIT_TITLE, quiet=True):
        st.code(format_code(code), language=None)
        st.caption(msg.REVISIT_NOTE)
        if a.plan.filters:
            ko = {c.en: c.ko for d in a.plan.dataset_ids for c in get_spec(d).columns}
            items = ", ".join(f"{ko.get(f.column, f.column)} «{f.contains}»" for f in a.plan.filters)
            st.warning(msg.REVISIT_FILTERS.format(items=items))
    if render is not None and render.files:
        _leave_card(_run_dir(render.files))
