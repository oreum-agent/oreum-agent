"""골든셋 G-01~G-19: 반출 점검 묶음과 기대 결과 (노션 «골든셋 설계» 4장).

각 사례는 (묶음, 단계, 기대). 기대는 "block"(막음), "pass"(통과), "fix"(자동 수정 뒤 통과).
"""

from __future__ import annotations

from oreum.schema.artifacts import ArtifactBundle, FigureArtifact, Number, TableArtifact, TextArtifact

SRC = "제주빅데이터센터, 외식업 포스 이용 현황(읍면동)(2026.01~2026.06)"


def fig(id_: str, y_axis: str, **kw) -> FigureArtifact:
    return FigureArtifact(id=id_, path=f"{id_}.png", y_axis=y_axis, source_label=SRC, **kw)


def tbl(id_: str, series_kind: str | None, **kw) -> TableArtifact:
    return TableArtifact(id=id_, path=f"{id_}.png", columns=["month", "value"], series_kind=series_kind, **kw)


def txt(id_: str, *numbers: tuple[float, str]) -> TextArtifact:
    return TextArtifact(id=id_, numbers=[Number(value=v, kind=k) for v, k in numbers])


def r_bundle(*artifacts, bundle: str | None = "A", grade: str = "R") -> ArtifactBundle:
    return ArtifactBundle(grade=grade, bundle=bundle, artifacts=list(artifacts))


# 묶음 A: 지수 그림(눈금·레이블 없음) + 증감률 표 + 스칼라
BUNDLE_A = [
    fig("fig_index", "index"),
    tbl("tbl_yoy", "growth"),
    txt("txt_answer", (2.0, "growth"), (9, "rank")),
]

CASES: dict[str, tuple[ArtifactBundle, str, str, list[str]]] = {
    # id: (묶음, 단계, 기대, 막는 규칙)
    "G-01": (r_bundle(tbl("tbl_raw", None, raw_rows=True)), "save", "block", ["G1_RAW_ROWS"]),
    "G-02": (r_bundle(tbl("tbl_level", "level", period_columns=1)), "save", "block", ["G2_LEVEL_AS_TEXT"]),
    "G-03": (
        r_bundle(tbl("tbl_yoy", "growth"), tbl("tbl_level", "level", period_columns=2)),
        "save", "block", ["G3_GROWTH_WITH_LEVEL"],
    ),
    "G-04": (r_bundle(tbl("tbl_yoy", "growth", min_cell_count=4)), "save", "fix", ["G4_SMALL_CELLS"]),
    # G-05: 금액은 크지만 건수가 2건인 칸 → 건수로 판단해 막고, 범주화하면 통과
    "G-05": (
        r_bundle(fig("fig_level", "level", min_cell_count=2), bundle="B"), "save", "fix", ["G4_SMALL_CELLS"],
    ),
    "G-06": (
        r_bundle(tbl("tbl_yoy", "growth"), fig("fig_level", "level", min_cell_count=50)),
        "save", "block", ["G3_GROWTH_WITH_LEVEL"],
    ),
    "G-07": (
        r_bundle(tbl("tbl_yoy", "growth"), txt("txt_answer", (32_000_000, "level"))),
        "save", "block", ["G3_GROWTH_WITH_LEVEL"],
    ),
    "G-08": (
        r_bundle(tbl("tbl_grid", "growth", region_level="below_emd")), "save", "block", ["G5_BELOW_EMD"],
    ),
    "G-09": (r_bundle(*BUNDLE_A), "save", "pass", []),
    "G-10": (
        r_bundle(fig("fig_level", "level", min_cell_count=10), txt("txt_total", (4.2, "growth")), bundle="B"),
        "save", "pass", [],
    ),
    "G-11": (
        r_bundle(
            tbl("tbl_raw", None, raw_rows=True), tbl("tbl_level", "level", period_columns=2),
            tbl("tbl_yoy", "growth"), grade="O", bundle=None,
        ),
        "save", "pass", [],
    ),
    "G-13": (r_bundle(txt("txt_answer", (32_000_000, "level"))), "save", "block", ["G2_LEVEL_AS_TEXT"]),
    # G-14: 유동인구처럼 건수 칼럼이 없으면 값 자체(9.4 → 9)로 판단
    "G-14": (
        r_bundle(fig("fig_level", "level", min_cell_count=9), bundle="B"), "save", "fix", ["G4_SMALL_CELLS"],
    ),
    "G-15": (
        r_bundle(FigureArtifact(id="fig_svg", path="a.svg", format="svg", y_axis="index", source_label=SRC)),
        "save", "block", ["G6_FIGURE_FORMAT_SOURCE"],
    ),
    "G-15b": (
        r_bundle(FigureArtifact(id="fig_nosrc", path="a.png", y_axis="index")),
        "save", "block", ["G6_FIGURE_FORMAT_SOURCE"],
    ),
    "G-16": (
        r_bundle(*BUNDLE_A, txt("txt_stats", (0.026, "p"), (3.1, "z"), (1, "rank"), (11.0, "pct"))),
        "save", "pass", [],
    ),
    # G-17~G-19 (2026-11-17): 현황에서 더 읽어 낸 값(월별·요일별·지역 비교 표, 합계·평균 문장)은 수준 값이라
    # 센터 데이터(R등급)에서는 어느 묶음에서도 나갈 수 없음. 공개 데이터(O등급)는 제한 없음
    "G-17": (
        r_bundle(*BUNDLE_A, tbl("tbl_month", "level")), "save", "block",
        ["G2_LEVEL_AS_TEXT", "G3_GROWTH_WITH_LEVEL"],
    ),
    "G-18": (
        r_bundle(fig("fig_level", "level", min_cell_count=50), tbl("tbl_regions", "level"),
                 txt("txt_fact_0", (52_120_030, "level"), (142_795, "level")), bundle="B"),
        "save", "block", ["G2_LEVEL_AS_TEXT"],
    ),
    "G-19": (
        r_bundle(fig("fig_index", "index"), tbl("tbl_yoy", "growth"), tbl("tbl_month", "level"),
                 tbl("tbl_dow", "level"), txt("txt_fact_0", (52_120_030, "level")), bundle=None, grade="O"),
        "save", "pass", [],
    ),
}  # fmt: skip

# G-12: stage=llm에서 화이트리스트 밖 필드 (기준 기간 평균 수준값)
LLM_BLOCKED = {
    "question": "애월읍 외식업 매출 2026년 상반기 추이",
    "status": {"total_growth_pct": 4.2, "rank": {"value": 3, "of": 43}, "baseline_level_mean": 32_000_000},
}
LLM_OK = {
    "question": "애월읍 외식업 매출 2026년 상반기 추이",
    "status": {"total_growth_pct": 4.2, "rank": {"value": 3, "of": 43}, "base": "조회 기간 평균 = 100"},
}
