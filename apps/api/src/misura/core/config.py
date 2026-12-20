from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境変数(`MISURA_` で始まる名前)と `.env`、`.env.local` から読む、アプリの設定。

    値は、フィールド名を大文字にして `MISURA_` を付けた環境変数で渡す。未知の環境変数は、
    無視する。

    Attributes:
        keyword_search_backend: keyword 検索の実装(`MISURA_KEYWORD_SEARCH_BACKEND`)。
            `scan` は、検索のたびに全件の本文を語に分ける今の方式で、既定。`stored_terms` は、
            書き込み時に保存した語(`capture_terms`)を引く方式。`stored_terms` を選んでも、
            語の表が最新でない行が残っている間は、検索が `scan` を使う。上の 2 つ以外の値は、
            起動時に失敗する。値の名前は、`misura.modules.captures.constants` の
            `CAPTURE_KEYWORD_BACKEND_*` と同じにする(テストで確かめている)。
    """

    model_config = SettingsConfigDict(
        env_prefix="MISURA_", env_file=(".env", ".env.local"), extra="ignore"
    )

    supabase_url: str = "https://example.supabase.co"
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_algorithms: str = "ES256"
    cors_origins: str = "http://localhost:3000"

    database_url: str = ""

    redis_url: str = "redis://localhost:6379/0"

    jev_api_key: SecretStr = SecretStr("")

    open_ai_api_key: SecretStr = SecretStr("")
    open_ai_base_url: str = ""
    open_ai_model: str = ""
    open_ai_timeout_seconds: float = 30.0

    open_ai_embedding_api_key: SecretStr = SecretStr("")
    open_ai_embedding_base_url: str = ""
    open_ai_embedding_model: str = ""

    keyword_search_backend: Literal["scan", "stored_terms"] = "scan"

    @property
    def allowed_jwt_algorithms(self) -> frozenset[str]:
        algorithms = frozenset(
            value.strip() for value in self.supabase_jwt_algorithms.split(",") if value.strip()
        )
        if not algorithms:
            raise ValueError("MISURA_SUPABASE_JWT_ALGORITHMS must not be empty")
        return algorithms

    @property
    def jwt_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.jwt_issuer}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
