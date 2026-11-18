"""② 받기와 ③ 받아 가기 (화면 설계 4·5장)."""

from __future__ import annotations

import contextlib
import csv
import io
import logging
import os
from datetime import timedelta
from html import escape
from pathlib import Path

import streamlit as st
from views import jobs, state, ui

from oreum.analysis.facts import has_total, unit_of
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
    limit_lines,
    no_yoy_reason,
    plan_summary,
    region_no_yoy,
    remove_run,
    revisit_plan,
    robust_text,
    status_range,
    target_line,
)
from oreum.plan.downloads import download_table, table_rows
from oreum.report import figures
from oreum.report import messages as msg
from oreum.report.render import (
    DOWNGRADE_KO,
    chance_k,
    explain_source_text,
    fact_tiles,
    fmt_level,
    glance_lines,
    month_label,
    pretrend_level,
    section_numbers,
    shows_levels,
)
from oreum.report.revisit import encode, format_code
from oreum.spec import get_spec, load_spec, metric_label

log = logging.getLogger("oreum")  # 예상 못 한 오류의 자세한 내용은 «오름 서버» 창에
ss = st.session_state


def _clear_uploaded() -> None:
    """«올린 파일 모두 지우기»: 올리기 칸을 빈 칸으로 새로 그리게 함. 읽은 결과는 칸이 빈 것을 보고
    _center_box가 지움 (하나씩 지워 다 없어졌을 때와 같은 길)."""
    ss.upload_gen = ss.get("upload_gen", 0) + 1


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
    # 칸의 키에 번호를 붙임: «올린 파일 모두 지우기»가 번호를 올리면 빈 칸으로 새로 그려짐
    # (올린 파일은 브라우저 칸이 들고 있어, 값을 지우는 방법이 칸을 새로 만드는 것뿐)
    ups = st.file_uploader(
        msg.GET_UPLOAD,
        type=["csv"],
        accept_multiple_files=True,
        key=f"center_upload_{ss.get('upload_gen', 0)}",
    )
    st.caption(msg.GET_UPLOAD_HELP)
    if ups and len(ups) > 1:  # 많이 올렸을 때 하나씩 ×를 누르지 않게 (2026-11-18 사용자)
        st.button(msg.GET_UPLOAD_CLEAR.format(n=len(ups)), key="upload_clear", on_click=_clear_uploaded)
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
        ui.note(msg.SYNTHETIC_ON)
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
    what = metric_label(a.plan.dataset_ids[0], a.plan.metric_id)  # 세로축 이름에도 씀 (보고서 그림과 같게)
    title = msg.TREND_TITLE.format(metric=what)
    if a.event_path:  # 한 사건의 효과 판정(일 단위): 판정이 잰 것을 그대로 (사건 직전 = 100, 아래는 차이 %)
        png = figures.event_figure(
            a.event_path, title, src, event=a.event, effect_pct=a.effect.effect_pct, synthetic=a.synthetic,
            what=what,
        )  # fmt: skip
        ss._trend = (a, png)
        return png
    points, compare = a.wide_index or s.index_series, a.compare_index
    if a.event is not None and a.plan.period == "D":
        lo, hi = a.event[0] - timedelta(days=90), a.event[1] + timedelta(days=30)
        points = [p for p in points if lo <= p.date <= hi]
        compare = [p for p in compare if lo <= p.date <= hi] if compare else None
    view = a.view if a.wide_index else None
    # 지역이 여럿인 현황: 지역마다 선 하나 (보고서의 추이 그림과 같은 선)
    regions = [(r.emd_nm, r.wide_index if a.wide_index else r.status.index_series) for r in a.regions]
    png = figures.index_figure(
        points, title, src, event=a.event, synthetic=a.synthetic, compare=compare, view=view,
        ticks=a.grade == "O",  # 공개 데이터만 지수 눈금 (보고서 그림과 같게)
        what=what,
        **({"regions": regions} if regions else {}),
    )  # fmt: skip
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
            state.new_question()
            ss.leave_done = n  # 첫 화면이 한 번 알림 (여기서 띄우면 화면이 바뀌며 사라짐)
            st.rerun()


