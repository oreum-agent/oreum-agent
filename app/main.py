"""Streamlit 진입점. 실행: uv run streamlit run app/main.py --server.address 127.0.0.1

화면은 소개(landing) → ① 묻기(ask → review) → ② 받기(get) → ③ 받아 가기(result). 상태는 st.session_state.step.
"""

import html
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

from oreum.report import messages as msg

# 브라우저 탭 아이콘: 로고와 같은 고래 (2026-11-17 사용자 결정. 전에는 산 이모지)
ICON = Path(__file__).resolve().parent / "static" / "oreum-favicon.png"
st.set_page_config(page_title=msg.APP_TITLE, page_icon=str(ICON), layout="wide")
# 처음 실행에서는 아래 import(pandas·matplotlib 등)가 오래 걸려 빈 화면이 됨 → 먼저 안내를 띄움 (고도화 7)
_loading = st.empty()
if "views.ask" not in sys.modules:
    _loading.info(msg.APP_LOADING)

from views import jobs, state, ui  # noqa: E402
from views.ask import ask_view, review_view  # noqa: E402
from views.landing import landing_view  # noqa: E402
from views.result import get_view, result_view  # noqa: E402

from oreum import __version__, config, keylock  # noqa: E402
from oreum.config import key_shape_ok, mask_key, read_env, remove_keys, saved_keys, write_env  # noqa: E402
from oreum.data import bundle, ingest  # noqa: E402
from oreum.data.hub import QUOTA_ENV, daily_quota  # noqa: E402
from oreum.llm import KEY_OF, default_model, make_client, model_options, provider_of  # noqa: E402
from oreum.pipeline import (  # noqa: E402
    clear_runs,
    draft_from_revisit,
    list_runs,
    other_runs,
    remove_runs,
    run_dirs,
)
from oreum.plan.check import plan_check  # noqa: E402
from oreum.report.revisit import RevisitCodeError, decode, format_code  # noqa: E402
from oreum.rules import default_rules  # noqa: E402

_loading.empty()
ss = st.session_state
# 주소를 새로 열면 소개부터 (2026-11-15 사용자 요청). 센터 PC는 여럿이 같이 써서 «봤음»을 PC에 기억하지 않음.
# 다만 시작한 뒤 새로고침하면 소개로 돌아가 버려서(같은 날 사용자 제보), 시작했다는 표시를 주소에만 남김:
# 새로고침은 묻기부터, 주소를 새로 열거나 «이용 마치기» 뒤에는 표시가 없어 다시 소개부터
ss.setdefault("step", "ask" if st.query_params.get("started") else "landing")
if ss.step != "landing":  # 소개에서 돌아온 첫 실행: 담아 둔 칸의 값을 칸(과 아래 모델 고르기)보다 먼저 되살림
    state.restore_widgets()
# 끌어다 놓은 파일은 이 화면(session)의 보관함에만 둠: 다른 브라우저 화면과 섞이지 않고, 화면이 닫히면 사라짐
ingest.use_uploads(ss.setdefault("uploads", {}))
if ended := st.query_params.get("ended"):  # «이용 마치기»가 새로 연 화면: 마쳤다고 한 번 알리고 주소를 되돌림
    n, _, files = ended.partition(".")
    if files.isdigit() and n.isdigit():
        st.toast(msg.END_USE_DONE_RUNS.format(n=int(n), files=int(files)))
    else:
        st.toast(msg.END_USE_DONE)
    del st.query_params["ended"]
rules = default_rules()
# 설정에서 고른 모델. 고르지 않았으면 키가 있는 회사의 모델 (판정 규칙이 아니라 규칙 해시에는 들어가지 않음)
model = ss.get("model") or default_model(rules.llm.model)
if model != rules.llm.model:
    rules = rules.model_copy(update={"llm": rules.llm.model_copy(update={"model": model})})
ss.client = make_client(provider_of(model))

STEP_INDEX = {"ask": 0, "review": 0, "get": 1, "result": 2}


