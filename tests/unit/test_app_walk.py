"""화면을 무작위 순서로 누비며 앱이 멈추지 않는지 (tests/walk.py, AI 비용 없음).

매번 짧게(시드 4개 × 20동작)만 돌립니다. 길게: uv run python -m tests.walk --seeds 50 --steps 50
"""

import pytest

from tests.walk import walk


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_무작위_순서로_눌러도_앱이_멈추지_않는다(seed, tmp_path):
    w = walk(seed, steps=20, tmp=tmp_path, ai=seed % 2 == 1)
    assert w.failure is None, f"{w.failure}\n동작: {w.actions}"
