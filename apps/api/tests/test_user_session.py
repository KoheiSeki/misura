import inspect
import json
from collections.abc import AsyncGenerator
from importlib import import_module
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.params import Depends as DependsParam

from misura.auth.principal import Principal

session_module = import_module("misura.db.session")
dependencies_module = import_module("misura.api.dependencies")


class _FakeSession:
    """session に渡された文と、commit、rollback の順を残す偽物。"""

    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    async def execute(self, statement: object, params: dict[str, Any] | None = None) -> None:
        self.events.append(("execute", (str(statement), params or {})))

    async def commit(self) -> None:
        self.events.append(("commit", None))

    async def rollback(self) -> None:
        self.events.append(("rollback", None))

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> _FakeSession:
    fake = _FakeSession()
    monkeypatch.setattr(session_module, "_session_factory", lambda: lambda: fake)
    return fake


@pytest.mark.asyncio
async def test_session_scope_sets_the_user_before_anything_else(session: _FakeSession) -> None:
    user_id = uuid4()

    async with session_module.session_scope(user_id=user_id) as scoped:
        # 本体の処理の前に、利用者が設定されている
        assert scoped is session
        [(kind, (sql, params))] = session.events
        assert kind == "execute"
        assert "set_config" in sql
        # Supabase の auth.uid() が読む設定。policy は、auth.uid() で利用者を決める
        assert "request.jwt.claims" in sql
        # 第 3 引数が true(transaction の中だけ有効)。false だと、プールの接続に残って、漏れる
        assert sql.replace(" ", "").lower().endswith(",true)")
        # 値は、sub に利用者の id を持つ JSON
        claims = [json.loads(value) for value in params.values() if isinstance(value, str)]
        assert [claim["sub"] for claim in claims] == [str(user_id)]

    assert session.events[-1] == ("commit", None)


@pytest.mark.asyncio
async def test_session_scope_does_not_set_a_user_for_the_worker(session: _FakeSession) -> None:
    # worker は、RLS を迂回するロールで接続するので、利用者を設定しない
    async with session_module.session_scope():
        pass

    assert session.events == [("commit", None)]


@pytest.mark.asyncio
async def test_session_scope_rolls_back_and_re_raises_after_setting_the_user(
    session: _FakeSession,
) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        async with session_module.session_scope(user_id=uuid4()):
            raise RuntimeError("boom")

    assert session.events[-1] == ("rollback", None)
    assert ("commit", None) not in session.events


@pytest.mark.asyncio
async def test_get_user_session_opens_a_scope_for_the_authenticated_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[UUID | None] = []

    class _Scope:
        def __init__(self, user_id: UUID | None) -> None:
            opened.append(user_id)

        async def __aenter__(self) -> object:
            return "session"

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(
        dependencies_module, "session_scope", lambda *, user_id=None: _Scope(user_id)
    )
    principal = Principal(user_id=uuid4(), permissions=frozenset())

    agen: AsyncGenerator[Any] = dependencies_module.get_user_session(principal)
    yielded = await agen.__anext__()
    await agen.aclose()

    assert yielded == "session"
    assert opened == [principal.user_id]


def test_get_user_session_depends_on_the_authenticated_principal() -> None:
    # 認証を通らない利用者の session は、作れない
    parameter = inspect.signature(dependencies_module.get_user_session).parameters["principal"]

    assert isinstance(parameter.default, DependsParam)
    assert parameter.default.dependency is dependencies_module.get_principal


@pytest.mark.parametrize(
    ("module_name", "factory_name"),
    [
        ("misura.modules.captures.router", "_get_capture_service"),
        ("misura.modules.digests.router", "_get_digest_service"),
    ],
)
def test_the_routers_use_the_user_session(module_name: str, factory_name: str) -> None:
    # 利用者を設定しない session に、つなぎ間違えると、RLS で 1 行も見えなくなる
    factory = getattr(import_module(module_name), factory_name)
    parameter = inspect.signature(factory).parameters["session"]

    assert isinstance(parameter.default, DependsParam)
    assert parameter.default.dependency is dependencies_module.get_user_session