def _to_landing() -> None:
    """머리글 «오름 소개»: 소개를 다시 보고 «시작하기»로 있던 단계에 돌아옴.

    소개 화면에서는 사이드바와 본문 칸이 그려지지 않아 브라우저가 칸의 값(스위치, 질문, 폼)을 잊음.
    떠나기 전에 값을 따로 담아 두고 돌아올 때 다시 넣음 (views/state.py, 2026-11-16).
    """
    state.keep_widgets()
    ss.landing_from = ss.step
    ss.step = "landing"


def _status() -> str:
    """데이터 기간과 AI 연결 상태 두 줄. 로고와 함께 사이드바 맨 위에 둠 (2026-11-15 사용자 제보)."""
    cov = bundle.coverage()
    period = msg.DATA_PERIOD.format(start=cov[0], end=cov[1]) if cov else msg.DATA_NONE
    name = model_options().get(model, {}).get("name", model)
    if ss.client:
        ai = msg.AI_ON.format(name=name)
    elif config.lock_state() == "locked" and KEY_OF[provider_of(model)] in saved_keys():
        ai = msg.AI_LOCKED  # 키는 있는데 담당자가 아직 풀지 않음 («키가 없어»라고 하면 틀림)
    elif not read_env(KEY_OF[provider_of(model)]):  # 고른 모델의 회사 키가 없음 (GPT인데 OpenAI 키 없음)
        ai = msg.AI_NO_KEY.format(name=name, key=msg.SETTING_AI_KEYS[provider_of(model)])
    else:
        ai = msg.AI_OFF
    return f"{period}  \n{ai}"


def header() -> None:
    # 버전·규칙 번호는 «오름 사용법» 창 안에 (2026-11-15 사용자 제보), 본문 맨 아래에도 한 줄 (footer)
    about = msg.ABOUT_VERSION.format(app=__version__, rules=rules.version, hash=rules.hash)
    ui.header(about, on_home=_to_landing, busy=jobs.busy())
    ui.steps(STEP_INDEX[ss.step])


PAST_RUNS_SHOWN = 5  # 사이드바 «만든 보고서»에 보이는 건수 (새것부터). 전에는 10건이라 사이드바가 길어졌음


def _past_runs() -> None:
    """만든 보고서 (고도화 3): 같은 날 여러 분석을 해도 앞에서 보고서를 만든 계획으로 돌아갈 수 있게.
    보고서를 만들 때 생기는 run.json으로 목록을 만들므로, 분석만 한 것은 남지 않습니다.
    이 화면(session)에서 만든 것만 보입니다: 서버를 켜 둔 채 사람이 바뀌어도 앞 사람의 질문·판정이
    보이지 않게 (2026-11-11. 전에는 «오름을 켠 뒤 만든 것 전부»였음).
    단추는 «계획 다시 보기» 하나를 사이드바 폭 전체로 (두 칸이면 글자가 잘렸음, 2026-11-11 사용자 시험).
    docx는 runs 폴더에 그대로 있어, 다시 열 때는 탐색기로 엽니다."""
    mine = ss.get("my_runs", [])
    runs = list_runs(only=mine, limit=PAST_RUNS_SHOWN)
    if not runs:
        return
    with st.expander(msg.PAST_RUNS.format(n=len(runs))):
        for i, r in enumerate(runs):
            # 한 건이 한 상자: 어디까지가 한 건인지 보이게 (전에는 줄만 이어져 경계가 안 보였음).
            # 판정·때·대상·코드를 한 덩어리로 써서 세로 길이를 줄임 (전에는 네 덩어리, 2026-11-18 사용자)
            with st.container(border=True):
                # 코드는 제 줄에, 가운데서 끊기지 않게 (전에는 «…0GG4-» / «00YT»로 쪼개졌음)
                code = f'<br><span class="or-code">{format_code(r.code)}</span>' if r.code else ""
                st.markdown(
                    f'<div class="or-past"><b>{html.escape(r.outcome)}</b> '
                    f'<span class="or-past-when">{r.created_at:%m-%d %H:%M}</span><br>'
                    f"{html.escape(r.title)}{code}</div>",
                    unsafe_allow_html=True,
                )
                if st.button(msg.PAST_PLAN, key=f"past_plan_{i}", width="stretch"):
                    state.set_plan(r.plan, plan_check(r.plan, rules), loaded=True)
                    st.rerun()
        if len(mine) > len(runs):  # 더 만든 것이 있음: 파일은 그대로 있고 목록에서만 내림
            st.caption(msg.PAST_RUNS_MORE.format(n=PAST_RUNS_SHOWN))


