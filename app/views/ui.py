"""화면 공통 부품 (따뜻한 미색 바탕 + 초록 강조색 하나, 카드 제목은 질문형).

HTML을 직접 쓰는 곳은 여기뿐입니다. 사용자가 적은 글은 모두 escape해서 넣습니다.
"""

from __future__ import annotations

import base64
import json
import re
import time
from contextlib import contextmanager
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from oreum.report import messages as msg

ACCENT = "#0F6E56"
# 판정별 (글자, 바탕) — 강함 초록, 약함 주황, 없음 회색, 판단 불가 빨강
VERDICT_COLOR = {
    "strong": ("#085041", "#E1F5EE"),
    "weak": ("#854F0B", "#FAEEDA"),
    "none": ("#5F5E5A", "#F1EFE8"),
    "undecidable": ("#A32D2D", "#FCEBEB"),
}
DOT = {"strong": "#1D9E75", "weak": "#BA7517", "none": "#888780", "undecidable": "#E24B4A"}

CSS = """
<style>
/* 글자 크기 단계 (2026-11-06 디자인 점검): 앱 이름 1.5 > 화면 제목 1.2 > 결론 1.15 > 카드 제목 1.02 > 본문 */
/* 본문 폭: 넓은 모니터에서 가운데만 좁게 쓰고 좌우가 휑했음 (2026-11-15 사용자 제보: 창 3000에 본문 1240).
   창을 따라 넓어지게 하되 1800px에서 멈추고, 양옆은 창 폭의 6%쯤(2~8rem) 비움.
   처음엔 2200px에 양옆 3rem이었는데 양옆이 너무 붙어 보여 여백을 키움 (같은 날 사용자 제보) */
.block-container {max-width: 1800px; padding: 2.2rem clamp(2rem, 6%, 8rem) 3rem;}
/* 좁은 화면: 사이드바 단추에 머리말이 가리지 않게 */
@media (max-width: 640px) {.block-container {padding: 4.2rem 1rem 3rem;}}
h1, h2, h3 {font-weight: 600 !important; letter-spacing: -0.01em;}
[data-testid="stMain"] h3 {font-size: 1.5rem !important;}
[data-testid="stMetric"] {background: #F0EFE8; border-radius: 0.5rem; padding: 0.8rem 1rem;}
[data-testid="stMetricLabel"] p {color: #5F635F; font-size: 0.85rem;}
[data-testid="stMetricValue"] {font-size: 1.3rem; font-weight: 600;}
[data-testid="stMetricValue"] div {white-space: normal; overflow: visible; line-height: 1.25;}
.stButton button[kind="tertiary"] {border: 1px solid #C9CDC7; border-radius: 999px; padding: 6px 16px;
                                    background: #F0EFE8; font-size: 0.9rem; min-height: 0;}
/* 50~60대가 많이 쓴다고 보고 크게 (2026-11-15): 본문 단추는 44px 이상, 회색 설명 글은 더 진하고 크게.
   Streamlit 기본 설명 글은 0.875rem에 투명도 0.6이라 흰 바탕에서 흐렸음. 사이드바는 동결이라 그대로 */
[data-testid="stMain"] .stButton button:not([kind="tertiary"]),
[data-testid="stMain"] .stDownloadButton button,
[data-testid="stDialog"] .stButton button {min-height: 44px; padding: 0 1.2rem; font-weight: 600;}
[data-testid="stMain"] [data-testid="stCaptionContainer"],
[data-testid="stDialog"] [data-testid="stCaptionContainer"]
  {opacity: 1; color: #4F5450; font-size: 0.92rem; line-height: 1.65;}
[data-testid="stMain"] [data-testid="stMarkdownContainer"] p {line-height: 1.7;}
/* 그림은 본문이 넓어져도 1100px에서 멈춤. 폭을 따라 늘이면 원본(960px)의 두 배로 흐려지고 화면보다 길어짐 */
[data-testid="stMain"] [data-testid="stImage"] img {max-width: min(100%, 1100px);}
.stButton button[kind="tertiary"]:hover {border-color: #0F6E56; color: #0F6E56;}
[data-testid="stSidebar"] h3 {font-size: 0.95rem; color: #5F635F;}
.or-head {display: flex; align-items: center; gap: 12px; margin-bottom: 0.4rem;}
.or-logo {width: 40px; height: 40px; border-radius: 10px; background: #FFFFFF; border: 1px solid #DEDCD3;
          display: flex; align-items: center; justify-content: center; overflow: hidden; flex: none;}
.or-logo img {width: 86%; height: 86%; object-fit: contain; display: block;}
.or-title {font-size: 1.5rem; font-weight: 600; line-height: 1.2; margin: 0;}
.or-sub {font-size: 0.85rem; color: #5F635F; margin: 0;}
.or-steps {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px;
           margin: 0.6rem 0 0.2rem;}
.or-step i {display: block; height: 6px; border-radius: 3px; background: #E3E5E1;}
.or-step span {display: block; font-size: 1rem; color: #6B6F6A; margin-top: 8px;}
.or-step small {display: block; font-size: 0.85rem; color: #6B6F6A; word-break: keep-all;}
.or-step.done i {background: #9FE1CB;} .or-step.done span {color: #3F4541;}
.or-step.now i {background: #0F6E56;} .or-step.now span {color: #0F6E56; font-weight: 600;}
.or-step.now small {color: #1F2321;}
/* 단계 표시줄 바로 아래가 단추(«← 계획 확인으로»)나 제목(«계획 확인»)이면 바짝 붙었음 (2026-11-16).
   묻기 화면의 카드가 표시줄에서 떨어진 만큼(카드 사이 여백 2rem) 띄움 */
[data-testid="stElementContainer"]:has(.or-steps) + [data-testid="stElementContainer"] {margin-top: 2rem;}
.or-card-title {font-size: 1.02rem; font-weight: 600; margin: 0 0 0.3rem;}
.or-badge {display: inline-block; font-size: 0.85rem; font-weight: 600; padding: 3px 12px;
           border-radius: 999px; margin-right: 10px;}
.or-verdict {display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin: 0.2rem 0 0.6rem;}
.or-verdict b {font-size: 1.15rem; font-weight: 600; line-height: 1.4;}
/* 입력칸 아래 Streamlit 영어 안내(«Press Enter to apply» 등)는 통째로 가림 */
[data-testid="InputInstructions"] {display: none;}
/* 표·그림에 마우스를 올리면 뜨는 도구 단추(«Download as CSV», «Search», «Fullscreen» 등)는 설명이 영어이고
   CSS로 바꿀 수 없어 통째로 가림. 조회표는 화면의 내려받기 단추로 받음 (2026-11-12) */
[data-testid="stElementToolbar"] {display: none;}
.or-hint {font-size: 0.95rem; color: #4F5450; margin-right: 2px;}
.st-key-or_hero {background: #E9F2EC; border-radius: 0.75rem; padding: 1.1rem 1.25rem;}
.st-key-or_hero [data-testid="stMetric"] {background: #FFFFFF;}
.st-key-or_quiet {padding: 0.2rem 0.1rem;}
.or-progress {height: 6px; border-radius: 3px; background: #E3E5E1; overflow: hidden; margin: 4px 0 8px;}
.or-progress i {display: block; height: 100%; background: #0F6E56;}
/* 파일 끌어다 놓기 칸의 Streamlit 영어 문구(«Upload», «1GB per file • CSV»)를 한국어로 (2026-11-08) */
[data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]
  [data-testid="stMarkdownContainer"] p {font-size: 0;}
[data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]
  [data-testid="stMarkdownContainer"] p::after {content: "파일 고르기"; font-size: 0.9rem;}
[data-testid="stFileUploaderDropzoneInstructions"] {font-size: 0;}
[data-testid="stFileUploaderDropzoneInstructions"] * {display: none;}
[data-testid="stFileUploaderDropzoneInstructions"]::after
  {content: "파일 하나당 1GB까지 · CSV"; font-size: 0.8rem; color: #5F635F;}
/* 키보드 Tab을 누르면 왼쪽 위에 뜨는 Streamlit 영어 링크 «Skip to main content»를 한국어로
   (2026-11-10 패키지 점검 ①) */
[data-testid="stSkipToContent"] {font-size: 0;}
[data-testid="stSkipToContent"]::after {content: "본문으로 건너뛰기"; font-size: 0.9rem;}
/* 카드에는 테두리 선도 바탕색도 두지 않음: 제목 크기와 여백만으로 구획을 나눔
   (2026-11-15 사용자 제보: 선으로 나누지 말고 여백으로 → 흰색도, 다른 색도 빼라).
   card()가 카드마다 or_card_N 이름을 붙임. 결론 카드(or_hero)만 옅은 색 바탕을 그대로 둠 */
[class*="st-key-or_card_"] {background: transparent; border: none; border-radius: 0; padding: 0.4rem 0;}
[data-testid="stMain"] p.or-card-title {font-size: 1.25rem; font-weight: 600; margin: 0 0 0.5rem;}
[data-testid="stMain"] [data-testid="stExpander"] details {background: transparent; border: none;}
/* 알림창: 화면 오른쪽 아래에 떠 있는 큰 상자 (2026-11-15 사용자 제보: 알림은 알림처럼 오른쪽 아래에).
   본문 흐름에서 빠져 질문 칸을 밀지 않음. 안의 노란 안내 상자는 바탕을 빼고 글만 보이게 */
.st-key-or_notice {position: fixed; right: 1.5rem; bottom: 1.5rem; z-index: 999;
                   width: min(30rem, calc(100vw - 2rem)); background: #FFFFFF; border-radius: 1rem;
                   padding: 1.3rem 1.4rem; box-shadow: 0 8px 30px rgba(31,31,28,0.18);}
.st-key-or_notice [data-testid="stAlertContainer"] {background: transparent; padding: 0; color: #1F2321;}
[data-testid="stMain"] p.or-notice-title {font-size: 1.1rem; font-weight: 600; margin: 0;}
/* 알림창은 처음에 한 줄(건수 + «자세히»)로만 뜸: 펼친 상자가 1024~1366px 창에서 질문 칸 오른쪽 절반과
   «종료일» 칸을 덮었음 (2026-11-16). 누르면 위의 큰 상자로 펼쳐지고 «접기»로 다시 줄임 */
.st-key-or_notice_mini {position: fixed; right: 1.5rem; bottom: 1.5rem; z-index: 999; width: auto;
                        max-width: calc(100vw - 2rem); background: #FFFFFF; border-radius: 999px;
                        padding: 0.45rem 0.6rem 0.45rem 1.2rem; box-shadow: 0 6px 22px rgba(31,31,28,0.16);}
[data-testid="stMain"] p.or-notice-mini {font-size: 0.95rem; font-weight: 600; margin: 0;
                                         white-space: nowrap;}
.st-key-old_runs_less {margin-left: auto;}
/* 알림 글과 단추의 세로 가운데 맞춤: Streamlit은 글 상자 아래를 -1rem 당겨 문단 여백을 상쇄하는데, 여기 글은
   여백이 0이라 상자만 줄어 글이 단추보다 아래로 처졌음 (2026-11-17 사용자 제보) */
.st-key-or_notice_mini [data-testid="stMarkdownContainer"],
.st-key-or_notice [data-testid="stMarkdownContainer"]:has(p.or-notice-title) {margin-bottom: 0;}
/* 점 그림: 마우스를 올린 점을 테두리와 크기로 표시 (어느 점을 보고 있는지 알 수 없었음, 2026-11-17) */
.or-dot {cursor: pointer; transition: stroke-width 0.08s;}
.or-dot:hover {stroke: #0F6E56; stroke-width: 3; opacity: 1; r: 8px;}
.or-dot.or-dot-real:hover {r: 12px;}
/* 안내 상자(«가상 데이터로 미리 보는 중», AI 되묻기 질문)는 Streamlit 기본 파란색 대신 화면의 초록 계열
   (2026-11-16). note()와 되묻기 상자가 이름을 붙임 */
.st-key-or_note [data-testid="stAlertContainer"],
.st-key-or_ask_box [data-testid="stAlertContainer"] {background: #E9F2EC; color: #085041;}
/* 화면을 맨 위로 올리거나 되묻기 상자로 내리는 스크립트(scroll_top·scroll_to)는 자리를 차지하지 않게 */
[data-testid="stMain"] [data-testid="stElementContainer"]:has([data-testid="stHtml"]) {display: none;}
/* 카드와 카드 사이를 띄움: 세로로 다닥다닥 붙어 구획이 나뉘어 보이지 않았음 (2026-11-15 사용자 제보).
   맨 바깥 줄의 묶음(카드·단추 줄)과 펼치기 위에만 여백을 더하고, 카드 안쪽 간격은 그대로 */
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"],
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"]
  > [data-testid="stElementContainer"]:has([data-testid="stExpander"]) {margin-top: 2rem;}
/* 질문 칸: 화면의 주인공이라 크게, 둥근 입력창으로 (2026-11-15 사용자 제보: 리드레이 입력창 참고) */
.st-key-question textarea {font-size: 1.05rem; line-height: 1.6; padding: 1rem 1.2rem; min-height: 6.5rem;
                           background: #FFFFFF; border-radius: 1.1rem;}
.st-key-question [data-baseweb="textarea"] {border-radius: 1.2rem; border: 1.5px solid #C9CDC7;
                                            background: #FFFFFF; box-shadow: 0 2px 10px rgba(31,35,33,0.06);}
.st-key-question [data-baseweb="textarea"]:focus-within {border-color: #0F6E56;}
[data-testid="stMain"] p.or-ask-title {font-size: 1.35rem; font-weight: 600; line-height: 1.3;
                                        margin: 0.6rem 0 0.2rem;}
[data-testid="stMain"] p.or-ask-lead {font-size: 1.05rem; color: #4F5450; margin: 0 0 0.6rem;}
/* 아주 넓은 모니터(창 2200px부터)에서만 글자를 16px에서 18px로 한 단계 키움 (기본 16px은 config.toml).
   1800px부터 20px·2400px부터 22px → 2200px부터 20px → 지금 값으로 두 번 줄임 (2026-11-15 사용자 제보:
   너무 크다). 사이드바도 같은 비율로 커짐 */
@media (min-width: 2200px) {html {font-size: 18px !important;}}
/* «오름 소개»·«오름 사용법» 버튼은 머리글 오른쪽 끝 */
.st-key-to_landing {margin-left: auto;}
/* 소개(랜딩) 화면 (2026-11-15): 한 줄 소개 + 예시 결과를 맨 위에, 그 아래 세 단계·받아 가는 것·믿을 까닭 */
.st-key-or_land_hero {background: linear-gradient(135deg, #E6F3EE 0%, #F6FAF8 70%); border-radius: 1.4rem;
                      padding: 2.6rem 2.6rem 2.2rem; margin-top: 0.6rem;}
[data-testid="stMain"] p.or-land-title {font-size: 2.3rem; font-weight: 600; line-height: 1.3;
                                         letter-spacing: -0.02em; margin: 0 0 0.8rem; color: #1F2321;
                                         word-break: keep-all;}
[data-testid="stMain"] p.or-land-lead {font-size: 1.12rem; color: #3F4541; line-height: 1.75;
                                        margin: 0 0 1.2rem;}
.st-key-landing_start button, .st-key-landing_start_end button
  {min-height: 56px !important; font-size: 1.1rem; padding: 0 2rem !important; border-radius: 999px;}
.or-land-card {background: #FFFFFF; border: 1px solid #E3E5E1; border-radius: 1.1rem; padding: 1.5rem 1.6rem;
               box-shadow: 0 10px 30px rgba(15, 110, 86, 0.10); word-break: keep-all;}
[data-testid="stMain"] .or-land-card p {margin: 0;}
[data-testid="stMain"] p.or-land-tag {font-size: 0.85rem; font-weight: 600; color: #0F6E56;}
[data-testid="stMain"] p.or-land-q {font-size: 1.1rem; font-weight: 600; margin: 0.4rem 0 0.8rem;}
[data-testid="stMain"] p.or-land-verdict {margin-bottom: 0.9rem;}
.or-land-verdict > span:first-child {font-weight: 600; padding: 4px 12px; border-radius: 999px;}
[data-testid="stMain"] p.or-land-glance {font-size: 0.9rem; color: #4F5450; margin-bottom: 0.2rem;}
.or-land-row {display: flex; gap: 0.9rem; padding: 0.5rem 0; border-top: 1px solid #E3E5E1; line-height: 1.6;}
.or-land-row span:first-child {flex: 0 0 2.6rem; font-weight: 600;}
[data-testid="stMain"] p.or-land-h {font-size: 1.5rem; font-weight: 600; margin: 3rem 0 1rem;}
.or-land-grid {display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 1rem;}
.or-land-four {grid-template-columns: repeat(4, minmax(0, 1fr));}
@media (max-width: 1100px) {
  .or-land-four {grid-template-columns: repeat(2, minmax(0, 1fr));}
}
@media (max-width: 520px) {
  .or-land-four {grid-template-columns: minmax(0, 1fr);}
}
/* 아이콘 옆에 제목, 그 아래 설명 (2026-11-17 사용자: 아이콘·제목·설명이 세 층이라 세로로 길었음) */
.or-land-item {background: #FFFFFF; border: 1px solid #E3E5E1; border-radius: 1rem; padding: 1.2rem 1.4rem;
               word-break: keep-all; display: grid; grid-template-columns: auto 1fr; column-gap: 0.8rem;
               align-items: center; align-content: start;}
.or-land-ic {width: 40px; height: 40px; border-radius: 12px; background: #E1F5EE; display: flex;
             align-items: center; justify-content: center;}
.or-land-item b {display: block; font-size: 1.15rem;}
[data-testid="stMain"] .or-land-item p {grid-column: 1 / -1; margin: 0.7rem 0 0; color: #4F5450;
                                         line-height: 1.7;}
[data-testid="stMain"] p.or-land-end {text-align: center; font-size: 1.35rem; font-weight: 600;
                                       margin: 3.4rem 0 0.8rem;}
.st-key-or_land_end {margin-bottom: 2rem;}
.or-land-foot {border-top: 1px solid #E3E5E1; margin-top: 2.5rem; padding: 1.8rem 0 1rem;
               word-break: keep-all;}
[data-testid="stMain"] .or-land-foot p {margin: 0; font-size: 0.9rem; color: #5F635F; line-height: 1.8;}
[data-testid="stMain"] .or-land-foot p.or-title {font-size: 1.1rem; color: #1F2321;}
.or-land-foot .or-head {margin-bottom: 0.6rem;}
.or-land-foot .or-logo {width: 32px; height: 32px; border-radius: 8px;}
@media (max-width: 640px) {
  .st-key-or_land_hero {padding: 1.5rem 1.1rem;}
  [data-testid="stMain"] p.or-land-title {font-size: 1.7rem;}
  [data-testid="stMain"] p.or-land-h {font-size: 1.25rem; margin-top: 2.2rem;}
}
/* «다 그렸음» 표시(ready())는 자리를 차지하지 않게. 첫 화면 가림막은 packaging/first_load.css */
[data-testid="stElementContainer"]:has(.or-ready) {display: none;}
/* 재방문 코드는 가운데서 끊기지 않게 (사이드바에서 «…0GG4-» / «00YT»로 쪼개졌음, 2026-11-11) */
.or-code {white-space: nowrap; font-family: Consolas, monospace; font-size: 0.85rem;}
/* 사이드바 맨 위의 날짜 범위도 한 덩어리로: «…2026-08-» / «31»로 갈렸음 (2026-11-16).
   자리가 모자라면 범위가 통째로 다음 줄로 감 */
.or-nowrap {white-space: nowrap;}
/* 한글이 낱말 가운데서 줄이 바뀌지 않게 («실제 사건만큼 크/게», 2026-11-15 사용자 제보).
   Streamlit이 글 줄(p·li)에 word-break: break-word를 직접 걸어 둬서 같은 자리에 겁니다.
   띄어쓰기 없는 긴 글(경로 등)은 overflow-wrap이 그대로 끊습니다. 사이드바는 동결(11-17)이라 넣지 않음 */
[data-testid="stMain"] :is(p, li, label), [data-testid="stDialog"] :is(p, li, label)
  {word-break: keep-all !important; overflow-wrap: break-word;}
</style>
"""


