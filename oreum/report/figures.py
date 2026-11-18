"""그림·표 그림(png) 만들기. 파일에 바로 쓰지 않고 png 바이트를 돌려줍니다 (gate를 통과한 뒤에만 씀).

- 지수 그림(묶음 A): y축 눈금·값 레이블 없음. 수준을 읽을 수 없게 합니다
- 수준 그림(묶음 B): 기준값 미만 칸은 막대를 그리지 않고 «10 미만»으로 표시합니다 (G4 범주화).
  건수가 있으면 건수로, 없으면(유동인구) 값 자체로 판단합니다
- 증감률 표: 표도 png로만 냅니다 (R등급 표는 텍스트·CSV 불가)
모든 그림 아래에 출처를 쓰고, 가상 데이터면 «가상 데이터» 워터마크를 넣습니다.
"""

from __future__ import annotations

import io
import sys
import warnings
from datetime import date, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

from oreum.schema.results import IndexPoint, LevelPoint, PctPoint

FONTS = ["Malgun Gothic", "NanumGothic", "AppleGothic", "Noto Sans CJK KR", "DejaVu Sans"]
SIZE = (8, 4)
DPI = 120
TABLE_ROW_H = 0.3  # 표 그림의 한 줄 높이 (인치)
ACCENT = "#0F6E56"  # 화면 강조색과 같게 (app/views/ui.py ACCENT, 2026-11-06)
MUTED = "#b8c4c0"
EVENT = "#f3c969"
# 지역이 여럿인 현황: 지역마다 선·막대 하나씩 (2026-11-16). 화면의 초록(ACCENT)·회색(MUTED)·노란 띠(EVENT)와
# 헷갈리지 않는 색 넷 (파랑·주황·보라·먹색). 계획의 지역 수 상한(MAX_TARGETS = 4)과 같은 수
REGION_COLORS = ["#2F6FB5", "#D1601F", "#7B4FA3", "#3A3D39"]
Regions = list[tuple[str, list]]  # (지역 이름, 그 지역의 계열)


def _font() -> str:
    have = {f.name for f in font_manager.fontManager.ttflist}
    return next((f for f in FONTS if f in have), "DejaVu Sans")


def _finish(fig, source: str, synthetic: bool) -> bytes:
    fig.text(0.01, 0.01, f"출처: {source}", fontsize=8, color="#555555", ha="left", va="bottom")
    if synthetic:
        fig.text(0.5, 0.5, "가상 데이터", fontsize=40, color="#999999", alpha=0.25, ha="center", va="center",
                 rotation=20)  # fmt: skip
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # 한글 글꼴이 없는 CI에서 글리프 경고
        fig.savefig(buf, format="png", dpi=DPI, metadata={"Software": None})
    plt.close(fig)
    return buf.getvalue()


def _style() -> None:
    """그림 글자 설정 (그림을 만드는 곳이 모두 거침)."""
    plt.rcParams["font.family"] = _font()
    plt.rcParams["axes.unicode_minus"] = False
    # 글꼴에 든 작은 글자용 보정(힌팅)을 끔: 맑은 고딕의 보정이 matplotlib의 그리기와 맞지 않아
    # «같»에서 ㅏ의 세로 획이 떨어지거나 사라졌음 (2026-11-16 사용자 제보: «전년 같은 달 대비»).
    # 해상도만 올려서는 10pt 아래 글자가 여전히 깨짐
    plt.rcParams["text.hinting"] = "none"


def _new(title: str):
    _style()
    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(bottom=0.18)
    ax.set_title(title, fontsize=12, loc="left", pad=22)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    return fig, ax


def _shade(ax, event: tuple[date, date] | None, ncol: int = 3) -> None:
    if event:
        ax.axvspan(event[0], event[1], color=EVENT, alpha=0.5, lw=0, label="사건 기간")
    if ax.get_legend_handles_labels()[0]:  # 범례는 그림 위 한 줄로 (선을 가리지 않게)
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=ncol, frameon=False, fontsize=9)


