import pytest
from pydantic import ValidationError

from misura.core.config import Settings


def test_the_monthly_limit_defaults_to_3000(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISURA_AI_MONTHLY_CALL_LIMIT", raising=False)

    assert Settings(_env_file=None).ai_monthly_call_limit == 3000


def test_a_limit_below_one_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    # 画面が、上限で割って割合を出すため
    monkeypatch.setenv("MISURA_AI_MONTHLY_CALL_LIMIT", "0")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
