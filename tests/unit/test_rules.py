import pytest
import yaml
from pydantic import ValidationError

from oreum.config import RULES_PATH
from oreum.rules import Rules, load_rules


@pytest.fixture
def raw() -> dict:
    with RULES_PATH.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_레포의_rules_yaml을_읽는다():
    rules = load_rules()
    assert rules.version >= 1
    assert rules.placebo.spatial_min_n == 19
    assert rules.gate.min_cell_count == 10


def test_해시는_내용이_같으면_같다(raw):
    assert Rules.model_validate(raw).hash == load_rules().hash
    assert len(load_rules().hash) == 12


def test_해시는_값이_바뀌면_달라진다(raw):
    raw["verdict"]["weak_p"] = 0.2
    assert Rules.model_validate(raw).hash != load_rules().hash


def test_strong_p가_weak_p보다_크면_거부(raw):
    raw["verdict"]["strong_p"] = 0.2
    with pytest.raises(ValidationError):
        Rules.model_validate(raw)


def test_모르는_항목은_거부(raw):
    raw["verdict"]["strongp"] = 0.05
    with pytest.raises(ValidationError):
        Rules.model_validate(raw)


def test_반출_정책_개정일과_그림_형식이_있다():
    gate = load_rules().gate
    assert gate.policy_version == "2026-09-01"
    assert set(gate.figure_formats) <= {"png", "jpg"}
    assert "{dataset}" in gate.source_label


def test_시드는_32비트_안():
    assert 0 <= load_rules().seed < 2**32


def test_시간_경로_사건_길이_상한이_창_9개와_맞는다():
    rules = load_rules()
    # idea 4장: 쓸 수 있는 창 = floor((225 - L) / 7) + 1, 최소 9개
    lookback_usable = 225
    windows = (lookback_usable - rules.windows.max_event_days) // rules.placebo.temporal_step_days + 1
    assert windows >= rules.placebo.temporal_min_n