def inject_css() -> None:
    st.session_state["_or_cards"] = 0  # card()가 붙이는 번호를 화면마다 처음부터
    st.markdown(CSS, unsafe_allow_html=True)


READY = '<span class="or-ready"></span>'


def ready() -> None:
    """«다 그렸음» 표시. app/main.py가 CSS 바로 다음(화면 맨 위)에 그림. 패키지에서는 이게 그려지기 전까지
    index.html에 넣은 packaging/first_load.css가 «불러오는 중»으로 화면을 가림 (첫 실행, 2026-11-10).
    맨 끝에 두었더니 분석·AI 계획·보고서처럼 화면 가운데서 오래 도는 동안 표시가 없어 진행 상자를 가렸음."""
    st.markdown(READY, unsafe_allow_html=True)


# 스크롤 스크립트의 표시 (시험이 이 글자로 찾음). 스크롤되는 곳은 창이 아니라 Streamlit의 stMain
SCROLL_TOP = "/* or-scroll-top */"
SCROLL_TO = "/* or-scroll-to */"


def _script(js: str) -> None:
    """화면에 스크립트 한 조각을 넣습니다 («이용 마치기»가 화면을 새로 여는 것과 같은 방식: st.html).
    같은 자리에 같은 글이 다시 오면 브라우저가 다시 돌리지 않으므로 끝에 매번 다른 번호를 붙입니다.

    스크립트 글에 «<»를 쓰면 안 됩니다: Streamlit이 st.html을 걸러낼 때(DOMPurify) «<» 뒤에 글자·숫자가
    오는 스크립트를 통째로 지웁니다. «n++<30» 때문에 되묻기로 내리는 스크립트가 실제 화면에서 한 번도
    돌지 않았고, 글이 «나갔는지»만 보는 자동 시험은 통과했습니다 (2026-11-17 실제 AI 화면에서 확인).
    비교는 «30>n»처럼 쓰고, 글자 값의 «<»는 유니코드 이스케이프(u003c)로 바꿉니다."""
    if "<" in js:
        raise ValueError("화면에 넣는 스크립트에 «<»가 있으면 Streamlit이 지웁니다 (ui._script 설명)")
    st.html(f"<script>{js} /* {time.monotonic_ns()} */</script>", unsafe_allow_javascript=True)