def _date_axis(ax) -> None:
    """날짜 눈금이 겹치지 않게 (일 단위 넉 달이면 «09-15»처럼 짧게)."""
    from matplotlib.dates import AutoDateLocator, ConciseDateFormatter

    loc = AutoDateLocator(minticks=4, maxticks=8)
    ax.xaxis.set_major_locator(loc)
    # 기본은 «Sep·Oct» 같은 영어 달 이름이라 한국어로 (연·월·일·시·분·초 단계별 형식).
    # 앞자리 0 빼기는 윈도우 «%#m», 그 밖 «%-m»
    m, d = ("%#m", "%#d") if sys.platform == "win32" else ("%-m", "%-d")
    fmt = ConciseDateFormatter(
        loc,
        # 날짜 눈금은 «9월 1일 · 9월 15일 · 10월 1일»처럼 달을 함께: «9월 · 15일 · 10월 · 15일»은
        # 달과 날이 번갈아 나와 헷갈렸음 (2026-11-13 사용자 제보)
        formats=["%Y년", f"{m}월", f"{m}월 {d}일", "%H:%M", "%H:%M", "%S초"],
        zero_formats=["", "%Y년", f"{m}월 {d}일", f"{m}월 {d}일", "%H:%M", "%H:%M"],
        offset_formats=["", "%Y년", f"%Y년 {m}월", f"%Y년 {m}월 {d}일", "%Y-%m-%d", "%Y-%m-%d %H:%M"],
    )
    ax.xaxis.set_major_formatter(fmt)


def index_label(what: str = "", *, each: bool = False, drawn: bool = False) -> str:
    """지수 그림의 세로축 이름. each: 지역마다 자기 평균이 100. drawn: 보는 기간보다 길게 그린 그림."""
    whose = "지역마다 자기 " if each else ""
    span = "그린 기간" if drawn else "기간"
    return f"{whose}{span} 평균을 100으로 본 {what or '값'}"


def index_figure(
    points: list[IndexPoint], title: str, source: str, *, event: tuple[date, date] | None = None,
    synthetic: bool = False, compare: list[IndexPoint] | None = None,
    view: tuple[date, date] | None = None, regions: Regions | None = None, ticks: bool = False,
    what: str = "",
) -> bytes:  # fmt: skip
    """지수 추이. compare가 있으면 비교 지역 평균 지수를 함께 그립니다.

    what: 지표 이름 («방문인구»). 세로축 이름에 씁니다 («기간 평균을 100으로 본 방문인구»). 전에는
    «지수 (조회 기간 평균 = 100)»이라 읽는 사람이 쓰는 말이 아니었음 (2026-11-18 사용자).

    ticks: 세로축에 지수 눈금(80·100·120 …)을 보일지. 공개 데이터(O등급)만 켭니다 (2026-11-17, 눈금이 없어
    «얼마나 올랐는지»를 읽을 수 없었음). 센터 데이터(R등급)는 지금처럼 눈금 없음 (docs/idea.md 6장 묶음 A).

    view: 보는 기간보다 길게 그릴 때(짧은 현황) 보는 기간을 띠로 표시. 지수 기준은 그린 기간 평균.
    regions: 지역이 여럿인 현황. (지역 이름, 그 지역의 지수 계열)마다 선 하나를 그리고 범례에 이름을 답니다.
    지역마다 자기 평균이 100이라 선의 높낮이는 지역의 크기가 아닙니다 (세로축 이름에 적음).
    """
    fig, ax = _new(title)
    if compare:
        ax.plot([p.date for p in compare], [p.index for p in compare], color=MUTED, lw=1.4,
                label="비교 지역 평균")  # fmt: skip
    # 점이 적으면 점 표시: 1개월 현황은 점 하나라 선이 안 보이고 축이 몇 년으로 퍼졌음 (2026-11-08)
    marker = "o" if len(points) < 4 or view else None
    if regions:
        for i, (name, series) in enumerate(regions):
            ax.plot([p.date for p in series], [p.index for p in series], lw=1.5, marker=marker, label=name,
                    color=REGION_COLORS[i % len(REGION_COLORS)])  # fmt: skip
    else:
        ax.plot([p.date for p in points], [p.index for p in points], color=ACCENT, lw=1.6, marker=marker,
                label="대상 지역" if compare else None)  # fmt: skip
    ax.axhline(100, color=MUTED, lw=0.8, ls="--")
    if ticks:
        ax.tick_params(axis="y", labelsize=8)
    else:
        ax.set_yticks([])
    ax.set_ylabel(index_label(what, each=bool(regions), drawn=bool(view)), fontsize=9)
    if view:
        ax.axvspan(view[0], view[1], color=EVENT, alpha=0.5, lw=0, label="보는 기간")
    _date_axis(ax)
    if len({p.date for p in points}) == 1:
        d = points[0].date
        ax.set_xlim(d - timedelta(days=45), d + timedelta(days=45))
    _shade(ax, event, ncol=max(3, len(regions) + 1) if regions else 3)
    return _finish(fig, source, synthetic)


