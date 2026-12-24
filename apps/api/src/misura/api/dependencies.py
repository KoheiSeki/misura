from collections.abc import AsyncGenerator
from functools import lru_cache

import httpx
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from misura.auth.jwt_verifier import JwtVerifier, TokenVerificationError
from misura.auth.principal import Principal
from misura.core.config import get_settings
from misura.core.errors import AuthenticationError
from misura.db.session import session_scope

_bearer = HTTPBearer(auto_error=False)


@lru_cache
def get_jwt_verifier() -> JwtVerifier:
    settings = get_settings()

    def fetch_jwks() -> dict[str, object]:
        response = httpx.get(settings.jwks_url, timeout=5.0)
        response.raise_for_status()
        return response.json()

    return JwtVerifier(
        issuer=settings.jwt_issuer,
        audience=settings.supabase_jwt_audience,
        allowed_algorithms=settings.allowed_jwt_algorithms,
        jwks_provider=fetch_jwks,
    )


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    verifier: JwtVerifier = Depends(get_jwt_verifier),
) -> Principal:
    if credentials is None:
        raise AuthenticationError
    try:
        return verifier.verify(credentials.credentials)
    except TokenVerificationError as error:
        raise AuthenticationError from error


async def get_user_session(
    principal: Principal = Depends(get_principal),
) -> AsyncGenerator[AsyncSession]:
    """認証した利用者の RLS が効く session を、リクエストごとに 1 つ渡す。

    利用者は、リクエストの JWT を検証して作った `Principal` から取る。リクエストの本文や URL の値は
    使わない。呼び出し側が、他人の id を渡せないようにするため。`get_principal` に依存するので、
    認証を通らない利用者の session は作れない。

    session は 1 transaction で、レスポンスを返した後に commit される。リクエストの途中で
    `session.commit()` を呼ぶと、利用者の設定が消えて、以降のクエリは 0 行になる。

    Args:
        principal: 認証済みの利用者。

    Yields:
        利用者が設定された session。
    """
    async with session_scope(user_id=principal.user_id) as session:
        yield session