def scroll_top() -> None:
    """화면을 맨 위로. 단계가 바뀐 실행에서만 부름 (app/main.py): 소개 화면 아래쪽 «시작하기»를 누르면
    묻기 화면이 가운데부터 보였음 (2026-11-16)."""
    _script(
        SCROLL_TOP + "(function(){var m=document.querySelector('[data-testid=\"stMain\"]');"
        "if(m){m.scrollTop=0;}window.scrollTo(0,0);})();"
    )


def scroll_to(key: str, once: str) -> None:
    """이름 붙인 상자(st.container(key=…))가 보이게 스크롤. 상자가 그려질 때까지 3초쯤 기다림.

    once: 같은 것에는 한 번만 스크롤하게 하는 표시 (예: 되묻기마다 다른 글). 브라우저가 기억합니다.
    전에는 «새로 뜬 실행»에서만 스크립트를 냈는데, 실제 화면에서는 그 실행 바로 뒤에 다시 그리기가 이어져
    스크립트가 돌기 전에 사라졌고, 부드럽게(smooth) 내리는 것도 다시 그리는 동안 끊겼음 (2026-11-17 실제 AI
    화면에서 확인: 9px만 움직임). 그래서 상자가 보이는 동안은 실행마다 내고, 한 번만 도는 것은 브라우저가
    가리고, 한 번에 옮긴 뒤 화면이 자리를 잡는 동안 두 번 더 맞춥니다."""
    token = json.dumps(once, ensure_ascii=True).replace("<", "\\u003c")  # «<»는 위 _script 설명 참고
    _script(
        SCROLL_TO + "(function(){var t=" + token + ";if(window.__orScrolled===t){return;}var n=0;"
        "function at(){var el=document.querySelector('.st-key-" + key + "');"
        "if(el){el.scrollIntoView({block:'center'});}return !!el;}"
        "function go(){if(at()){window.__orScrolled=t;setTimeout(at,400);setTimeout(at,1000);}"
        "else if(30>n++){setTimeout(go,100);}}"
        "setTimeout(go,150);})();"
    )