def event_figure(
    path: list[tuple[date, float, float, float]], title: str, source: str, *, event: tuple[date, date],
    effect_pct: float, synthetic: bool = False, what: str = "", ticks: bool = True,
) -> bytes:  # fmt: skip
    """사건 앞뒤 그림 (화면과 보고서): 위는 대상·비교 지역 지수, 아래는 그 차이(%).

    보고서에는 2026-11-18부터 넣음: 13개월을 그린 추이 그림에서는 나흘짜리 사건 기간이 가는 띠 하나라
    판정이 잰 차이가 보이지 않았음. what은 세로축 이름의 지표 이름, ticks는 위 칸의 지수 눈금
    (센터 데이터는 지수 그림처럼 눈금 없이. 아래 칸의 차이 %는 두 지역의 비라 원래 값을 알 수 없어 그대로 둠).

    판정이 잰 것을 그대로 그립니다 (oreum.analysis.effect.event_path): 두 선 모두 사건 직전 기준 기간
    평균이 100이라 사건 전에는 겹쳐 가고, 아래 칸의 사건 기간 평균이 결론의 %입니다.
    전에는 조회 기간 전체 평균을 100으로 놓고 넉 달을 그려, 명절 같은 다른 봉우리가 더 크게 보이고
    결론의 숫자가 그림 어디에도 없었음 (2026-11-13 사용자 제보).
    """
    _style()
    fig, (top, low) = plt.subplots(
        2, 1, figsize=(SIZE[0], 5.2), sharex=True, gridspec_kw={"height_ratios": [3, 2], "hspace": 0.12}
    )
    fig.subplots_adjust(bottom=0.14, top=0.86)
    days = [p[0] for p in path]
    top.set_title(title, fontsize=12, loc="left", pad=22)
    top.plot(days, [p[2] for p in path], color=MUTED, lw=1.4, label="비교 지역 평균")
    top.plot(days, [p[1] for p in path], color=ACCENT, lw=1.6, label="대상 지역")
    top.axhline(100, color=MUTED, lw=0.8, ls="--")
    top.set_ylabel(f"사건 직전을 100으로 본 {what or '값'}", fontsize=9)
    top.axvspan(event[0], event[1], color=EVENT, alpha=0.5, lw=0, label="사건 기간")
    top.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False, fontsize=9)
    gap = [p[3] for p in path]
    low.fill_between(days, gap, 0, color=ACCENT, alpha=0.18, lw=0)
    low.plot(days, gap, color=ACCENT, lw=1.2)
    low.axhline(0, color=MUTED, lw=0.8, ls="--")
    low.axvspan(event[0], event[1], color=EVENT, alpha=0.5, lw=0)
    low.set_ylabel("비교 지역과의 차이 (%)", fontsize=9)
    inside = [g for d, g in zip(days, gap, strict=True) if event[0] <= d <= event[1]]
    peak = max(inside, key=abs) if inside else effect_pct
    right = event[1] >= days[-1] - timedelta(days=10)  # 띠가 오른쪽 끝에 붙으면 글자를 왼쪽에
    low.annotate(
        f"사건 기간 평균 {effect_pct:+.1f}%", xy=(event[0] if right else event[1], peak),
        xytext=(-8 if right else 8, 0), textcoords="offset points", fontsize=10, color="#1F2321",
        ha="right" if right else "left", va="center", fontweight="bold",
    )  # fmt: skip
    for ax in (top, low):
        ax.tick_params(axis="y", labelsize=8)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    if not ticks:
        top.set_yticks([])
    _date_axis(low)
    return _finish(fig, source, synthetic)


MAX_TICKS = 24  # 수준 그림에서 칸마다 눈금을 다는 최대 칸 수 (월 단위 2년)