def _robust_card(a, stack: contextlib.ExitStack) -> None:
    """다르게 해 봐도 같은가 (고도화 6). 비교 지역 하나씩 빼기·사건 기간 하루씩 바꾸기.

    카드를 stack에 열어 둡니다: 부르는 쪽이 바로 아래 «자세히» 펼침을 같은 카드 안에 그려, 두 펼침이
    카드 여백만큼 벌어지지 않게 (2026-11-17 사용자 제보).
    """
    line = robust_text(a)
    if not line:
        return
    stack.enter_context(ui.card(msg.CARD_ROBUST))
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
    if a.regions:  # 지역마다 선 하나: 선의 높낮이는 지역의 크기가 아님을 함께 알림
        lines = msg.TREND_NOTE_REGIONS.format(target=", ".join(r.emd_nm for r in a.regions))
        index = msg.TREND_NOTE_REGIONS_INDEX
        if a.wide_index:
            lines += msg.TREND_NOTE_VIEW.format(start=a.view[0], end=a.view[1])
            index = msg.TREND_NOTE_REGIONS_INDEX_WIDE
        return "  \n".join([lines, index, msg.TREND_REGIONS_SIZE])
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
            st.caption(msg.bullets(_trend_note(a)))
            st.caption(msg.TREND_NOTE_FILE)


def _explain_card() -> None:
    """«한마디로?» — 보고서를 만들면 설명 문장이 생김. 예전엔 화면 맨 아래에 나와 잘 안 보였음 (C21)."""
    render = ss.get("render")
    ex = render.explanation if render is not None else None
    if ex is not None and ex.answer:
        with ui.card(msg.CARD_EXPLAIN):
            # 누가 쓴 문장인지 딱지로 (전에는 카드 아래 작은 회색 글씨뿐이라 AI가 쓴 것이 보이지 않았음)
            by_ai = ex.source == "llm"
            st.markdown(_badge(msg.AI_BADGE if by_ai else msg.AI_BADGE_RULE, by_ai), unsafe_allow_html=True)
            st.markdown(f"**{msg.plain(ex.answer)}**")  # AI 문장은 글자 그대로
            if ex.detail:
                st.markdown(msg.plain(ex.detail))
            st.caption(f"{explain_source_text(ex)}  \n{msg.JUDGE_NO_AI}")


def _badge(text: str, on: bool) -> str:
    """작은 딱지 (HTML 조각). on이면 강조색(AI가 한 것), 아니면 회색. 화면 스타일(CSS)은 건드리지 않습니다."""
    fg, bg = (figures.ACCENT, "#E3F1EC") if on else ("#4F5450", "#EEF0EC")
    style = (
        f"font-size:0.78rem;font-weight:600;color:{fg};background:{bg};border-radius:999px;"
        "padding:0.12rem 0.6rem;white-space:nowrap"
    )
    return f'<span style="{style}">{escape(text)}</span>'


def _plan_by_ai(a) -> bool:
    """이 분석의 계획을 AI가 세웠나 (확인 화면에서 좁히기·초점만 바꾼 것까지). 폼·재방문 코드면 아님."""
    loop = ss.get("loop")
    if loop is None or loop.status != "submitted" or loop.draft is None:
        return False
    skip = {"filters", "focus"}
    return loop.draft.model_dump(exclude=skip) == a.plan.model_dump(exclude=skip)