def note(text: str) -> None:
    """안내 한 줄 (st.info). 이름 붙인 상자에 담아 CSS가 기본 파란색 대신 화면의 초록 계열을 입힘.
    한 화면에 한 번만 씁니다 (상자 이름이 겹치면 안 됨)."""
    with st.container(key="or_note"):
        st.info(text)


@st.dialog(msg.INTRO_TITLE, width="large")
def help_dialog(about: str = "") -> None:
    """«오름 사용법» 팝업 (화면 설계 7장). 예전엔 첫 화면에 늘 떠 있어 질문 칸이 밀렸음 (2026-11-10)."""
    # 세 칸으로 나누면 칸이 좁아 문장이 낱말 가운데서 끊겼음. 한 줄에 한 단계씩 (2026-11-15 사용자 제보)
    glance("", [(step, text, None) for step, text in msg.INTRO_STEPS], label_width="6rem")
    st.caption(msg.INTRO_NOTE + (f"  \n{about}" if about else ""))
    if st.button(msg.INTRO_OK, key="intro_ok", type="primary"):
        st.rerun()


LOGO = Path(__file__).resolve().parents[1] / "static" / "oreum-logo.png"


@lru_cache(maxsize=1)
def logo_src() -> str:
    """로고 그림(제주데이터허브의 고래 심볼, 2026-11-17 사용자 결정)을 글자로 바꾼 주소.
    주소(app/static/…)로 걸지 않고 화면 글 안에 넣음: 첫 화면부터 보이고, 정적 파일 경로에 기대지 않게."""
    return "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode("ascii")