def level_figure(
    points: list[LevelPoint], title: str, source: str, *, min_cell: int, small_label: str,
    synthetic: bool = False, regions: Regions | None = None,
) -> tuple[bytes, int | None]:  # fmt: skip
    """수준 막대. 돌려주는 두 번째 값은 그림에 실제로 그린 칸의 최솟값 (gate의 min_cell_count).

    regions: 지역이 여럿인 현황. (지역 이름, 그 지역의 수준 계열)마다 색을 달리해 나란히 그립니다.
    기준값 미만 칸은 지역마다 따로 판단해 그리지 않습니다 (한 지역일 때와 같은 규칙).
    """
    fig, ax = _new(title)
    drawn: list[int] = []
    if regions:
        drawn = _level_regions(ax, regions, len(points) <= MAX_TICKS, min_cell, small_label)
    for i, p in enumerate([] if regions else points):
        basis = p.count if p.count is not None else p.value  # 건수가 없으면 값 자체로 (유동인구)
        if basis < min_cell:
            ax.text(i, 0, small_label, rotation=90, fontsize=8, color="#6B6F6A", ha="center", va="bottom")
            continue
        ax.bar(i, p.value, color=ACCENT, width=0.7)
        drawn.append(int(basis))
    if len(points) <= MAX_TICKS:
        ax.set_xticks(range(len(points)), [p.date.strftime("%Y-%m") for p in points], rotation=45, fontsize=8)
    else:  # 일 단위처럼 칸이 많으면 달이 바뀌는 칸에만 눈금 (날짜 수백 개가 겹쳐 뭉개지지 않게)
        ticks = [i for i, p in enumerate(points) if i == 0 or p.date.month != points[i - 1].date.month]
        ax.set_xticks(ticks, [points[i].date.strftime("%Y-%m") for i in ticks], rotation=45, fontsize=8)
    return _finish(fig, source, synthetic), min(drawn) if drawn else None


def _level_regions(ax, regions: Regions, bars: bool, min_cell: int, small_label: str) -> list[int]:
    """지역별 수준: 칸이 적으면 지역마다 막대를 나란히, 많으면(일 단위) 지역마다 선으로.

    기준값 미만 칸은 막대·선을 그리지 않고 그 자리에 «10 미만»을 적습니다. 그린 칸의 기준값 목록을 돌려줍니다.
    """
    drawn: list[int] = []
    width = 0.8 / len(regions)
    for k, (name, series) in enumerate(regions):
        color = REGION_COLORS[k % len(REGION_COLORS)]
        shift = (k - (len(regions) - 1) / 2) * width if bars else 0
        xs: list[float] = []
        ys: list[float] = []
        for i, p in enumerate(series):
            basis = p.count if p.count is not None else p.value  # 건수가 없으면 값 자체로 (유동인구)
            small = basis < min_cell
            if small:
                ax.text(i + shift, 0, small_label, rotation=90, fontsize=8, color=color, ha="center",
                        va="bottom")  # fmt: skip
            else:
                drawn.append(int(basis))
            if not small or not bars:  # 선은 작은 칸에서 끊기게 빈 값을 넣음
                xs.append(i + shift)
                ys.append(float("nan") if small else p.value)
        if bars:
            ax.bar(xs, ys, color=color, width=width * 0.9, label=name)
        else:
            ax.plot(xs, ys, color=color, lw=1.2, label=name)
    # 오른쪽 위에: 왼쪽 위에는 큰 값일 때 축의 자릿수 표시(1e10)가 나옴
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1.0), ncol=len(regions), frameon=False, fontsize=9)
    return drawn


PLACEBO_NOTE = "위의 점을 같은 자리끼리 쌓으면 아래 막대가 됩니다. 초록이 실제 사건입니다."
PLACEBO_ROWS = (
    -2.5,
    -1.5,
    -0.5,
    0.5,
    1.5,
    2.5,
)  # 회색 점을 흩는 세로 자리 (뜻 없음, 화면 점 그림과 같은 순서)