def ai_work_steps(a) -> list[str]:
    """AI가 계획을 세우며 한 일 (기록에서 셈).
    질문 읽기 → 데이터 검색 n회 → 되묻기 n회 → 계획 점검 n회 → 초점 고름.
    AI가 세운 계획이 아니면 빈 목록."""
    if not _plan_by_ai(a):
        return []
    log = ss.loop.log
    searches = sum(1 for line in log if line.startswith("명세 검색"))
    checks = sum(1 for line in log if line.startswith(("계획 점검", "계획 제출")))
    asks = len(ss.get("asked", []))
    steps = [msg.AI_WORK_READ]
    if searches:
        steps.append(msg.AI_WORK_SEARCH.format(n=searches))
    if asks:
        steps.append(msg.AI_WORK_ASK.format(n=asks))
    if checks:
        steps.append(msg.AI_WORK_CHECK.format(n=checks))
    if a.plan.kind == "status" and ss.loop.draft.focus == a.plan.focus != "trend":
        steps.append(msg.AI_WORK_FOCUS.format(name=msg.FOCUS_NAME[a.plan.focus]))
    return steps


def _ai_work(a) -> None:
    """«AI가 한 일» 한 줄 (결과 화면 맨 위). AI 없이 폼으로 분석하면 이 줄이 없습니다."""
    steps = ai_work_steps(a)
    if not steps:
        return
    render = ss.get("render")
    if render is not None and render.explanation is not None and render.explanation.source == "llm":
        steps = [*steps, msg.AI_WORK_EXPLAIN]
    line = escape(msg.AI_WORK_SEP.join(steps))
    st.markdown(f"{_badge(msg.AI_WORK, True)}&nbsp; {line}", unsafe_allow_html=True)
    st.caption(msg.AI_WORK_NOTE)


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
    with contextlib.ExitStack() as stack:
        _robust_card(a, stack)
        _detail(effect, rules)


def _detail(effect, rules) -> None:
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


def _rank_note(a, rank=None) -> str:
    """순위가 무엇을 언제부터 언제까지 견준 것인지, 왜 43곳이 아닌지."""
    rank = rank or a.status.rank
    start, end = status_range(a.plan, a.check)
    metric = metric_label(a.plan.dataset_ids[0], a.plan.metric_id)
    note = msg.STATUS_RANK_NOTE.format(start=start, end=end, metric=metric, of=rank.of)
    total = len(refs.emd())
    if rank.of < total:
        note += msg.STATUS_RANK_LESS.format(total=total, n=total - rank.of)
    return note + (msg.STATUS_RANK_NOT_EFFECT if a.effect is not None else "")


TILES_PER_ROW = 3


def _fact_notes(a, facts) -> None:
    """규모·시기·요일 타일 아래의 풀이 (무엇을 어떻게 셌는지, 센터 데이터라 값을 내지 않는 까닭).
    보여 준 타일이 없으면 풀이도 내지 않습니다."""
    seen = [f for f in facts if f is not None]
    unit, sum_ok = unit_of(a.plan.metric_id), has_total(a.plan.metric_id)
    if not any(fact_tiles(f, unit, a.grade, sum_ok) for f in seen):
        return
    levels = shows_levels(a.grade)
    notes = []
    if any(f.peak is not None for f in seen):
        notes.append(msg.FACT_NOTE_PEAK[seen[0].period])
    if any(f.weekend_ratio is not None for f in seen):
        notes.append(msg.FACT_NOTE_DOW if levels else msg.FACT_NOTE_DOW_R)
    if not levels:
        notes.append(msg.FACT_NOTE_R)
    elif unit == "":  # 유동인구: 타일의 합계·평균이 사람 수로 읽히지 않게
        notes.append(msg.FACT_NOTE_NOT_PEOPLE)
    # 빈 칸 수는 값이 아니라 빠졌다는 사실이라 센터 데이터에서도 알림 (받지 못한 달을 뺀 채 달을 비교하므로)
    if a.regions:  # 지역마다 빈 날이 다름: 빈 날이 있는 지역만 이름과 함께
        item = msg.FACT_NOTE_GAPS_ITEM[seen[0].period]
        gaps = [
            item.format(emd=r.emd_nm, n=f.gaps)
            for r, f in zip(a.regions, facts, strict=False)
            if f and f.gaps
        ]
        if gaps:
            notes.append(msg.FACT_NOTE_GAPS_REGIONS.format(items=", ".join(gaps)))
    elif seen[0].gaps:
        notes.append(msg.FACT_NOTE_GAPS[seen[0].period].format(n=seen[0].gaps))
    if notes:
        st.caption(msg.bullets(*notes))