def brand() -> str:
    """로고 칸 + 이름 + 부제 (HTML 조각). 머리글과 소개 화면이 같이 씀."""
    logo = f'<img src="{logo_src()}" alt="">'
    return (
        f'<div class="or-logo">{logo}</div><div>'
        f'<p class="or-title">{escape(msg.APP_TITLE)}</p>'
        f'<p class="or-sub">{escape(msg.APP_SUBTITLE)}</p></div>'
    )


def side_brand(caption: str) -> None:
    """사이드바 맨 위: 로고 칸 + 이름 + 부제, 그 아래 데이터 기간·AI 상태.
    본문 머리에 있던 것을 옮김 (2026-11-15 사용자 제보: 본문은 질문과 결과에 쓰고, 앱 정보는 옆으로)."""
    st.markdown(f'<div class="or-head">{brand()}</div>', unsafe_allow_html=True)
    # 날짜 범위(«2023-07-01 ~ 2026-08-31»)는 가운데서 줄이 바뀌지 않게 한 덩어리로 묶음
    st.caption(_DATE_RANGE.sub(r'<span class="or-nowrap">\g<0></span>', caption), unsafe_allow_html=True)


_DATE_RANGE = re.compile(r"\d{4}-\d{2}-\d{2} ~ \d{4}-\d{2}-\d{2}")


