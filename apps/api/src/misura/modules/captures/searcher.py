from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.embedding import TextEmbedder
from misura.db import session_scope
from misura.modules.captures.constants import CAPTURE_SEARCH_MODE_KEYWORD
from misura.modules.captures.service import CaptureService
from misura.modules.captures.types import Capture, SearchCapturesQuery


class CaptureSearcher:
    """検索語の embedding(AI)と、DB の検索を、決まった順番で実行する。

    AI を先に呼び、終わってから transaction を開く。接続を持ったまま AI を待つと、AI が遅いときに
    プールの接続を使い切り、ほかのリクエストまで待たせるため。`CaptureService` は、開いた session を
    受け取って作るので、この順番を中では決められない。worker で job の関数が持つ役割を、api の検索で
    受け持つ。
    """

    def __init__(
        self, embedder: TextEmbedder, build_service: Callable[[AsyncSession], CaptureService]
    ) -> None:
        """検索に使う部品を受け取って保持する。

        Args:
            embedder: 検索語を embedding にする。
            build_service: session から `CaptureService` を作る関数。session を開くのが AI の後に
                なるので、作り終えたサービスではなく、作り方を受け取る。
        """

        self._embedder = embedder
        self._build_service = build_service

    async def search(self, query: SearchCapturesQuery) -> list[Capture]:
        """所有者の完了した Capture を検索する。

        keyword 検索は、embedding を使わないので、AI を呼ばない。AI が失敗したときは、session を
        開かずに終わる。

        Args:
            query: 所有者、検索語、検索方式。session の RLS も、この所有者で設定する。

        Returns:
            順位の高い順の Capture。

        Raises:
            EmbeddingProviderError: semantic と hybrid で、検索語の embedding を作れなかったとき。
                keyword に切り替えず、そのまま上げる。
        """

        query_embedding = None
        if query.mode != CAPTURE_SEARCH_MODE_KEYWORD:
            query_embedding = await self._embedder.embed_text(query.q)
        async with session_scope(user_id=query.user_id) as session:
            return await self._build_service(session).search_captures(query, query_embedding)