def _facts_block(a) -> None:
    """현황에서 더 읽어 낸 값 (지역 하나): 기간 합계·평균, 가장 많은 달·적은 달, 주말 ÷ 평일.
    공개 데이터는 월별·요일별 표도 펼쳐 볼 수 있습니다. 센터 데이터는 값 없이 달 이름과 많고 적음만."""
    f = a.facts
    unit, sum_ok = unit_of(a.plan.metric_id), has_total(a.plan.metric_id)
    tiles = fact_tiles(f, unit, a.grade, sum_ok)
    if not tiles:
        return
    for i in range(0, len(tiles), TILES_PER_ROW):
        row = tiles[i : i + TILES_PER_ROW]
        for col, (label, value) in zip(st.columns(TILES_PER_ROW), row, strict=False):
            col.metric(label, value)
    _fact_notes(a, [f])
    if not shows_levels(a.grade):
        return
    tail = f" ({unit})" if unit else ""
    if len(f.months) >= 2:
        with st.expander(msg.FACT_MONTHS_OPEN):
            daily = f.period == "D"
            mean = msg.FACT_TILE_MEAN[f.period] + tail
            value = (msg.FACT_COL_TOTAL if daily else msg.FACT_COL_VALUE) + tail  # 보고서 표와 같은 열 이름
            rows = [
                {msg.FACT_COL_MONTH: month_label(m.month)}
                | ({value: fmt_level(m.total)} if sum_ok or not daily else {})
                | ({mean: fmt_level(m.mean)} if daily else {})
                for m in f.months
            ]
            st.dataframe(rows, hide_index=True, width="stretch")
    if f.dow is not None:
        with st.expander(msg.FACT_DOW_OPEN):
            mean = msg.FACT_TILE_MEAN["D"] + tail
            names = msg.FACT_DOW_NAMES
            rows = [{msg.FACT_COL_DOW: d, mean: fmt_level(f.dow[i])} for i, d in enumerate(names)]
            st.dataframe(rows, hide_index=True, width="stretch")


def _regions_card(a) -> None:
    """지역이 여럿인 현황: 지역마다 한 칸에 전년 대비와 순위를 나란히. 이름 옆 점은 추이 그림의 선 색.

    전에는 지역을 더한 값 하나(«전년 같은 기간 대비 +1.3%»)만 나오고 순위가 없어, 지역을 비교하려고 물은
    질문에 답이 되지 않았음 (2026-11-16). 더한 값은 아래 한 줄로 남깁니다.
    """
    with ui.card(msg.CARD_STATUS):
        for i, (col, r) in enumerate(zip(st.columns(len(a.regions)), a.regions, strict=True)):
            s = r.status
            color = figures.REGION_COLORS[i % len(figures.REGION_COLORS)]
            col.markdown(
                f'<span style="color:{color}">●</span> <b>{escape(r.emd_nm)}</b>', unsafe_allow_html=True
            )
            growth, pg = s.total_growth_pct, s.partial_growth
            if growth is None and pg is not None:
                col.metric(msg.STATUS_GROWTH_PARTIAL.format(n=pg.months), msg.signed(pg.pct))
            else:
                col.metric(
                    msg.STATUS_GROWTH, msg.STATUS_REGION_NONE if growth is None else msg.signed(growth)
                )
            if s.rank is not None:
                col.metric(msg.STATUS_RANK.format(of=s.rank.of), f"{s.rank.value}위")
            if growth is None:
                col.caption(region_no_yoy(a, r))
            rf = a.region_facts[i] if i < len(a.region_facts) else None
            metric = a.plan.metric_id
            for label, value in fact_tiles(rf, unit_of(metric), a.grade, has_total(metric)):
                col.caption(f"{label}: **{value}**")
        if rank := next((r.status.rank for r in a.regions if r.status.rank), None):
            st.caption(msg.bullets(_rank_note(a, rank)))
        if a.status.total_growth_pct is not None:
            pct = msg.signed(a.status.total_growth_pct)
            st.caption(msg.STATUS_REGIONS_SUM.format(n=len(a.regions), pct=pct))
        _fact_notes(a, a.region_facts)