def header(about: str = "", on_home=None, busy: bool = False) -> None:
    """본문 맨 위 오른쪽의 «오름 소개»·«오름 사용법» 단추. 로고와 상태는 사이드바 맨 위(side_brand).
    busy: 작업(AI 계획·분석·보고서)이 도는 중. 그동안 «오름 소개»는 잠금 (누르면 하던 일이 끊겼음)."""
    with st.container(horizontal=True, vertical_alignment="top"):
        if on_home is not None:
            st.button(
                msg.LANDING_HOME, key="to_landing", icon=":material/landscape:", type="tertiary",
                width="content", on_click=on_home, disabled=busy,
            )  # fmt: skip
        if st.button(msg.HELP_BUTTON, key="help", icon=":material/help:", type="tertiary", width="content"):
            help_dialog(about)


def ask_title(title: str, lead: str) -> None:
    """첫 화면의 큰 질문 제목과 그 아래 한 줄 안내."""
    st.markdown(
        f'<p class="or-ask-title">{escape(title)}</p><p class="or-ask-lead">{escape(lead)}</p>',
        unsafe_allow_html=True,
    )


def steps(now: int) -> None:
    """① 묻기 → ② 받기 → ③ 받아 가기를 3칸 진행 막대로. 칸마다 그 단계에서 하는 일을 한 줄로 적고,
    지난 단계는 번호 대신 ✓로 바꿉니다 (지금 어디인지·무엇을 하는 곳인지 더 잘 보이게, 2026-11-15)."""
    cells = "".join(
        f'<div class="or-step {"now" if i == now else "done" if i < now else ""}"><i></i>'
        f"<span>{escape('✓' + s[1:] if i < now else s)}</span><small>{escape(hint)}</small></div>"
        for i, (s, hint) in enumerate(zip(msg.STEPS, msg.STEP_HINTS, strict=True))
    )
    st.markdown(f'<div class="or-steps">{cells}</div>', unsafe_allow_html=True)


@contextmanager
def card(title: str | None = None, *, hero: bool = False, quiet: bool = False):
    """테두리 카드. 제목은 질문형으로 («얼마나 늘었나?»).

    hero: 화면의 결론 (판정 카드). 테두리 대신 옅은 강조색 바탕으로 한 단계 위에 둠.
    quiet: 보조 정보 (재방문 코드 등). 테두리 없이 가볍게.
    모든 카드가 같은 무게로 보이던 것을 나눔 (2026-11-06 디자인 점검).
    """
    # 카드마다 이름을 붙여 CSS가 여백을 잡음 (바탕·테두리 없음). 번호는 화면마다 0부터 (inject_css가 되돌림)
    n = st.session_state.get("_or_cards", 0)
    st.session_state["_or_cards"] = n + 1
    key = "or_hero" if hero else "or_quiet" if quiet else f"or_card_{n}"
    with st.container(border=not (hero or quiet), key=key):
        if title:
            st.markdown(f'<p class="or-card-title">{escape(title)}</p>', unsafe_allow_html=True)
        yield


