"""키 잠금 (oreum.keylock, oreum.config): 담당자 암호로 암호화해 두고, 풀었을 때만 읽힌다."""

import json

import pytest

from oreum import config, keylock

PW = "damdang-2026"
ANT = "sk-ant-test-0000000000000000"
OAI = "sk-test-1111111111111111"
HUB = "abcd-hub-test-2222"


@pytest.fixture
def env(tmp_path):
    return tmp_path / ".env"


@pytest.fixture(autouse=True)
def _forget():
    """풀린 상태는 프로세스 메모리에 있음: 시험끼리 넘어가지 않게."""
    yield
    keylock._open.clear()


def text(path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_잠금_파일이_없으면_전처럼_env에서_읽고_쓴다(env):
    assert config.lock_state(env) == "none"
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    assert config.read_env("ANTHROPIC_API_KEY", env) == ANT and ANT in text(env)
    assert config.saved_keys(env) == ["ANTHROPIC_API_KEY"]
    assert config.remove_keys(env) == 1 and config.read_env("ANTHROPIC_API_KEY", env) is None
    assert not config.lock_path(env).exists()


def test_잠그면_글자_그대로의_키가_디스크에_남지_않는다(env):
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.write_env("JEJU_HUB_KEY", HUB, env)
    config.write_env("JEJU_HUB_QUOTA_POP", "20000", env)
    assert config.start_lock(PW, env) == 2
    lock = config.lock_path(env)
    assert lock.name == "keys.lock" and lock.parent == env.parent
    for secret in (ANT, HUB, PW):
        assert secret not in text(env) and secret not in text(lock)
    assert "JEJU_HUB_QUOTA_POP=20000" in text(env)  # 비밀이 아닌 값은 그대로
    assert config.lock_state(env) == "open"  # 방금 암호를 넣은 사람은 다시 넣지 않아도 됨
    assert config.read_env("ANTHROPIC_API_KEY", env) == ANT and config.read_env("JEJU_HUB_KEY", env) == HUB
    assert json.loads(text(lock))["names"] == ["ANTHROPIC_API_KEY", "JEJU_HUB_KEY"]


def test_오름을_다시_켜면_잠겨_있고_암호로만_풀린다(env, monkeypatch):
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.start_lock(PW, env)
    keylock._open.clear()  # 서버를 껐다 켬
    assert config.lock_state(env) == "locked"
    assert config.read_env("ANTHROPIC_API_KEY", env) is None
    assert config.saved_keys(env) == ["ANTHROPIC_API_KEY"]  # 잠겨 있어도 무엇이 저장됐는지는 앎
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-environ")
    assert config.read_env("ANTHROPIC_API_KEY", env) is None  # 잠근 키는 다른 길로 읽히지 않음
    with pytest.raises(keylock.WrongPassword):
        config.unlock_keys("wrong-password", env)
    assert config.lock_state(env) == "locked"
    config.unlock_keys(PW, env)
    assert config.lock_state(env) == "open" and config.read_env("ANTHROPIC_API_KEY", env) == ANT
    config.relock_keys(env)
    assert config.read_env("ANTHROPIC_API_KEY", env) is None


def test_잠겨_있으면_키를_바꾸거나_지울_수_없다(env):
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.start_lock(PW, env)
    keylock._open.clear()
    before = text(config.lock_path(env))
    with pytest.raises(keylock.Locked):
        config.write_env("ANTHROPIC_API_KEY", "sk-ant-someone-else", env)
    with pytest.raises(keylock.Locked):
        config.write_env("OPENAI_API_KEY", OAI, env)  # 새 키도 잠금 파일에만 들어감
    with pytest.raises(keylock.Locked):
        config.remove_keys(env)
    assert text(config.lock_path(env)) == before and OAI not in text(env)
    config.write_env("JEJU_HUB_QUOTA_POP", "20000", env)  # 비밀이 아닌 값은 잠금과 상관없음
    assert config.read_env("JEJU_HUB_QUOTA_POP", env) == "20000"


def test_풀려_있으면_키를_더하고_바꾸고_지운다(env):
    config.start_lock(PW, env)  # 키 없이 암호부터 정함 (처음 키를 저장할 때)
    assert config.saved_keys(env) == []
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.write_env("OPENAI_API_KEY", OAI, env)
    assert ANT not in text(env) and OAI not in text(env)
    config.write_env("OPENAI_API_KEY", "", env)
    assert config.saved_keys(env) == ["ANTHROPIC_API_KEY"]
    keylock._open.clear()
    config.unlock_keys(PW, env)  # 바꾼 내용이 파일에 남아 있음
    assert config.read_env("ANTHROPIC_API_KEY", env) == ANT and config.read_env("OPENAI_API_KEY", env) is None
    assert config.remove_keys(env) == 1
    assert config.lock_state(env) == "none" and config.saved_keys(env) == []  # 파일째 지움: 암호를 새로 정함


def test_잠근_뒤_env에_같은_키가_남아_있어도_저장하면_지운다(env):
    config.start_lock(PW, env)
    env.write_text(f"ANTHROPIC_API_KEY={ANT}\n", encoding="utf-8")  # 누가 손으로 적어 둠
    config.write_env("ANTHROPIC_API_KEY", "sk-ant-new-3333", env)
    assert "sk-ant" not in text(env) and config.read_env("ANTHROPIC_API_KEY", env) == "sk-ant-new-3333"


def test_암호는_8자_이상이고_바꿀_때는_지금_암호를_확인한다(env):
    with pytest.raises(keylock.WeakPassword):
        config.start_lock("short", env)
    assert config.lock_state(env) == "none"
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.start_lock(PW, env)
    with pytest.raises(keylock.WrongPassword):
        config.change_lock_password("not-the-password", "another-pass-1", env)
    with pytest.raises(keylock.WeakPassword):
        config.change_lock_password(PW, "short", env)
    config.change_lock_password(PW, "another-pass-1", env)
    keylock._open.clear()
    with pytest.raises(keylock.WrongPassword):
        config.unlock_keys(PW, env)
    config.unlock_keys("another-pass-1", env)
    assert config.read_env("ANTHROPIC_API_KEY", env) == ANT


def test_이미_잠금이_있으면_새로_만들지_않는다(env):
    config.write_env("ANTHROPIC_API_KEY", ANT, env)
    config.start_lock(PW, env)
    with pytest.raises(keylock.KeyLockError):
        config.start_lock("someone-else-pw", env)  # 덮어쓰면 담당자의 키를 잃음
    keylock._open.clear()
    config.unlock_keys(PW, env)
    assert config.read_env("ANTHROPIC_API_KEY", env) == ANT


def test_깨진_잠금_파일은_멈추지_않고_알린다(env):
    config.lock_path(env).write_text("{깨짐", encoding="utf-8")
    assert config.lock_state(env) == "broken"
    assert config.read_env("ANTHROPIC_API_KEY", env) is None and config.saved_keys(env) == []
    with pytest.raises(keylock.KeyLockError):
        config.unlock_keys(PW, env)


def test_같은_암호라도_파일마다_다르게_암호화된다(tmp_path):
    a, b = tmp_path / "a" / ".env", tmp_path / "b" / ".env"
    for e in (a, b):
        e.parent.mkdir()
        config.start_lock(PW, e)
        config.write_env("ANTHROPIC_API_KEY", ANT, e)
    da, db = (json.loads(text(config.lock_path(e))) for e in (a, b))
    assert da["salt"] != db["salt"] and da["token"] != db["token"]


def test_패키지와_저장소에_잠금_파일이_들어가지_않는다():
    import sys

    sys.path.insert(0, str(config.ROOT / "scripts"))
    import build_package as bp
    import check_package as cp

    assert bp.FORBIDDEN.search("keys.lock") and "keys.lock" in cp.FORBID
    assert "keys.lock" in (config.ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "keys.lock" not in {f.as_posix() for f in bp.app_files()}