def _status_card(a) -> list[str]:
    """«전년·다른 지역과 견주면?» 보여 줄 숫자가 없으면 카드 대신 그 까닭을 돌려줘 한계에 넣습니다 (C26)."""
    if a.regions:
        _regions_card(a)
        return []
    s = a.status
    tiles = []
    if s is not None:
        if s.total_growth_pct is not None:
            tiles.append(("전년 같은 기간 대비", msg.signed(s.total_growth_pct)))
        elif s.partial_growth is not None:
            pg = s.partial_growth
            tiles.append((msg.STATUS_GROWTH_PARTIAL.format(n=pg.months), msg.signed(pg.pct)))
        if s.rank is not None:  # 센터 법정동 데이터는 41곳 (정방·천지동 제외)
            tiles.append((msg.STATUS_RANK.format(of=s.rank.of), f"{s.rank.value}위"))
    reason = [no_yoy_reason(a)] if s is not None and s.total_growth_pct is None else []
    more = fact_tiles(a.facts, unit_of(a.plan.metric_id), a.grade, has_total(a.plan.metric_id))
    if not tiles and not more and a.anomaly is None:
        return reason
    with ui.card(msg.CARD_STATUS):
        # 타일이 없으면 빈 줄을 그리지 않음 (전년 대비·순위가 없어도 아래 값으로 카드가 생김)
        for col, (label, value) in zip(st.columns(max(2, len(tiles))) if tiles else [], tiles, strict=False):
            col.metric(label, value)
        if s is not None and s.rank is not None:
            st.caption(msg.bullets(_rank_note(a)))
        for line in reason:
            st.caption(line)
        _facts_block(a)
        if a.anomaly is not None:
            st.write(msg.md(a.anomaly.wording))
    return []


def _sections(a) -> dict[str, int]:
    """구획 번호. 보고서와 같은 함수(section_numbers)로 정해 화면과 보고서의 번호가 어긋나지 않습니다.
    효과 판정이 없으면(현황·제주 전체) «근거»가 없고, 한계 줄이 없으면 «한계»가 없어 번호를 당깁니다."""
    return section_numbers(a.effect is not None, bool(limit_lines(a)))


def glance_rows(a) -> list[tuple[str, str, str | None]]:
    """«한눈에 보기» 네 줄(대상·방법·결과·주의)과 줄마다 근거 구획 이름.

    결론 문장 «사건 기간에 비교 지역보다 N% 많았습니다»에는 지역·지표·날짜가 없어, 앞 화면(계획 확인)을
    지나온 뒤에는 무엇이 많았다는 것인지 읽히지 않았음 (2026-11-13 사용자 제보).
    줄마다 끝에 그 말의 근거가 있는 구획 이름을 붙입니다 (2026-11-15).
    보고서의 «한눈에 보기» 표와 같은 함수(glance_lines)로 만들어 두 곳의 말이 어긋나지 않습니다 (2026-11-16).
    """
    return glance_lines(
        target=target_line(a.plan),
        kind=a.plan.kind,
        effect=a.effect,
        status=a.status,
        anomaly=a.anomaly,
        errors=a.errors,
        synthetic=a.synthetic,
        limits=bool(limit_lines(a)),
        regions=a.regions,
        focus=a.plan.focus,
        facts=a.facts,
        region_facts=a.region_facts,
        unit=unit_of(a.plan.metric_id),
        grade=a.grade,
        sum_ok=has_total(a.plan.metric_id),
    )