def placebo_figure(
    placebo_z: list[float], real_z: float, title: str, source: str, *, synthetic: bool = False
) -> bytes:
    """가짜 사건들 사이에서 실제 사건이 어디쯤인지. 위 칸은 화면과 같은 점 그림, 아래 칸은 그 점을 쌓은 막대.

    전에는 막대만 있어, 화면에서 본 점 그림이 보고서에는 없는 것처럼 보였음 (2026-11-18 사용자). 그림 두 장을
    따로 넣으면 «같은 내용을 왜 둘이나»가 되므로, 가로축을 함께 쓰는 한 그림으로 그려 위의 점 바로 아래에
    그 점이 든 막대가 오게 합니다. 실제 사건의 세로선이 두 칸을 꿰뚫습니다.
    """
    _style()
    fig, (top, ax) = plt.subplots(
        2, 1, figsize=(SIZE[0], 4.8), sharex=True, gridspec_kw={"height_ratios": [1, 2], "hspace": 0.08}
    )
    fig.subplots_adjust(bottom=0.16, top=0.84)
    fig.suptitle(title, fontsize=12, x=0.125, ha="left", y=0.97)
    fig.text(0.125, 0.885, PLACEBO_NOTE, fontsize=8.5, color="#555555", ha="left", va="bottom")
    # 위: 점. 가운데 줄은 실제 사건 자리로 비움
    ys = [PLACEBO_ROWS[i * 5 % len(PLACEBO_ROWS)] for i in range(len(placebo_z))]
    top.scatter(placebo_z, ys, s=42, color=MUTED, edgecolor="white", linewidth=0.8, zorder=2)
    top.scatter([real_z], [0], s=170, color=ACCENT, edgecolor="white", linewidth=1.5, zorder=3)
    top.set_ylim(-3.6, 3.6)
    top.set_yticks([])
    for side in ("top", "right", "left", "bottom"):
        top.spines[side].set_visible(False)
    top.tick_params(axis="x", length=0)
    top.set_ylabel("점 하나가\n가짜 사건 하나", fontsize=8.5, rotation=0, ha="right", va="center", labelpad=6)
    # 아래: 같은 점을 쌓은 막대
    ax.hist(placebo_z, bins=min(20, max(5, len(placebo_z) // 2)), color=MUTED, edgecolor="white")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for a in (top, ax):  # 실제 사건의 세로선이 두 칸을 꿰뚫음
        a.axvline(real_z, color=ACCENT, lw=2.2, zorder=1)
    # 글자는 막대 위 빈 줄에, 세로선에서 자리가 넓은 쪽으로 (가운데에 있으면 막대와 겹쳤음)
    high = ax.get_ylim()[1]
    ax.set_ylim(0, high * 1.25)
    lo, hi = ax.get_xlim()
    left = real_z > (lo + hi) / 2
    ax.annotate("실제 사건은 여기", xy=(real_z, high * 1.14), xytext=(-8 if left else 8, 0),
                textcoords="offset points", color=ACCENT, fontsize=10, va="center",
                ha="right" if left else "left")  # fmt: skip
    ax.set_xlabel("평소 흔들림의 몇 배로 벌어졌나 (오른쪽일수록 비교 지역보다 많음)", fontsize=9)
    ax.set_ylabel("가짜 사건 수", fontsize=9)
    return _finish(fig, source, synthetic)


def text_table(cells: list[list[str]], labels: list[str], title: str, source: str, *,
               synthetic: bool = False) -> bytes:  # fmt: skip
    """글자 칸으로 된 표 그림 (전년 대비·월별·요일별·지역 비교). 그림 높이를 줄 수에 맞춥니다.

    전에는 줄이 적어도 다른 그림과 같은 높이(4인치)라, 두 줄짜리 표가 위아래 빈 곳 한가운데에 떠 있었음
    (2026-11-18 사용자 제보). 제목·표·출처가 붙어 보이게 줄 높이만큼만 잡습니다.
    """
    _style()
    rows = max(len(cells), 1) + 1  # 머리 줄 포함
    head, foot = 0.5, 0.4  # 제목 줄과 출처 줄의 자리 (인치)
    height = TABLE_ROW_H * rows + head + foot
    fig, ax = plt.subplots(figsize=(SIZE[0], height))
    fig.subplots_adjust(bottom=foot / height, top=1 - head / height)
    ax.set_title(title, fontsize=12, loc="left", pad=8)
    ax.axis("off")
    table = ax.table(
        cellText=cells or [["-"] * len(labels)], colLabels=labels, cellLoc="center", bbox=[0, 0, 1, 1]
    )
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    return _finish(fig, source, synthetic)


SUM_COLUMN = "합친 값"  # 지역별 증감률 표의 마지막 열 (지역을 더한 값, 예전 표의 숫자)


def growth_table(
    rows: list[PctPoint], title: str, source: str, *, synthetic: bool = False, regions: Regions | None = None
) -> bytes:
    """전년 같은 달 대비 증감률 표 (그림).

    regions: 지역이 여럿인 현황. 지역마다 한 열, 마지막 열은 지역을 더한 값(rows). 값이 없는 칸은 «-».
    """
    if regions:
        cols = [*regions, (SUM_COLUMN, rows)]
        by = [{p.date: p.pct for p in series} for _, series in cols]
        months = sorted({d for col in by for d in col})
        cells = [
            [m.strftime("%Y-%m"), *(f"{col[m]:+.1f}%" if m in col else "-" for col in by)] for m in months
        ] or [["-"] * (len(cols) + 1)]
        labels = ["월", *(name for name, _ in cols)]
    else:
        cells = [[p.date.strftime("%Y-%m"), f"{p.pct:+.1f}%"] for p in rows] or [["-", "-"]]
        labels = ["월", "전년 같은 달 대비"]
    return text_table(cells, labels, title, source, synthetic=synthetic)