def _refresh_model() -> None:
    """«AI 모델» 칸의 «(키 있음)» 글자를 다시 내려보내게 고른 값을 다시 적습니다 (_remove_keys 설명)."""
    if "model" in ss:
        ss.model = ss.model


def _staff() -> bool:
    """«담당자 암호» 칸의 암호가 맞는지 봅니다. 맞으면 키도 풀립니다. 칸은 늘 비웁니다.

    키를 풀 때뿐 아니라 넣기·바꾸기·지우기·다시 잠그기에도 부릅니다: 풀려 있는 동안에도 이용자가
    담당자의 키를 바꾸거나 지울 수 없게 (2026-11-16).
    """
    pw, ss.lock_pw = ss.get("lock_pw") or "", ""
    if not pw:
        ss.lock_note = ("warning", msg.LOCK_NEED_PW)
        return False
    try:
        config.unlock_keys(pw)
    except keylock.TooManyTries as e:
        ss.lock_note = ("warning", msg.LOCK_WAIT.format(sec=e.seconds))
    except keylock.WrongPassword:
        ss.lock_note = ("warning", msg.LOCK_WRONG)
    except keylock.KeyLockError:
        ss.lock_note = ("error", msg.LOCK_BROKEN)
    else:
        return True
    return False


def _new_password() -> str | None:
    """«새 암호» 두 칸을 읽고 비웁니다. 서로 다르거나 짧으면 알리고 None."""
    new, again = ss.get("lock_new") or "", ss.get("lock_again") or ""
    ss.lock_new = ss.lock_again = ""
    if new != again:
        ss.lock_note = ("warning", msg.LOCK_MISMATCH)
    elif len(new) < keylock.MIN_PASSWORD:
        ss.lock_note = ("warning", msg.LOCK_WEAK)
    else:
        return new
    return None


# 암호·키 칸의 자동 완성: Streamlit의 기본값(new-password)은 브라우저가 «안전한 비밀번호 만들기»를 권하게 함.
# 이 칸들은 웹사이트 계정의 암호가 아니라 이 PC의 담당자 암호와 API 키라서 끔 (2026-11-17 사용자 제보).
# 브라우저가 이 값을 따르지 않을 수 있음 (Chrome은 암호 칸의 off를 무시하기도 함): 그때는 그대로 둠
PW_AUTO = "off"


def _set_lock() -> None:
    """«암호 정하기» 콜백: 담당자 암호를 처음 정합니다. 글자 그대로 있던 키는 암호화해 옮깁니다."""
    if (new := _new_password()) is None:
        return
    try:
        config.start_lock(new)
    except keylock.KeyLockError:
        ss.lock_note = ("error", msg.LOCK_BROKEN)
        return
    ss.lock_note = ("success", msg.LOCK_SET_DONE)
    _refresh_model()


def _unlock() -> None:
    if _staff():
        ss.lock_note = ("success", msg.LOCK_UNLOCKED)
        _refresh_model()


def _relock() -> None:
    if _staff():
        config.relock_keys()
        ss.lock_note = ("success", msg.LOCK_RELOCKED)
        _refresh_model()


def _change_password() -> None:
    """«새 암호로 바꾸기» 콜백. 지금 암호(«담당자 암호» 칸)가 맞아야 합니다."""
    new = _new_password()
    if new is None:
        ss.lock_pw = ""
        return
    if _staff():  # 지금 암호 확인 (여기서 풀림) → 풀린 키를 새 암호로 다시 잠금
        path = config.lock_path()
        keylock.rekey(path, new)
        ss.lock_note = ("success", msg.LOCK_CHANGE_DONE)