def _asked(a, rules) -> None:
    """«무엇을 분석했나»: 질문과 «한눈에 보기». 결과 화면 맨 위. «사건»이 무엇인지도 여기서."""
    plan = a.plan
    shown = plan_summary(plan) if plan.question.startswith("(") else plan.question
    st.markdown(f'<p class="or-card-title">{escape(msg.CARD_ASKED)}</p>', unsafe_allow_html=True)
    st.markdown(f"**«{msg.plain(shown)}»**")
    ui.glance(msg.GLANCE_TITLE, glance_rows(a))
    if plan.kind in EFFECT_KINDS:
        st.caption(msg.ASKED_EVENT)
    _ai_work(a)


def result_view(rules) -> None:
    a = ss.analysis
    _back_button("back_result")
    nos = _sections(a)
    if a.synthetic:  # 한눈에 보기보다 위에: 아래 숫자가 실제 값이 아님을 먼저 (2026-11-16)
        ui.note(msg.SYNTHETIC_CSV if a.synthetic_csv else msg.SYNTHETIC_ON)
    _asked(a, rules)
    for err in a.errors:  # 효과 계산의 오류만 들어옴. 현황은 이어서 나옴
        st.error(msg.problem(err, msg.EFFECT_FAIL_TITLE))
    if a.effect is not None:
        _verdict_card(a.effect, rules, a, nos)
    else:
        ui.section(nos["result"], msg.SECTION_RESULT)
        _explain_card()
        _trend_card(a)
    _status_card(a)
    if "limits" in nos:  # 한계 줄이 없으면 빈 구획·빈 펼치기를 내지 않음. 줄은 보고서 «한계»와 같은 목록
        ui.section(nos["limits"], msg.SECTION_LIMITS)
        with st.expander(msg.CARD_LIMITS):
            st.caption(msg.bullets(*limit_lines(a), split=False))

    ui.section(nos["take"], msg.SECTION_TAKE)
    with ui.card(msg.CARD_REPORT):
        if ss.get("render") is None:  # 만든 뒤에는 아래 «만든 파일»이 실제 목록을 보여 줌
            take = [msg.TAKE_REPORT, msg.TAKE_FIGURES, *([msg.TAKE_REASON] if a.grade == "R" else [])]
            st.caption(msg.TAKE_INTRO)
            rows = [(name, text, None) for name, text in [*take, msg.TAKE_CODE]]
            ui.glance("", rows, label_width="8rem", by_sentence=True)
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
            jobs.start("report", choice=choice, add_level=add_level, ai_steps=ai_work_steps(a))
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
                ai_steps=job.get("ai_steps"),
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
        # 점검 결과 줄을 이름 붙인 상자에 두고 그 자리로 한 번 내림: 전에는 만들기가 끝나도 화면이 거의
        # 그대로라 점검 결과·만든 파일·재방문 코드가 화면 밖이었음 (2026-11-17 사용자 제보)
        with st.container(key="or_made"):
            if render.gate.passed:
                st.success(msg.GATE_PASSED)
            else:
                st.error(msg.md(f"{msg.GATE_BLOCKED}: {render.gate.label}"))
        if render.gate.passed and render.files:
            _files_card(render.files)
        if not jobs.busy():
            run = _run_dir(render.files).name if render.files else "blocked"
            ui.scroll_to("or_made", once=f"made:{run}:{ss.get('render_key')}")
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
        if a.plan.kind == "status" and a.plan.focus != "trend":
            st.caption(msg.REVISIT_FOCUS.format(name=msg.FOCUS_NAME[a.plan.focus]))
    if render is not None and render.files:
        _leave_card(_run_dir(render.files))
