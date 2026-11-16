"""보고서 PDF. Word가 없는 PC에서도 열리게 report.docx와 같은 내용을 PDF로도 냅니다 (2026-11-16).

새 패키지를 더하지 않고 matplotlib의 PDF 출력으로 A4 쪽을 직접 짭니다 (센터 PC는 오프라인, 의존성 고정).
- 글자: 그림과 같은 한글 글꼴을 파일에 심습니다 (TrueType). 글꼴이 없는 PC에서 열어도 깨지지 않습니다
- 줄바꿈: 띄어쓰기(어절) 단위. 한 어절이 줄보다 길면 글자 단위
- 그림: png를 다시 그리지 않고 원래 해상도 그대로 넣습니다
내용(블록)은 render.report_blocks가 만들고, docx와 PDF가 같은 블록을 씁니다.
"""

from __future__ import annotations

import io
import warnings
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
from matplotlib import image as mpimg
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties

from oreum.report.figures import ACCENT, _font

Block = tuple[str, object]  # ("h1"|"h2"|"p"|"bullet", 글) 또는 ("img", png 바이트)

PAGE_W, PAGE_H = 595.28, 841.89  # A4 (pt)
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 62.0, 64.0, 62.0
CONTENT_W = PAGE_W - 2 * MARGIN_X
IMG_W = min(CONTENT_W, 432.0)  # docx와 같은 6인치
LEADING = 1.55  # 줄 간격 (글자 크기의 배수)
STYLE = {  # 글자 크기(pt), 굵게, 문단 앞 여백, 문단 뒤 여백
    "h1": (18.0, True, 0.0, 14.0),
    "h2": (13.0, True, 10.0, 6.0),
    "p": (10.5, False, 0.0, 7.0),
    "bullet": (10.5, False, 0.0, 4.0),
}
BULLET_INDENT = 14.0
TEXT = "#222222"
FOOT = "#777777"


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
        for i, line in enumerate(lines):
            self._room(step)
            if kind == "bullet" and i == 0:
                self._draw("•", MARGIN_X + 2, prop, TEXT)
            self._draw(line, MARGIN_X + indent, prop, ACCENT if kind == "h1" else TEXT)
            self.y -= step
        if kind == "h1":  # 제목 아래 가는 줄
            self.fig.add_artist(_rule(self.y + step * 0.25))
            self.y -= 4
        self.y -= after

    def _draw(self, s: str, x: float, prop: FontProperties, color: str) -> None:
        self.fig.text(x / PAGE_W, self.y / PAGE_H, s, fontproperties=prop, color=color, va="top", ha="left",
                      parse_math=False)  # fmt: skip

    def image(self, png: bytes) -> None:
        arr = mpimg.imread(io.BytesIO(png), format="png")
        h = IMG_W * arr.shape[0] / arr.shape[1]
        self._room(h + 10)
        ax = self.fig.add_axes((MARGIN_X / PAGE_W, (self.y - h) / PAGE_H, IMG_W / PAGE_W, h / PAGE_H))
        ax.imshow(arr, interpolation="none", aspect="auto")  # 다시 그리지 않고 원래 화소 그대로
        ax.axis("off")
        self.y -= h + 12

    def footers(self, label: str) -> None:
        prop = self._prop(8.5, False)
        n = len(self.pages)
        for i, fig in enumerate(self.pages, 1):
            fig.text(MARGIN_X / PAGE_W, 34 / PAGE_H, label, fontproperties=prop, color=FOOT, va="bottom",
                     parse_math=False)  # fmt: skip
            fig.text(1 - MARGIN_X / PAGE_W, 34 / PAGE_H, f"{i} / {n}", fontproperties=prop, color=FOOT,
                     va="bottom", ha="right")  # fmt: skip


def _rule(y: float):
    from matplotlib.lines import Line2D

    return Line2D([MARGIN_X / PAGE_W, 1 - MARGIN_X / PAGE_W], [y / PAGE_H, y / PAGE_H], color=ACCENT, lw=0.8)


def layout(blocks: list[Block], footer: str = "") -> list[Figure]:
    """블록 → A4 쪽 그림 목록 (PDF로 쓰기 전 단계. 시험이 줄 너비·쪽 수를 볼 때도 씀)."""
    pages = _Pages(_font())
    for kind, value in blocks:
        if kind == "img":
            pages.image(value)  # type: ignore[arg-type]
        elif kind == "rows":  # «한눈에 보기»: docx는 표, PDF는 «라벨: 글» 줄
            for label, text in value:  # type: ignore[union-attr]
                pages.text("p", f"{label}: {text}")
        else:
            pages.text(kind, str(value))
    pages.footers(footer)
    return pages.pages


def report_pdf(blocks: list[Block], footer: str = "") -> bytes:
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