def _save_key(provider: str, name: str) -> None:
    """«키 저장» 콜백. 스크립트보다 먼저 돌아서 이번 화면부터 새 키가 반영됩니다. 칸은 비웁니다."""
    value = (ss.get(f"key_{provider}") or "").strip()
    ss[f"key_{provider}"] = ""  # 어느 경우든 붙여 넣은 키를 화면에 남기지 않음
    if not value:
        ss.lock_pw = ""
        ss.key_empty = provider
        return
    if not key_shape_ok(name, value):  # 다른 칸의 키: 저장하지 않음
        ss.lock_pw = ""
        ss.key_wrong = provider
        return
    if not _staff():
        return
    write_env(name, value)
    ss.key_saved = provider
    _refresh_model()


def _remove_keys() -> None:
    """«키 지우기» 콜백. 스크립트보다 먼저 돌아서 이번 화면부터 «저장된 키»·머리글·모델 목록이 바뀝니다.

    «AI 모델» 칸은 고른 모델이 그대로면 브라우저가 전에 받은 글자(«… (키 있음)»)를 계속 보여 줌
    (2026-11-11 실제 서버에서 확인. 자동 시험에는 안 보임). 고른 값을 다시 적어 새 글자를 내려보내게 함.
    """
    ss.keys_remove_ok = False
    if config.lock_state() != "none" and not _staff():  # 잠금이 있으면 담당자만 지움
        return
    ss.keys_removed = remove_keys()
    _refresh_model()


def _save_quota() -> None:
    """«허브 하루 호출 한도» 콜백. 계획 점검의 한도 안내와 보충 멈춤이 이 숫자를 따름."""
    n = int(ss.get("hub_quota_pop") or 0)
    if n > 0:
        write_env(QUOTA_ENV["pop"], str(n))
        ss.quota_saved = n


def _end_use() -> None:
    """«이용 마치기»: 서버를 켜 둔 채 다음 사람에게 넘길 때 이 화면을 비웁니다 (2026-11-11 여러 이용자 대책).

    «새 질문»과 달리 내가 만든 보고서 목록, 올린 파일, 설정 선택까지 모두 비웁니다. 보고서 파일은 반출
    신청 전일 수 있어 확인한 때만 지우고, 남기면 다음 사람이 첫 화면에서 «전에 만든 보고서» 안내를 봅니다.
    AI·허브 키는 센터 담당자가 넣는 것이라 건드리지 않습니다.
    """
    with st.expander(msg.END_USE):
        st.caption(msg.END_USE_NOTE)
        mine = run_dirs(ss.get("my_runs", []))
        delete = False
        if mine:
            st.caption(msg.END_USE_RUNS.format(n=len(mine)))
            delete = st.checkbox(msg.END_USE_DELETE, key="end_use_delete")
        if ss.get("center_folder"):  # 오름이 지우지 않는 것도 알림
            st.caption(msg.LEAVE_CSV.format(path=ss.center_folder))
        if st.button(msg.END_USE_GO, key="end_use_go", disabled=jobs.busy()):
            files = remove_runs(mine) if delete else 0
            ingest.clear_uploads()
            for k in list(ss.keys()):
                del ss[k]
            # 상태만 지우면 칸의 값(재방문 코드, 스위치, 질문)은 브라우저에 남아 다음 사람에게 보임
            # (2026-11-11 실제 서버에서 확인. 자동 시험에는 안 보임). 화면을 새로 열어 새 session으로 시작
            done = f"{len(mine)}.{files}" if delete else "1"
            st.html(
                f"<script>window.location.replace(window.location.pathname + '?ended={done}')</script>",
                unsafe_allow_javascript=True,
            )
            st.stop()


