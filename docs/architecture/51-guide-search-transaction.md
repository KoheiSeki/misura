# 51. 実装ガイド: 検索の AI の呼び出しを、transaction の外に出す

作成: 2026-12-30。ブランチ: `refactor/search-transaction`

## 1. 何を直すか

検索は、DB の接続を持ったまま、検索語の embedding(外部の API)を待っている。文書 42 で worker の job を直したときに、別の改善として残した。

- 接続のプールは、1 プロセスで最大 5 本。embedding の timeout は 30 秒。API が遅いと、検索 5 件で接続を使い切り、一覧や記録の作成も待たされる
- job と同じ決まり「**AI を先に呼び、終わってから transaction を開く**」にそろえる

```text
今:   session を開く → 記録を読む → embedding(AI) → 結果を読む → 閉じる
変更: embedding(AI) → session を開く → 記録を読む → 結果を読む → 閉じる
```

検索の結果、API の形、AI が失敗したときの応答(500)は変わらない。migration も無い。

### 誰が順番を決めるか

`get_user_session` は、リクエストの初めに利用者の設定(`set_config`)を実行し、その時点で接続を取る。`CaptureService` は開いた session を受け取って作られるので、service の中の順番を変えるだけでは直らない。

検索の流れを受け持つ `CaptureSearcher` を足す。worker で、job の関数が持っている役割と同じ。

| 場所 | 役割 |
|---|---|
| router | 入力を受け取り、`CaptureSearcher` を呼び、応答の形にする |
| `CaptureSearcher` | embedding を作るか決め、AI の後に transaction を開く |
| `CaptureService` | DB を読んで順位を付ける。AI は呼ばない |

選ばなかった案:

- **router で AI を呼ぶ:** ほかの経路と、router の責務が合わなくなる
- **`CaptureService` の中で AI を呼ぶ:** session が先に開いているので、接続を持ったまま待つ問題が残る
- **`CaptureService` が自分で session を開く:** 作成や更新など、すべての処理に影響する

## 2. 直す場所

下の順に書く。docstring は、実装のあとにまとめて直す。

### 2-1. `modules/captures/search.py`

AI を呼ぶのをやめ、作り終えた embedding を受け取る。待つものが無くなるので、2 つとも `async` を外す。

```python
def rank_captures_by_hybrid(
    documents: Sequence[SearchDocument],
    *,
    user_id: UUID,
    query: str,
    query_embedding: Embedding,
    rrf_k: int = _RRF_K,
    ...
) -> list[UUID]:
    keyword = ...  # 今のまま
    semantic = rank_captures_by_semantic(
        documents, user_id=user_id, query_embedding=query_embedding
    )
    return fuse_rankings_by_rrf(...)  # 今のまま


def rank_captures_by_semantic(
    documents: Sequence[SearchDocument], *, user_id: UUID, query_embedding: Embedding
) -> list[UUID]:
```

- `rank_captures_by_semantic` の `query` は使わなくなるので消す。中の `embed_query` は `query_embedding` に置き換える
- `rank_captures_by_hybrid` の `query` は、キーワード検索が使うので残す
- `TextEmbedder` の import は消す

### 2-2. `modules/captures/service.py`

コンストラクタから `embedder` と `self._embedder` を消す。使っていたのは検索だけ。`search_captures` は、embedding を引数で受け取る。

```python
async def search_captures(
    self, query: SearchCapturesQuery, query_embedding: Embedding | None
) -> list[Capture]:
    if query.mode == CAPTURE_SEARCH_MODE_KEYWORD:
        ranked = await self._rank_keyword(query)
    elif query_embedding is None:
        raise ValueError("query_embedding is required for semantic and hybrid search")
    elif query.mode == CAPTURE_SEARCH_MODE_SEMANTIC:
        ranked = await self._rank_semantic(query, query_embedding)
    else:
        ranked = await self._rank_hybrid(query, query_embedding)
    ...  # 後ろは今のまま
```

- embedding が無いときに、黙ってキーワード検索へ切り替えない。つなぎ間違いに気づけなくなるため
- `_rank_semantic` と `_rank_hybrid` は、`query_embedding: Embedding` を受け取り、2-1 の関数に渡す。この 2 つは DB を読むので `async` のまま。2-1 の関数の前の `await` は消す
- `SearchCapturesQuery`(`types.py`)は変えない。利用者の入力だけを持つ形のままにする

### 2-3. `modules/captures/searcher.py`(新規)

```python
class CaptureSearcher:
    def __init__(
        self,
        embedder: TextEmbedder,
        build_service: Callable[[AsyncSession], CaptureService],
    ) -> None:
        self._embedder = embedder
        self._build_service = build_service

    async def search(self, query: SearchCapturesQuery) -> list[Capture]:
        query_embedding = None
        if query.mode != CAPTURE_SEARCH_MODE_KEYWORD:
            query_embedding = await self._embedder.embed_text(query.q)
        async with session_scope(user_id=query.user_id) as session:
            return await self._build_service(session).search_captures(query, query_embedding)
```

- `session_scope` は `misura.db.session` から import する
- **`user_id=` を忘れない。** 省くと、利用者を設定しないまま検索する
- service は session が無いと作れないので、作り方(`build_service`)を受け取る

### 2-4. `modules/captures/router.py`

service の組み立てを関数に分け、検索と、ほかの経路の両方で使う。

```python
def _get_capture_service(session: AsyncSession = Depends(get_user_session)) -> CaptureService:
    return _build_capture_service(session)


def _get_capture_searcher() -> CaptureSearcher:
    return CaptureSearcher(build_text_embedder(), _build_capture_service)


def _build_capture_service(session: AsyncSession) -> CaptureService:
    ...  # 今の _get_capture_service の中身。embedder の行は消す
```

検索の経路は、引数の `service` を `searcher` に置き換える。`service` を残すと、AI の前に session が開く。

```python
    searcher: CaptureSearcher = Depends(_get_capture_searcher),
):
    query = SearchCapturesQuery(user_id=principal.user_id, q=q, mode=mode)
    captures = await searcher.search(query)
```

### 2-5. `jobs/process_capture_job.py`

- `_service(session, embedder)` を `_service(session)` にする。4 か所の呼び出しも直す
- `embedder = build_text_embedder()` を消し、`CaptureAnalyzer(..., embedder=build_text_embedder(), ...)` に直接書く

### 2-6. `evals/search.py`

`embedder` は、文書の embedding にも使うので残す。2-1 の関数を呼ぶ 3 か所で、`await` を消し、`embedder=embedder` を次に置き換える。`rank_captures_by_semantic` に渡していた `query` は消す。

```python
query_embedding=await embedder.embed_text(query)
```

## 3. 確認

```bash
cd apps/api
uv run ruff check src tests && uv run ty check src && uv run pytest tests
```

新しいテストは次の 2 つ。ほかは、引数の変更に合わせただけ。

| テスト | 確かめること |
|---|---|
| `tests/test_capture_search_transaction.py` | AI を呼んでから session を開く。キーワード検索は AI を呼ばない。AI が失敗したら session を開かない |
| `tests/test_capture_search_service.py` の最後 | embedding が無い意味検索は、例外にする |

## 4. この PR でしないこと

AI の使用量の記録(文書 50)。この PR の後に、同じ形で足す。session を開く前に AI を呼ぶので、検索でも、呼んだ直後に使用量を書ける。
