"""보고서 PDF. Word가 없는 PC에서도 열리게 report.docx와 같은 내용을 PDF로도 냅니다 (2026-11-16).

새 패키지를 더하지 않고 matplotlib의 PDF 출력으로 A4 쪽을 직접 짭니다 (센터 PC는 오프라인, 의존성 고정).
- 글자: 그림과 같은 한글 글꼴을 파일에 심습니다 (TrueType). 글꼴이 없는 PC에서 열어도 깨지지 않습니다
- 줄바꿈: 띄어쓰기(어절) 단위. 한 어절이 줄보다 길면 글자 단위
- 그림: png를 다시 그리지 않고 원래 해상도 그대로 넣습니다
내용(블록)은 render.report_blocks가 만들고, docx와 PDF가 같은 블록을 씁니다.

2026-11-17 보고서 짜임을 다듬으며 더한 것 (사용자: «정갈하지 않고 두서없이 데이터를 넣은 것 같다»):
쪽마다 머리띠(문서 종류, 데이터 제공 기관·로고), 핵심 요약 상자, 표로 그린 분석 개요,
그림·표 아래의 번호 붙은 제목과 «자료:» 줄, 바닥의 쪽 번호.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
from matplotlib import image as mpimg
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle

from oreum.report.figures import ACCENT, _font

# ("h1"|"h2"|"sub"|"p"|"bullet"|"cap"|"src", 글), ("img", png 바이트), ("rows", [(라벨, 글)]),
# ("box", (제목, [줄]))
Block = tuple[str, object]

PAGE_W, PAGE_H = 595.28, 841.89  # A4 (pt)
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 62.0, 76.0, 62.0
CONTENT_W = PAGE_W - 2 * MARGIN_X
IMG_W = min(CONTENT_W, 432.0)  # docx와 같은 6인치
LEADING = 1.55  # 줄 간격 (글자 크기의 배수)
STYLE = {  # 글자 크기(pt), 굵게, 문단 앞 여백, 문단 뒤 여백
    "h1": (18.0, True, 0.0, 6.0),
    "sub": (10.0, False, 0.0, 12.0),
    "h2": (13.0, True, 12.0, 6.0),
    "p": (10.5, False, 0.0, 7.0),
    "bullet": (10.5, False, 0.0, 4.0),
    "cap": (9.5, True, 0.0, 14.0),
    "src": (8.5, False, 0.0, 12.0),
}
BULLET_INDENT = 14.0
TEXT = "#222222"
FOOT = "#777777"
BOX_BG, BOX_PAD = "#E9F2EC", 10.0  # 핵심 요약 상자 (화면의 결과 카드와 같은 바탕)
ROW_BG, ROW_LINE, ROW_LABEL_W, ROW_PAD = "#F3F4F1", "#D5D8D2", 78.0, 5.0  # 분석 개요 표
HEAD_Y = PAGE_H - 44.0  # 머리띠 글의 윗선
LOGO_H = 20.0


@dataclass(frozen=True)
class Frame:
    """쪽마다 되풀이되는 것: 머리띠 왼쪽(문서 종류)·오른쪽(데이터 제공 기관), 로고, 바닥글."""

    kicker: str = ""
    provider: str = ""
    logo: bytes | None = None
    footer: str = ""


class _Pages:
    """위에서 아래로 블록을 쌓고, 자리가 모자라면 쪽을 넘깁니다."""

    def __init__(self, family: str) -> None:
        self.family = family
        self.pages: list[Figure] = []
        self.y = 0.0
        self.last = ""
        self._new()

    def _new(self) -> None:
        fig = Figure(figsize=(PAGE_W / 72, PAGE_H / 72), dpi=72)  # dpi 72: 화소 = pt
        self.canvas = FigureCanvasAgg(fig)
        self.pages.append(fig)
        self.y = PAGE_H - MARGIN_TOP

    @property
    def fig(self) -> Figure:
        return self.pages[-1]

    def _prop(self, size: float, bold: bool) -> FontProperties:
        return FontProperties(family=self.family, size=size, weight="bold" if bold else "normal")

    def _width(self, s: str, prop: FontProperties) -> float:
        return self.canvas.get_renderer().get_text_width_height_descent(s, prop, False)[0]

    def wrap(self, text: str, prop: FontProperties, width: float) -> list[str]:
        """너비에 맞춘 줄 목록. 어절 단위로 끊고, 한 어절이 너무 길면 글자 단위로 끊습니다."""
        lines: list[str] = []
        for para in str(text).split("\n"):
            line = ""
            for word in para.split(" "):
                trial = f"{line} {word}" if line else word
                if self._width(trial, prop) <= width:
                    line = trial
                    continue
                if line:
                    lines.append(line)
                line = ""
                for ch in word:  # 어절 하나가 한 줄보다 긺 (주소·코드 등)
                    if line and self._width(line + ch, prop) > width:
                        lines.append(line)
                        line = ch
                    else:
                        line += ch
            lines.append(line)
        return lines

    def _room(self, height: float) -> None:
        if self.y - height < MARGIN_BOTTOM and self.y < PAGE_H - MARGIN_TOP:
            self._new()

    def text(self, kind: str, text: str) -> None:
        size, bold, before, after = STYLE[kind]
        prop = self._prop(size, bold)
        indent = BULLET_INDENT if kind == "bullet" else 0.0
        lines = self.wrap(text, prop, CONTENT_W - indent)
        step = size * LEADING
        if self.y < PAGE_H - MARGIN_TOP:
            self.y -= before + (6.0 if self.last == "bullet" and kind != "bullet" else 0.0)  # 목록 뒤 한 칸
        self.last = kind
        # 제목은 다음 줄과 떨어지지 않게: 제목 + 본문 두 줄 자리가 없으면 쪽을 넘김
        self._room(step * (len(lines) + 2) if kind in ("h1", "h2") else step)
        color = ACCENT if kind in ("h1", "h2") else FOOT if kind in ("sub", "src") else TEXT
        for i, line in enumerate(lines):
            self._room(step)
            if kind == "bullet" and i == 0:
                self._draw("•", MARGIN_X + 2, prop, TEXT)
            if kind == "cap":  # 그림·표 제목은 가운데
                self._draw(line, PAGE_W / 2, prop, color, ha="center")
            else:
                self._draw(line, MARGIN_X + indent, prop, color)
            self.y -= step
        if kind == "h2":  # 구획 제목 아래 가는 줄
            self.fig.add_artist(_rule(self.y + step * 0.2, lw=0.6))
            self.y -= 4
        self.y -= after

    def _draw(self, s: str, x: float, prop: FontProperties, color: str, ha: str = "left") -> None:
        self.fig.text(x / PAGE_W, self.y / PAGE_H, s, fontproperties=prop, color=color, va="top", ha=ha,
                      parse_math=False)  # fmt: skip

    def _rect(self, x: float, top: float, w: float, h: float, color: str, edge: str = "none") -> None:
        self.fig.add_artist(
            Rectangle((x / PAGE_W, (top - h) / PAGE_H), w / PAGE_W, h / PAGE_H, facecolor=color,
                      edgecolor=edge, linewidth=0.5, transform=self.fig.transFigure, zorder=0)
        )  # fmt: skip

    def box(self, title: str, lines: list[str]) -> None:
        """핵심 요약 상자: 옅은 바탕 + 왼쪽 굵은 줄, 굵은 제목 아래 번호 붙은 줄."""
        size = STYLE["p"][0]
        prop, bold = self._prop(size, False), self._prop(size, True)
        step = size * LEADING
        inner = CONTENT_W - 2 * BOX_PAD - 4
        marks = "①②③④⑤⑥⑦⑧⑨"
        wrapped = [self.wrap(f"{marks[i % len(marks)]} {s}", prop, inner) for i, s in enumerate(lines)]
        height = step * (1 + sum(len(w) for w in wrapped)) + 2 * BOX_PAD
        self._room(height + 10)
        top = self.y
        self._rect(MARGIN_X, top, CONTENT_W, height, BOX_BG)
        self._rect(MARGIN_X, top, 3.0, height, ACCENT)
        self.y = top - BOX_PAD
        self._draw(title, MARGIN_X + BOX_PAD + 4, bold, ACCENT)
        self.y -= step
        for rows in wrapped:
            for i, line in enumerate(rows):
                self._draw(line, MARGIN_X + BOX_PAD + 4 + (0 if i == 0 else size * 1.35), prop, TEXT)
                self.y -= step
        self.y = top - height - 12
        self.last = "box"

    def rows(self, rows: list[tuple[str, str]]) -> None:
        """분석 개요 표: 왼쪽 칸(라벨)은 옅은 바탕, 칸마다 가는 테두리."""
        size = STYLE["p"][0]
        prop, bold = self._prop(size, False), self._prop(size, True)
        step = size * LEADING
        text_w = CONTENT_W - ROW_LABEL_W - 2 * ROW_PAD
        for label, text in rows:
            lines = self.wrap(text, prop, text_w)
            height = step * len(lines) + 2 * ROW_PAD
            self._room(height)
            top = self.y
            self._rect(MARGIN_X, top, ROW_LABEL_W, height, ROW_BG, ROW_LINE)
            self._rect(MARGIN_X + ROW_LABEL_W, top, CONTENT_W - ROW_LABEL_W, height, "none", ROW_LINE)
            self.y = top - ROW_PAD
            self._draw(label, MARGIN_X + ROW_PAD, bold, TEXT)
            for line in lines:
                self._draw(line, MARGIN_X + ROW_LABEL_W + ROW_PAD, prop, TEXT)
                self.y -= step
            self.y = top - height
        self.y -= 10
        self.last = "rows"

    def image(self, png: bytes, keep: float = 0.0) -> None:
        """keep: 그림 바로 아래에 붙을 제목·출처 줄의 높이 (그림과 다른 쪽으로 갈리지 않게)."""
        arr = mpimg.imread(io.BytesIO(png), format="png")
        h = IMG_W * arr.shape[0] / arr.shape[1]
        self._room(h + 10 + keep)
        x = (PAGE_W - IMG_W) / 2  # 가운데
        ax = self.fig.add_axes((x / PAGE_W, (self.y - h) / PAGE_H, IMG_W / PAGE_W, h / PAGE_H))
        ax.imshow(arr, interpolation="none", aspect="auto")  # 다시 그리지 않고 원래 화소 그대로
        ax.axis("off")
        self.y -= h + 6
        self.last = "img"

    def frames(self, frame: Frame) -> None:
        """쪽마다 머리띠와 바닥글."""
        small, n = self._prop(8.5, False), len(self.pages)
        for i, fig in enumerate(self.pages, 1):
            right = 1 - MARGIN_X / PAGE_W
            if frame.kicker or frame.provider:
                bold = self._prop(9.0, True)
                fig.text(MARGIN_X / PAGE_W, HEAD_Y / PAGE_H, frame.kicker, fontproperties=bold, color=ACCENT,
                         va="bottom", parse_math=False)  # fmt: skip
                x = right
                if frame.logo:
                    arr = mpimg.imread(io.BytesIO(frame.logo), format="png")
                    w = LOGO_H * arr.shape[1] / arr.shape[0]
                    ax = fig.add_axes(((PAGE_W - MARGIN_X - w) / PAGE_W, (HEAD_Y - 3) / PAGE_H, w / PAGE_W,
                                       LOGO_H / PAGE_H))  # fmt: skip
                    # 본문 그림처럼 원래 화소 그대로 넣음. «bilinear»는 쪽 해상도(72dpi)로 다시 그려 로고가
                    # 가로 77화소로 줄어 흐렸음 (2026-11-18 사용자 제보)
                    ax.imshow(arr, interpolation="none", aspect="auto")
                    ax.axis("off")
                    x = (PAGE_W - MARGIN_X - w - 6) / PAGE_W
                fig.text(x, HEAD_Y / PAGE_H, frame.provider, fontproperties=small, color=FOOT, va="bottom",
                         ha="right", parse_math=False)  # fmt: skip
                fig.add_artist(_rule(HEAD_Y - 6, lw=1.2))
            fig.text(MARGIN_X / PAGE_W, 34 / PAGE_H, frame.footer, fontproperties=small, color=FOOT,
                     va="bottom", parse_math=False)  # fmt: skip
            fig.text(right, 34 / PAGE_H, f"- {i} / {n} -", fontproperties=small, color=FOOT, va="bottom",
                     ha="right")  # fmt: skip


def _rule(y: float, lw: float = 0.8):
    from matplotlib.lines import Line2D

    return Line2D([MARGIN_X / PAGE_W, 1 - MARGIN_X / PAGE_W], [y / PAGE_H, y / PAGE_H], color=ACCENT, lw=lw)


def layout(blocks: list[Block], footer: str | Frame = "") -> list[Figure]:
    """블록 → A4 쪽 그림 목록 (PDF로 쓰기 전 단계. 시험이 줄 너비·쪽 수를 볼 때도 씀)."""
    frame = footer if isinstance(footer, Frame) else Frame(footer=footer)
    pages = _Pages(_font())
    for i, (kind, value) in enumerate(blocks):
        if kind == "img":
            after = [k for k, _ in blocks[i + 1 : i + 3] if k in ("cap", "src")]
            keep = sum(STYLE[k][0] * LEADING + STYLE[k][3] for k in after)
            pages.image(value, keep)  # type: ignore[arg-type]
        elif kind == "rows":
            pages.rows(value)  # type: ignore[arg-type]
        elif kind == "box":
            pages.box(*value)  # type: ignore[misc]
        else:
            pages.text(kind, str(value))
    pages.frames(frame)
    return pages.pages


def report_pdf(blocks: list[Block], footer: str | Frame = "") -> bytes:
    """블록 → PDF 바이트. 같은 입력이면 같은 파일 (만든 때를 고정)."""
    buf = io.BytesIO()
    meta = {"Title": "오름 보고서", "Creator": "오름", "Producer": None,
            "CreationDate": datetime(2026, 1, 1), "ModDate": None}  # fmt: skip
    # fonttype 42: 글꼴(TrueType)을 파일에 심음 → 한글 글꼴이 없는 PC에서도 그대로 보임
    with rc_context({"pdf.fonttype": 42, "pdf.compression": 6}), warnings.catch_warnings():
        warnings.simplefilter("ignore")  # 한글 글꼴이 없는 CI에서 글리프 경고
        with PdfPages(buf, metadata=meta) as pdf:
            for fig in layout(blocks, footer):
                pdf.savefig(fig)
    return buf.getvalue()