def sidebar() -> None:
    with st.sidebar:
        ui.side_brand(_status())
        if st.button(msg.NEW_QUESTION):
            # 같은 사람이 이어서 쓰는 것이라, 내가 만든 보고서 목록과 «그대로 두기» 답은 남김.
            # 가상 미리 보기는 끄고 재방문 코드 칸은 비움 (views/state.py)
            state.new_question()
            st.rerun()
        st.subheader(msg.SIDEBAR_REVISIT)
        if ss.pop("revisit_clear", False):  # 코드를 불러온 다음 실행: 칸이 그려지기 전에 비움 (2026-11-16)
            ss.revisit_code = ""
        # 입력칸(사이드바 폭 전체, 코드가 잘리지 않게) + 아래 «불러오기». 한 양식(form)이라 Enter로도
        # 불러오고, 글자를 치다 바로 버튼을 눌러도 친 값이 함께 넘어감 (예전엔 Enter에 반응 없음, 2026-11-10)
        with st.form("revisit", border=False):
            code = st.text_input(
                msg.SIDEBAR_REVISIT,
                key="revisit_code",
                label_visibility="collapsed",
                placeholder="XXXX-XXXX-XXXX-XXXX",
            )
            go = st.form_submit_button(msg.SIDEBAR_REVISIT_GO, key="revisit_go")
        if go:
            try:
                if not code.strip():
                    raise RevisitCodeError(msg.REVISIT_EMPTY)
                plan = decode(code)
            except RevisitCodeError as e:
                ss.revisit_error = (ss.step, str(e))  # 오류가 난 단계에서만 보임 (넘어가면 지움)
                st.toast(msg.REVISIT_FAIL.format(why=e))  # 사이드바를 안 보고 있어도 보이게 오른쪽 위에도
            else:
                ss.pop("revisit_error", None)
                draft = draft_from_revisit(plan)
                # 불러온 계획이라 AI 계획 시간·기록이 없고 (전엔 앞 AI 계획의 «n번 고쳤고»가 남았음),
                # 앞 계획으로 확인한 센터 파일·분석도 맞지 않음 (views/state.py)
                state.set_plan(draft, plan_check(draft, rules), loaded=True)
                ss.bundle_pref = plan.bundle
                ss.revisit_clear = True  # 불러온 코드는 칸에 남기지 않음 (실패했을 때는 고쳐 쓰게 남김)
                st.toast(msg.REVISIT_LOADED)
                st.rerun()
        # 다시 그려져도 다음에 불러오기를 누를 때까지 남기되, 다른 단계로 넘어가면 지움
        # (예전엔 분석을 다 마친 결과 화면까지 «코드를 적어 주세요»가 남았음, 2026-11-10 패키지 점검 ②)
        err = ss.get("revisit_error")
        if err and err[0] == ss.step:
            st.error(err[1])
        elif err:
            ss.pop("revisit_error")
        _past_runs()
        st.subheader(msg.SETTINGS)
        st.toggle(msg.SETTING_SYNTHETIC, key="synthetic", help=msg.lines(msg.SETTING_SYNTHETIC_HELP))
        st.toggle(msg.SETTING_NETWORK, key="allow_network", help=msg.lines(msg.SETTING_NETWORK_HELP))
        keys = {p: (KEY_OF[p], label) for p, label in msg.SETTING_AI_KEYS.items()}
        keys["hub"] = ("JEJU_HUB_KEY", msg.SETTING_HUB_KEY)  # 센터가 자기 허브 키를 넣음
        with st.expander(msg.SETTING_KEYS):  # 키 칸 3개를 접어 둠 (센터 담당자가 처음 한 번 넣음)
            lock = config.lock_state()
            if lock == "none":  # 담당자 암호를 정하기 전: 키 칸은 아직 없음 (글자 그대로 저장하지 않음)
                st.caption(msg.LOCK_SET_NOTE)
                if n_plain := len(saved_keys()):
                    st.caption(msg.LOCK_SET_PLAIN.format(n=n_plain))
                # 한 양식(form): 둘째 칸에 치고 바로 단추를 눌러도 두 칸의 값이 함께 넘어감. 전에는 같은
                # 암호를 넣어도 «서로 다르다»가 나올 때가 있었음 (2026-11-17 사용자 제보)
                with st.form("lock_set_form", border=False):
                    st.text_input(msg.LOCK_PW_NEW, type="password", key="lock_new", autocomplete=PW_AUTO)
                    st.text_input(msg.LOCK_PW_AGAIN, type="password", key="lock_again", autocomplete=PW_AUTO)
                    st.form_submit_button(msg.LOCK_SET_GO, key="lock_set", on_click=_set_lock)
                st.caption(msg.LOCK_FORGOT)
            elif lock == "broken":
                st.error(msg.LOCK_BROKEN)
            else:
                st.caption(msg.LOCK_OPEN if lock == "open" else msg.LOCK_LOCKED)
                st.text_input(msg.LOCK_PW, type="password", key="lock_pw", autocomplete=PW_AUTO)
                if lock == "locked":
                    st.button(msg.LOCK_UNLOCK, key="lock_unlock", on_click=_unlock)
                else:
                    st.button(msg.LOCK_RELOCK, key="lock_relock", on_click=_relock)
            if note := ss.pop("lock_note", None):
                getattr(st, note[0])(note[1])
            stored = saved_keys()
            for provider, (name, label) in keys.items() if lock in ("locked", "open") else []:
                if lock == "locked" and name in stored:
                    shown = msg.SETTING_AI_KEY_LOCKED
                else:
                    shown = msg.SETTING_AI_KEY_SAVED.format(masked=mask_key(read_env(name)))
                st.caption(f"{label}: {shown}")
                st.text_input(
                    label, type="password", key=f"key_{provider}", label_visibility="collapsed",
                    autocomplete=PW_AUTO,
                )  # fmt: skip
                # 저장은 on_click으로: 화면을 그리기 전에 저장해야 «저장된 키»·머리글·모델 목록이 바로 바뀜
                st.button(
                    msg.SETTING_AI_KEY_SAVE,
                    key=f"save_{provider}",
                    on_click=_save_key,
                    args=(provider, name),
                )
                if ss.get("key_saved") == provider:
                    st.success(msg.SETTING_AI_KEY_DONE)
                elif ss.get("key_empty") == provider:
                    st.warning(msg.SETTING_KEY_EMPTY)
                elif ss.get("key_wrong") == provider:
                    st.warning(msg.SETTING_KEY_WRONG)
            ss.pop("key_wrong", None)
            ss.pop("key_saved", None)
            ss.pop("key_empty", None)
            # 허브 하루 호출 한도: 키마다 달라(증량 승인) 이 PC에서 정함 (2026-11-10)
            st.number_input(
                msg.SETTING_HUB_QUOTA,
                min_value=1,
                step=1000,
                value=daily_quota("pop"),
                key="hub_quota_pop",
                help=msg.lines(msg.SETTING_HUB_QUOTA_HELP),
                on_change=_save_quota,
            )
            if ss.get("quota_saved"):
                st.success(msg.SETTING_HUB_QUOTA_DONE.format(n=ss.pop("quota_saved")))
            # 키 지우기 (담당자용): «기록 지우기»처럼 확인 뒤에만. 지울 키가 없으면 보이지 않음
            if lock in ("locked", "open") and st.checkbox(msg.LOCK_CHANGE, key="lock_change"):
                # «암호 정하기»와 같은 꼴: 새 암호 두 칸과 단추를 한 양식으로 (둘째 칸에 치고 바로 눌러도
                # 두 값이 함께 넘어감). 지금 암호는 위 «담당자 암호» 칸의 값을 그대로 씀
                with st.form("lock_change_form", border=False):
                    st.text_input(msg.LOCK_PW_NEW, type="password", key="lock_new", autocomplete=PW_AUTO)
                    st.text_input(msg.LOCK_PW_AGAIN, type="password", key="lock_again", autocomplete=PW_AUTO)
                    st.form_submit_button(msg.LOCK_CHANGE_GO, key="lock_change_go", on_click=_change_password)
                st.caption(msg.LOCK_FORGOT)
            if n_keys := len(saved_keys()):
                st.caption(msg.KEYS_REMOVE_NOTE)
                ok = st.checkbox(msg.KEYS_REMOVE_OK.format(n=n_keys), key="keys_remove_ok")
                st.button(
                    msg.KEYS_REMOVE_GO,
                    key="keys_remove_go",
                    disabled=not ok or jobs.busy(),
                    on_click=_remove_keys,
                )
            if ss.get("keys_removed"):
                st.success(msg.KEYS_REMOVE_DONE.format(n=ss.pop("keys_removed")))
        options = model_options()
        models = list(options)
        default = default_model(default_rules().llm.model)
        st.selectbox(
            msg.SETTING_MODEL,
            models,
            index=models.index(default) if default in models else 0,
            format_func=lambda m: (
                msg.SETTING_MODEL_OPTION.format(**options[m])
                + (
                    msg.SETTING_MODEL_HAS_KEY
                    if read_env(KEY_OF[options[m]["provider"]])
                    else msg.SETTING_MODEL_LOCKED
                    if config.lock_state() == "locked" and KEY_OF[options[m]["provider"]] in saved_keys()
                    else msg.SETTING_MODEL_NO_KEY
                )
            ),
            key="model",
            placeholder=msg.FORM_PICK,  # 기본값 «Choose an option»이 화면 읽기에 영어로 나왔음 (2026-11-08)
        )
        _end_use()
        with st.expander(msg.CLEAR_RUNS):
            st.caption(msg.CLEAR_RUNS_CONFIRM)
            ok = st.checkbox(msg.CLEAR_RUNS_OK, key="clear_ok")  # «이번 결과 지우기»처럼 확인 뒤에만
            if st.button(msg.CLEAR_RUNS_GO, disabled=not ok):
                st.success(msg.CLEAR_RUNS_DONE.format(n=clear_runs()))