def verdict(verdict_key: str, headline: str | None = None, mark: str | None = None) -> None:
    """판정 배지 + 결론 한 줄. headline이 있으면 배지와 같은 말 대신 결론 문장(«…% 많았습니다»)을 씀.
    mark는 결론 뒤에 붙는 작은 근거 표시 («가짜 사건 40번과 견줌»)."""
    fg, bg = VERDICT_COLOR[verdict_key]
    st.markdown(
        f'<div class="or-verdict"><span class="or-badge" style="color:{fg};background:{bg}">'
        f"{escape(msg.VERDICT_SHORT[verdict_key])}</span>"
        f"<b>{escape(headline or msg.VERDICT_BADGE[verdict_key][1])}</b>{chip(mark) if mark else ''}</div>",
        unsafe_allow_html=True,
    )


def effect_strip(effect, tips: list[str] | None = None, real_tip: str | None = None) -> None:
    """가짜 사건(회색 점)들 사이에서 실제 사건(판정 색 점)이 어디쯤인지 한 줄로.

    오름은 신뢰 구간 대신 가짜 사건과 견주어 판정하므로, 그 견주기를 그대로 그립니다.
    값은 화면 안에서만 씁니다 (placebo_z는 기록·LLM으로 나가지 않음).
    tips·real_tip은 점에 마우스를 올렸을 때 보일 글 (어느 지역인지, 얼마나 벌어졌는지).
    tips는 회색 점 순서대로.
    점을 키우고 세로로 더 흩어, 붙어 있는 점도 하나씩 가리킬 수 있게 했습니다 (2026-11-13 사용자 제보).
    """
    zs, z = effect.placebo_z, effect.z
    if effect.verdict == "undecidable" or not zs or z is None:
        return
    lo, hi = min(*zs, z, 0.0), max(*zs, z, 0.0)
    pad = (hi - lo) * 0.06 or 1.0
    lo, hi = lo - pad, hi + pad
    w, h, mid = 640, 104, 52
    rows = (-30, -18, -6, 6, 18, 30)  # 회색 점을 흩는 세로 자리 (뜻 없음). 가운데 줄은 실제 사건 자리로 비움

    def tip(text: str | None) -> str:
        return f"<title>{escape(text)}</title>" if text else ""

    def x(v: float) -> float:
        return 12 + (v - lo) / (hi - lo) * (w - 24)

    named = tips if tips and len(tips) == len(zs) else [None] * len(zs)
    dots = "".join(
        f'<circle class="or-dot" cx="{x(v):.1f}" cy="{mid + rows[i * 5 % len(rows)]}" r="5" fill="#B4B2A9" '
        f'opacity="0.75" stroke="#FFFFFF" stroke-width="1">{tip(named[i])}</circle>'
        for i, v in enumerate(zs)
    )
    zero = x(0.0)
    rx = x(z)
    anchor = "end" if rx > w - 60 else "start" if rx < 60 else "middle"
    real = (
        f'<circle class="or-dot or-dot-real" cx="{rx:.1f}" cy="{mid}" r="10" fill="{DOT[effect.verdict]}" '
        f'stroke="#FFFFFF" stroke-width="2">{tip(real_tip)}</circle>'
        f'<text x="{rx:.1f}" y="{mid - 16}" font-size="11" fill="#3A3D39" text-anchor="{anchor}">'
        f"{escape(msg.STRIP_REAL)}</text>"
    )
    # 가로선 양 끝에 방향을 적음 («차이 없음» 글자와 겹치는 쪽은 뺌)
    ends = ""
    if zero > 190:
        ends += f'<text x="12" y="{h - 4}" font-size="11" fill="#6B6F6A">{escape(msg.STRIP_LEFT)}</text>'
    if zero < w - 190:
        ends += (
            f'<text x="{w - 12}" y="{h - 4}" font-size="11" fill="#6B6F6A" text-anchor="end">'
            f"{escape(msg.STRIP_RIGHT)}</text>"
        )
    svg = (
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" role="img" '
        f'aria-label="{escape(msg.STRIP_ARIA)}">'
        f'<line x1="12" x2="{w - 12}" y1="{mid}" y2="{mid}" stroke="#E3E5E1"/>'
        f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="12" y2="{h - 18}" stroke="#6B6F6A" '
        'stroke-dasharray="3 3"/>'
        f'<text x="{zero:.1f}" y="{h - 4}" font-size="11" fill="#6B6F6A" text-anchor="middle">'
        f"{escape(msg.STRIP_ZERO)}</text>{ends}{dots}{real}</svg>"
    )
    n = effect.n_placebo or len(zs)
    note = msg.STRIP_NOTE[effect.route].format(n=n) + msg.STRIP_NOTE_READ + msg.STRIP_NOTE_AXIS
    if effect.p is not None:  # p = (실제만큼 큰 가짜 사건 수 + 1) / (N + 1)
        m = max(1, round(effect.p * (n + 1))) - 1
        note += msg.STRIP_NOTE_SOME.format(m=m) if m else msg.STRIP_NOTE_NONE
    st.markdown(svg, unsafe_allow_html=True)
    if tips:  # 마우스 안내는 그림 바로 아래 따로 한 줄 (풀이 문단 가운데 묻혀 있었음, 2026-11-17)
        st.caption(f"**{msg.STRIP_NOTE_HOVER}**")
    st.caption(msg.bullets(note))


