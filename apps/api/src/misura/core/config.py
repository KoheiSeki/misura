from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境変数(`MISURA_` で始まる名前)と `.env`、`.env.local` から読む、アプリの設定。

    値は、フィールド名を大文字にして `MISURA_` を付けた環境変数で渡す。未知の環境変数は、
    無視する。

    Attributes:
        keyword_search_backend: keyword 検索の実装(`MISURA_KEYWORD_SEARCH_BACKEND`)。
            `stored_terms` は、書き込み時に保存した語(`capture_terms`)を引く方式で、既定。
            起動時に、sudachi の辞書を先に読む。語の表が最新でない行が残っている間は、
            `stored_terms` でも、検索は `scan` を使う。`scan` は、検索のたびに全件の本文を語に
            分ける、これまでの方式。`stored_terms` に問題が出たときに、設定だけで戻せるよう
            残してある。この 2 つ以外の値は、起動時に失敗する。値の名前は、
            `misura.modules.captures.constants` の `CAPTURE_KEYWORD_BACKEND_*` と同じにする
            (テストで確かめている)。
        ai_monthly_call_limit: 利用者 1 人が 1 か月に AI を呼べる回数の上限
            (`MISURA_AI_MONTHLY_CALL_LIMIT`)。全員同じ値で、既定は 3000。使用量の画面が、
            この値で割って割合を出すので、1 より小さい値は、起動時に失敗する。
        sentry_dsn: エラーの送り先(`MISURA_SENTRY_DSN`)。空なら、Sentry に送らない。
        langsmith_api_key: AI の呼び出しの記録を送る、LangSmith の API キー
            (`MISURA_LANGSMITH_API_KEY`)。空なら送らない。
        langsmith_endpoint: LangSmith の API の URL(`MISURA_LANGSMITH_ENDPOINT`)。登録した地域で
            決まる。既定は米国(GCP)。
        langsmith_send_content: AI に渡した文と応答も送るか(`MISURA_LANGSMITH_SEND_CONTENT`)。
            利用者の記録が外に出るので、手元(`local`)以外で有効にすると、起動時に失敗する。
    """

    model_config = SettingsConfigDict(
        env_prefix="MISURA_", env_file=(".env", ".env.local"), extra="ignore"
    )

    environment: str = "local"
    release: str = "unknown"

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

    keyword_search_backend: Literal["scan", "stored_terms"] = "stored_terms"

    ai_monthly_call_limit: int = Field(default=3000, ge=1)

    sentry_dsn: str = ""

    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_send_content: bool = False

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

    @model_validator(mode="after")
    def _keep_content_out_of_deployed_environments(self) -> Self:
        """手元以外で、本文を LangSmith に送る設定を拒否する。

        黙って無効にせず、起動を失敗させる。設定の誤りに、本文が外に出る前に気づけるようにする
        ため。
        """

        if self.langsmith_send_content and self.environment != "local":
            raise ValueError(
                "MISURA_LANGSMITH_SEND_CONTENT is allowed only in the local environment"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