def _open_notice(opened: bool) -> None:
    ss.old_runs_open = opened


def old_runs_notice() -> None:
    """이 화면이 만들지 않은 보고서가 남아 있으면 첫 화면에서 묻습니다 (2026-11-10, 화면 기준은 11-11).

    같은 PC를 여러 사람이 쓰면 앞 사람의 결과가 남습니다. 저절로 지우면 반출 신청 전 파일을 잃을 수 있어,
    확인을 받은 뒤에만 지웁니다. «그대로 두기»는 이 브라우저 화면에서만 다시 묻지 않습니다.
    처음에는 한 줄(건수 + «자세히»)로만 뜨고, 누르면 전체 상자가 펼쳐집니다 (2026-11-16: 전체 상자가
    1024~1366px 창에서 질문 칸 오른쪽 절반과 «종료일» 칸을 덮었음).
    """
    if ss.step != "ask" or ss.get("old_runs_kept"):
        return
    old = other_runs(ss.get("my_runs", []))
    if not old:
        return
    # 본문 안의 노란 상자 대신 화면 오른쪽 아래에 떠 있는 알림창으로 (2026-11-15 사용자 제보).
    # 확인 칸과 단추가 있어 st.toast로는 못 하고, 이름 붙인 상자를 CSS(.st-key-or_notice…)로 띄움
    if not ss.get("old_runs_open"):
        with st.container(key="or_notice_mini", horizontal=True, vertical_alignment="center"):
            mini = msg.OLD_RUNS_MINI.format(n=len(old))
            st.markdown(f'<p class="or-notice-mini">{mini}</p>', unsafe_allow_html=True, width="content")
            st.button(
                msg.OLD_RUNS_MORE, key="old_runs_more", type="tertiary", on_click=_open_notice, args=(True,)
            )
        return
    last = max(datetime.fromtimestamp(d.stat().st_mtime) for d in old)
    with st.container(key="or_notice"):
        with st.container(horizontal=True, vertical_alignment="center"):
            title = f'<p class="or-notice-title">{msg.OLD_RUNS_TITLE}</p>'
            st.markdown(title, unsafe_allow_html=True, width="content")
            st.button(
                msg.OLD_RUNS_LESS, key="old_runs_less", type="tertiary", on_click=_open_notice, args=(False,)
            )
        st.warning(msg.lines(msg.OLD_RUNS_NOTE.format(n=len(old), last=last)))  # 문장마다 한 줄
        ok = st.checkbox(msg.OLD_RUNS_OK, key="old_runs_ok")
        c1 = c2 = st.container(horizontal=True)  # 단추 둘을 나란히
        if c1.button(msg.OLD_RUNS_GO, disabled=not ok, key="old_runs_go"):
            files = remove_runs(old)
            ss.old_runs_kept = True
            st.toast(msg.OLD_RUNS_DONE.format(n=len(old), files=files))
            st.rerun()
        if c2.button(msg.OLD_RUNS_KEEP, key="old_runs_keep"):
            ss.old_runs_kept = True
            st.rerun()