def chip(text: str) -> str:
    """문장 끝에 붙는 작은 표시 (HTML 조각). 그 말의 근거가 화면 어디에 있는지 가리킵니다."""
    style = (
        "font-size:0.8rem;color:#4F5450;background:#EEF0EC;border-radius:4px;"
        "padding:0.05rem 0.4rem;margin-left:0.4rem;white-space:nowrap"
    )
    return f'<span style="{style}">{escape(text)}</span>'


# 한글은 낱말 가운데서 줄이 바뀌지 않게 («계획은 확/인하고»로 끊겼음, 2026-11-15 사용자 제보).
# 화면 전체에 걸려면 CSS를 바꿔야 해서(패키지 확인 필요), 여기서 그리는 부품에만 줄마다 넣습니다.
KEEP_WORDS = "word-break:keep-all;overflow-wrap:break-word"


def glance(
    title: str,
    rows: list[tuple[str, str, str | None]],
    label_width: str = "2.6rem",
    by_sentence: bool = False,
) -> None:
    """«한눈에 보기»: 줄마다 (라벨, 문장, 근거 표시). 라벨 칸 + 문장 칸, 줄 사이에 옅은 선.

    결과 화면이 카드로 길게 이어져 결론·방법·주의할 점을 한 번에 볼 자리가 없었음 (2026-11-15).
    CSS 파일은 건드리지 않고 줄마다 style로 그립니다.
    """

    def cell(text: str) -> str:
        # by_sentence: 문장마다 줄을 바꿈. 긴 설명이 창 끝에서 «…보여 줄 / 때 써요»로 넘어갔음 (2026-11-17)
        return "<br>".join(escape(s) for s in msg.sentences(text)) if by_sentence else escape(text)

    body = "".join(
        '<div style="display:flex;gap:0.9rem;align-items:baseline;padding:0.45rem 0;'
        'border-top:1px solid #EFEDE6">'
        f'<span style="flex:0 0 {label_width};font-weight:600">{escape(label)}</span>'
        f'<span style="line-height:1.65">{cell(text)}{chip(mark) if mark else ""}</span></div>'
        for label, text, mark in rows
    )
    head = (
        f'<p style="font-size:0.9rem;color:#4F5450;margin:0.4rem 0 0.2rem">{escape(title)}</p>'
        if title
        else ""
    )
    st.markdown(f'<div style="{KEEP_WORDS}">{head}{body}</div>', unsafe_allow_html=True)


def section(no: int, title: str) -> None:
    """번호 붙은 구획 제목 («01 결과»). 번호 배지 + 큰 제목. 카드들을 결론·근거·한계·받아 가기로 묶습니다."""
    badge = (
        "display:inline-block;font-size:0.8rem;font-weight:600;color:#FFFFFF;background:#3A3D39;"
        "border-radius:5px;padding:0.1rem 0.4rem;margin-right:0.5rem;vertical-align:middle"
    )
    st.markdown(
        f'<div style="margin:3.2rem 0 0.2rem;{KEEP_WORDS}">'
        f'<span style="{badge}">{no:02d}</span>'
        f'<span style="font-size:1.5rem;font-weight:600;vertical-align:middle">{escape(title)}</span></div>',
        unsafe_allow_html=True,
    )


CHECK_ICON = {"ok": ("✓", "#0F6E56"), "warn": ("⚠", "#B26A00"), "info": ("•", "#6B6F6A")}


def check_list(items: list[tuple[str, str, str]]) -> None:
    """«믿어도 되나?» 목록. 줄마다 (종류, 항목 이름, 문장): 아이콘 칸 + 굵은 항목 이름 + 문장.

    문장이 길어 줄이 바뀌어도 아이콘 아래로 들어가지 않고 글 칸 안에서 이어집니다.
    검사한 것(✓ 통과, ⚠ 주의)과 검사가 아닌 참고(•)를 두 묶음으로 나누고 묶음마다 아이콘의 뜻을 적습니다.
    한 목록에 섞여 있어 «•»가 통과하지 못한 검사처럼 읽혔음 (2026-11-13 사용자 제보).
    """

    def group(head: str, rows: list[tuple[str, str, str]]) -> str:
        if not rows:
            return ""
        body = "".join(
            '<div style="display:flex;gap:0.6rem;align-items:baseline;padding:0.3rem 0">'
            f'<span style="flex:0 0 1.2rem;text-align:center;font-weight:600;color:{CHECK_ICON[kind][1]}">'
            f"{CHECK_ICON[kind][0]}</span>"
            f"<span><b>{escape(title)}</b><br>{escape(text)}</span></div>"
            for kind, title, text in rows
        )
        style = "font-size:0.9rem;color:#4F5450;margin:0.6rem 0 0.1rem"  # CSS 파일은 건드리지 않음
        return f'<p style="{style}">{escape(head)}</p>{body}'

    tests = [i for i in items if i[0] != "info"]
    notes = [i for i in items if i[0] == "info"]
    html = group(msg.CHECK_GROUP_TESTS, tests) + group(msg.CHECK_GROUP_NOTES, notes)
    st.markdown(f'<div style="{KEEP_WORDS}">{html}</div>', unsafe_allow_html=True)


def progress(done: int, total: int) -> None:
    pct = 0 if total == 0 else round(100 * done / total)
    st.markdown(f'<div class="or-progress"><i style="width:{pct}%"></i></div>', unsafe_allow_html=True)
