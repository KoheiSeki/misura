"""OpenAI 互換の embedding API を使う、`TextEmbedder` の実装。

API キーが設定されているときに、本物の embedding を作る。キーが無いときの fake は、
別の module(`fake_embedder`)が受け持つ。
"""

from typing import Protocol

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)

from misura.ai.embedding import (
    CAPTURE_EMBED_DIMENSIONS,
    CAPTURE_EMBED_VERSION,
    Embedding,
    EmbeddingProviderError,
)
from misura.ai.usage import AI_OPERATION_EMBED_DOCUMENT, AiCallRecorder, AiOperation, track_ai_call
from misura.core.config import get_settings


class EmbeddingModelClient(Protocol):
    """`ProviderTextEmbedder` が使う client の形。テストで fake に差し替えるための型。

    port ではない。実装は同じファイルの `SdkEmbeddingClient` だけで、外部依存を切り離す
    目的はない。テストが、`SdkEmbeddingClient` を継承しない fake を渡しても、型の検査が
    通るようにするために置いている。
    """

    async def create_embedding(self, *, text: str, model: str, dimensions: int) -> list[float]:
        """本文を API に 1 回送り、ベクトルを、検証せずに返す。

        要求は 1 回だけにし、実装の中で再試行しない。再試行は、呼び出し側(job の retry)
        に任せる。両方で再試行すると、回数が掛け算で増え、障害の間に API へ負荷をかけ
        続けるため。ベクトルの長さの確認は、`ProviderTextEmbedder` が行う。

        Args:
            text: embedding にする本文。
            model: embedding のモデル名。
            dimensions: 求める次元数。

        Returns:
            API が返したベクトル。

        Raises:
            EmbeddingProviderError: timeout、接続失敗、429、5xx。一時的な障害で、呼び出し
                側が再試行できる。
        """

        ...


class SdkEmbeddingClient:
    """OpenAI 互換の API に、embedding を要求する client。

    接続先、キー、timeout は設定から読む。呼び出しのたびに SDK の client を作り、使い終わったら
    閉じる。閉じないと、呼ぶたびに接続が漏れる。漏れた接続が、後から回収されるときに、同じ
    event loop で開いた別の接続(評価の pgroonga の接続など)を、止めてしまうことがあるため。
    """

    def __init__(
        self,
        recorder: AiCallRecorder | None = None,
        *,
        operation: AiOperation = AI_OPERATION_EMBED_DOCUMENT,
    ) -> None:
        """記録係と、記録する処理の種類を受け取る。

        `operation` は、呼ぶたびに変わらず、記録にしか使わない。`embed_text` の引数にすると、
        記録をしない fake や評価まで受け取ることになるので、ここで受ける。

        Args:
            recorder: AI の呼び出しの記録係。None なら記録しない。
            operation: 記録する処理の種類。本文か、検索語か。
        """

        self._recorder = recorder
        self._operation: AiOperation = operation

    async def create_embedding(self, *, text: str, model: str, dimensions: int) -> list[float]:
        """本文を OpenAI 互換の API に 1 回送り、先頭のベクトルを返す。

        SDK の再試行は切る(`max_retries=0`)。再試行は、呼び出し側(job の retry)に任せる。
        両方で再試行すると、回数が掛け算で増え、障害の間に API へ負荷をかけ続けるため。

        一時的な障害(timeout、接続失敗、429、5xx)だけを `EmbeddingProviderError` にする。
        それ以外の API の失敗(400 など)は、設定や入力の誤りで、再試行しても直らないので、
        そのまま送出する。

        Args:
            text: embedding にする本文。
            model: embedding のモデル名。
            dimensions: 求める次元数。API が、この次元に切り詰めて返す。

        Returns:
            API が返した、先頭のベクトル。長さが `dimensions` と同じかは、確かめない。

        Raises:
            EmbeddingProviderError: timeout、接続失敗、429、5xx。
        """

        async with AsyncOpenAI(
            api_key=get_settings().open_ai_embedding_api_key.get_secret_value(),
            base_url=get_settings().open_ai_embedding_base_url or None,
            timeout=get_settings().open_ai_timeout_seconds,
            max_retries=0,
        ) as client:
            try:
                async with track_ai_call(
                    self._recorder,
                    operation=self._operation,
                    model=model,
                ) as tokens:
                    response = await client.embeddings.create(
                        model=model, input=text, dimensions=dimensions
                    )
                    if response.usage is not None:
                        tokens.input_tokens = response.usage.prompt_tokens
                return list(response.data[0].embedding)
            except (
                APITimeoutError,
                APIConnectionError,
                RateLimitError,
                InternalServerError,
            ) as error:
                raise EmbeddingProviderError() from error


class ProviderTextEmbedder:
    """`TextEmbedder` の、OpenAI 互換の API を使う実装。

    次元数は引数で受ける。本番は既定の `CAPTURE_EMBED_DIMENSIONS` のままで、評価は、
    DB を変えずに、他の次元との semantic 検索の差を測るために変える。
    """

    def __init__(
        self,
        client: EmbeddingModelClient | None = None,
        *,
        dimensions: int = CAPTURE_EMBED_DIMENSIONS,
    ) -> None:
        """embedding を作る client と、求める次元数を受け取る。

        Args:
            client: embedding を作る client。None なら `SdkEmbeddingClient`。
            dimensions: 求める次元数。API に渡し、返ってきたベクトルの長さの確認にも使う。
        """

        self._client = client or SdkEmbeddingClient()
        self._dimensions = dimensions

    async def embed_text(self, text: str) -> Embedding:
        """本文を 1 回 API に送り、embedding にする。

        返ってきたベクトルの長さが、求めた次元数と違うときは、使わずに例外にする。
        次元の違うベクトルは、保存済みのものと比べられず、順位を黙って狂わせるため。

        版(`CAPTURE_EMBED_VERSION`)は、次元数によらず同じ。次元の違うベクトルを、
        同じ検索に混ぜると、版の確認を通り抜けて、比べる段階で失敗する。評価の run では、
        1 つの embedder で、文書と質問の両方を作る

        Args:
            text: embedding にする本文。

        Returns:
            ベクトルと、モデル名、次元数、版。

        Raises:
            EmbeddingProviderError: 一時的な障害のとき、またはベクトルの長さが違うとき。
        """

        model = get_settings().open_ai_embedding_model
        vector = await self._client.create_embedding(
            text=text, model=model, dimensions=self._dimensions
        )
        if len(vector) != self._dimensions:
            raise EmbeddingProviderError()
        return Embedding(
            vector=tuple(vector),
            model=model,
            dimensions=self._dimensions,
            version=CAPTURE_EMBED_VERSION,
        )