ui.inject_css()
# «다 그렸음» 표시는 맨 위에 (2026-11-10): 맨 끝에 두었더니 분석·AI 계획·보고서처럼 화면 가운데서 오래 도는
# 동안엔 표시가 없어, 첫 화면 가림막(packaging/first_load.css)이 진행 상자를 덮었음 (분석 6초 내내).
# 맨 위는 어느 화면에서나 같은 자리라 화면을 다시 그려도 바로 다시 그려짐.
ui.ready()
# 주소의 «시작했음» 표시: 소개를 지나오면 붙여서 새로고침해도 소개로 돌아가지 않게 함.
# 붙였던 표시가 사라졌으면 브라우저 «뒤로»를 누른 것 → 머리글 «오름 소개»와 같이 소개로 (2026-11-16: 전에는
# 표시만 다시 붙고 화면은 그대로였음). 작업 중에는 가지 않음 (하던 일이 끊김)
_started = bool(st.query_params.get("started"))
if ss.step != "landing" and not _started:
    if ss.get("url_started") and not jobs.busy():
        _to_landing()
    else:
        st.query_params["started"] = "1"
        _started = True
ss.url_started = _started
# 단계가 바뀐 실행에서는 화면을 맨 위로 (2026-11-16: 소개 아래쪽 «시작하기»를 누르면 묻기 화면이 가운데부터
# 보였음). 자리는 늘 두고(st.empty) 바뀔 때만 채워, 아래 부품의 차례가 실행마다 달라지지 않게 함
_top = st.empty()
if ss.get("shown_step") != ss.step:
    ss.shown_step = ss.step
    with _top:
        ui.scroll_top()


def footer() -> None:
    """본문 맨 아래 한 줄: 원본 데이터 문장과 앱·규칙 버전 (2026-11-16: 새 디자인에서 사라졌던 것)."""
    about = msg.ABOUT_VERSION.format(app=__version__, rules=rules.version, hash=rules.hash)
    st.caption(f"{msg.FOOTER_DATA_STAYS} {about}")


# 소개는 머리글·단계 막대·사이드바 없이 한 화면으로. st.stop()으로 끊지 않음: 끊으면 Streamlit이 그려지지 않은
# 칸의 값을 서버에만 남겨, 돌아왔을 때 화면(기본값)과 서버(옛 값)가 어긋남 (지우기 확인 칸 등, 2026-11-16)
if ss.step == "landing":
    landing_view()
else:
    header()
    sidebar()
    if ss.step == "ask":
        ask_view(rules)
    elif ss.step == "review":
        review_view(rules)
    elif ss.step == "get":
        get_view(rules)
    else:
        result_view(rules)
    footer()
    if ss.step == "ask":  # 떠 있는 알림창이라 본문 차례와 상관없이 맨 끝에 (질문 칸을 밀지 않게, 2026-11-15)
        old_runs_notice()
