from typing import get_args

import pytest
from pydantic import ValidationError

from misura.core.config import Settings
from misura.modules.captures.constants import (
    CAPTURE_KEYWORD_BACKEND_SCAN,
    CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
)


def test_the_keyword_search_backend_defaults_to_the_stored_terms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MISURA_KEYWORD_SEARCH_BACKEND", raising=False)

    assert Settings(_env_file=None).keyword_search_backend == "stored_terms"


def test_the_keyword_search_backend_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MISURA_KEYWORD_SEARCH_BACKEND", "scan")

    assert Settings(_env_file=None).keyword_search_backend == "scan"


def test_an_unknown_backend_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MISURA_KEYWORD_SEARCH_BACKEND", "pgroonga")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_setting_accepts_exactly_the_backends_named_in_the_constants() -> None:
    # `Literal` には、定数を書けない(リテラルだけ)。設定の側に名前を書き、定数と食い違えば
    # このテストが落ちる。`core` が `modules` を import する向きを、作らないため
    annotation = Settings.model_fields["keyword_search_backend"].annotation

    assert set(get_args(annotation)) == {
        CAPTURE_KEYWORD_BACKEND_SCAN,
        CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
    }
    assert (
        Settings.model_fields["keyword_search_backend"].default
        == CAPTURE_KEYWORD_BACKEND_STORED_TERMS
    )
