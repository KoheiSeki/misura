from uuid import UUID

import pytest
from embedding_helpers import one_hot

from misura.ai.embedding import CAPTURE_EMBED_DIMENSIONS, CAPTURE_EMBED_VERSION, Embedding
from misura.ai.fake_embedder import CAPTURE_EMBED_FAKE_MODEL, FakeTextEmbedder
from misura.modules.captures.constants import (
    CAPTURE_SEARCH_MODE_HYBRID,
    CAPTURE_SEARCH_MODE_KEYWORD,
    CAPTURE_SEARCH_MODE_SEMANTIC,
    CAPTURE_SEARCH_MODES,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_PENDING,
)
from misura.modules.captures.search import (
    SearchDocument,
    fuse_rankings_by_rrf,
    rank_capture_by_keyword,
    rank_captures_by_hybrid,
    rank_captures_by_semantic,
)

_OWNER_ID = UUID(int=1)
_OTHER_USER_ID = UUID(int=2)


def _document(
    capture_id: int,
    text: str,
    *,
    user_id: UUID = _OWNER_ID,
    status: str = CAPTURE_STATUS_COMPLETED,
    embedding: Embedding | None = None,
) -> SearchDocument:
    return SearchDocument(
        capture_id=UUID(int=capture_id),
        user_id=user_id,
        status=status,
        text=text,
        embedding=embedding,
    )


class _StubEmbedder:
    """質問ごとに決めたベクトルを返す embedder。hybrid の順位を、手で計算できるようにする。"""

    def __init__(self, vectors: dict[str, tuple[float, ...]]) -> None:
        self._vectors = vectors

    async def embed_text(self, text: str) -> Embedding:
        return _stub_embedding(self._vectors[text])


def _stub_embedding(vector: tuple[float, ...]) -> Embedding:
    return Embedding(
        vector=vector, model="stub", dimensions=len(vector), version=CAPTURE_EMBED_VERSION
    )


def _vector_document(
    capture_id: int,
    text: str,
    vector: tuple[float, ...],
    *,
    user_id: UUID = _OWNER_ID,
    status: str = CAPTURE_STATUS_COMPLETED,
) -> SearchDocument:
    return _document(
        capture_id, text, user_id=user_id, status=status, embedding=_stub_embedding(vector)
    )


async def _embedded(
    capture_id: int,
    text: str,
    *,
    user_id: UUID = _OWNER_ID,
    status: str = CAPTURE_STATUS_COMPLETED,
) -> SearchDocument:
    return _document(
        capture_id,
        text,
        user_id=user_id,
        status=status,
        embedding=await FakeTextEmbedder().embed_text(text),
    )


def test_production_embedding_is_256_dimensions_and_v2() -> None:
    # spec で決めた値。DB の列と check 制約も、同じ値にそろえる
    assert CAPTURE_EMBED_DIMENSIONS == 256
    assert CAPTURE_EMBED_VERSION == "capture-embed-v2"


@pytest.mark.asyncio
async def test_fake_embedder_uses_fixed_vectors_for_known_sentences() -> None:
    embedder = FakeTextEmbedder()

    milk_buy = await embedder.embed_text("牛乳を買う")
    milk = await embedder.embed_text("ミルク")
    article = await embedder.embed_text("あとで読む記事")
    reading = await embedder.embed_text("読みもの")
    lunch = await embedder.embed_text("ランチ 1200 円")

    assert milk_buy.vector == milk.vector == one_hot(0)
    assert article.vector == reading.vector == one_hot(1)
    assert lunch.vector == one_hot(2)
    for embedding in (milk_buy, article, lunch):
        assert embedding.model == CAPTURE_EMBED_FAKE_MODEL
        assert embedding.dimensions == CAPTURE_EMBED_DIMENSIONS
        assert embedding.version == CAPTURE_EMBED_VERSION
        assert len(embedding.vector) == CAPTURE_EMBED_DIMENSIONS


@pytest.mark.asyncio
async def test_fake_embedder_hashes_unknown_text_to_a_stable_vector() -> None:
    embedder = FakeTextEmbedder()

    first = await embedder.embed_text("卵を買う")
    second = await embedder.embed_text("卵を買う")

    assert first == second
    assert len(first.vector) == CAPTURE_EMBED_DIMENSIONS
    assert first.vector != one_hot(0)


def test_the_search_mode_constants_match_the_search_mode_literal() -> None:
    # 評価は、この一覧を、そのまま、質問を流す mode の順と、レポートの表の行に使う。
    # 定数と Literal の片方だけに mode を足すと、評価が、本番の API が受け付ける mode から外れる
    assert CAPTURE_SEARCH_MODES == (
        CAPTURE_SEARCH_MODE_KEYWORD,
        CAPTURE_SEARCH_MODE_SEMANTIC,
        CAPTURE_SEARCH_MODE_HYBRID,
    )


def test_keyword_search_matches_overlapping_words_only() -> None:
    milk_buy = _document(10, "牛乳を買う")
    documents = [
        milk_buy,
        _document(12, "あとで読む記事"),
        _document(13, "牛乳を買う", status=CAPTURE_STATUS_PENDING),
        _document(14, "牛乳を買う", user_id=_OTHER_USER_ID),
    ]

    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="牛乳") == [
        milk_buy.capture_id
    ]
    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="ミルク") == []
    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="記事") == [UUID(int=12)]


def test_keyword_search_orders_ties_by_capture_id() -> None:
    documents = [
        _document(20, "牛乳を買う"),
        _document(10, "牛乳を買う"),
    ]

    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="牛乳") == [
        UUID(int=10),
        UUID(int=20),
    ]


# 全角の文字は、ruff の RUF001 に引っかかるので、コードポイントで書く
@pytest.mark.parametrize(
    "query",
    ["suica", "SUICA", "Suica", "\uff33\uff35\uff29\uff23\uff21"],
    ids=["lower", "upper", "capitalized", "full_width"],
)
def test_keyword_search_finds_a_latin_word_in_any_case_and_width(query: str) -> None:
    # 英字を語にしないと、英字だけの検索語は語に分けられず、何にも一致しない
    charge = _document(10, "Suicaに3000円チャージ")
    documents = [charge, _document(12, "牛乳を買う")]

    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query=query) == [charge.capture_id]


@pytest.mark.parametrize("query", ["ﾗﾝﾁ", "ランチ"], ids=["half_width", "full_width"])
def test_keyword_search_finds_half_width_katakana(query: str) -> None:
    # 半角カナの検索語は、全角にそろえて、本文の「ランチ」に一致する
    lunch = _document(10, "ランチ 1200 円")
    documents = [lunch, _document(12, "牛乳を買う")]

    assert rank_capture_by_keyword(documents, user_id=_OWNER_ID, query=query) == [lunch.capture_id]


def test_keyword_search_finds_full_width_digits() -> None:
    lunch = _document(10, "ランチ 1200 円")
    documents = [lunch, _document(12, "牛乳を買う")]

    assert rank_capture_by_keyword(
        documents, user_id=_OWNER_ID, query="\uff11\uff12\uff10\uff10"
    ) == [lunch.capture_id]


@pytest.mark.asyncio
async def test_semantic_search_ranks_nearby_vectors() -> None:
    milk_buy = await _embedded(10, "牛乳を買う")
    article = await _embedded(12, "あとで読む記事")
    documents = [
        await _embedded(11, "ランチ 1200 円"),
        await _embedded(13, "牛乳を買う", status=CAPTURE_STATUS_PENDING),
        await _embedded(14, "牛乳を買う", user_id=_OTHER_USER_ID),
        milk_buy,
        article,
    ]
    embedder = FakeTextEmbedder()

    assert rank_captures_by_semantic(
        documents,
        user_id=_OWNER_ID,
        query_embedding=await embedder.embed_text("ミルク"),
    ) == [milk_buy.capture_id]
    assert rank_captures_by_semantic(
        documents,
        user_id=_OWNER_ID,
        query_embedding=await embedder.embed_text("読みもの"),
    ) == [article.capture_id]


@pytest.mark.asyncio
async def test_semantic_search_skips_a_different_embedding_version() -> None:
    current = await _embedded(10, "牛乳を買う")
    stale = _document(
        11,
        "牛乳を買う",
        embedding=Embedding(
            vector=one_hot(0),
            model=CAPTURE_EMBED_FAKE_MODEL,
            dimensions=CAPTURE_EMBED_DIMENSIONS,
            version="capture-embed-old",
        ),
    )

    assert rank_captures_by_semantic(
        [stale, current],
        user_id=_OWNER_ID,
        query_embedding=await FakeTextEmbedder().embed_text("ミルク"),
    ) == [current.capture_id]


@pytest.mark.asyncio
async def test_semantic_search_orders_ties_by_capture_id() -> None:
    documents = [
        await _embedded(20, "牛乳を買う"),
        await _embedded(10, "牛乳を買う"),
    ]

    assert rank_captures_by_semantic(
        documents,
        user_id=_OWNER_ID,
        query_embedding=await FakeTextEmbedder().embed_text("ミルク"),
    ) == [UUID(int=10), UUID(int=20)]


@pytest.mark.asyncio
async def test_hybrid_puts_a_document_found_by_both_methods_first() -> None:
    # 質問「牛乳」のベクトルは (1, 0)。順位の点は 1 / (60 + 順位) を足す
    both = _vector_document(10, "牛乳を買う", (0.6, 0.8))  # keyword 1 位、semantic 2 位
    semantic_only = _vector_document(11, "ミルクを買う", (1, 0))  # semantic 1 位だけ
    neither = _vector_document(12, "パンを買う", (0, 1))  # どちらにも出ない(類似度 0)

    ranked = rank_captures_by_hybrid(
        [neither, semantic_only, both],
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await _StubEmbedder({"牛乳": (1, 0)}).embed_text("牛乳"),
    )

    # both は 1/61 + 1/62、semantic_only は 1/61。片方だけに出た文書も残る
    assert ranked == [both.capture_id, semantic_only.capture_id]


@pytest.mark.asyncio
async def test_hybrid_breaks_ties_by_capture_id() -> None:
    # どちらも、1 つの方法の 1 位だけなので、点は同じ 1/61。並び順は capture_id で決まる
    keyword_only = _vector_document(5, "牛乳を買う", (0, 1))  # semantic は類似度 0
    semantic_only = _vector_document(3, "ミルクを買う", (1, 0))  # keyword に出ない

    ranked = rank_captures_by_hybrid(
        [keyword_only, semantic_only],
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await _StubEmbedder({"牛乳": (1, 0)}).embed_text("牛乳"),
    )

    assert ranked == [UUID(int=3), UUID(int=5)]


@pytest.mark.asyncio
async def test_hybrid_ignores_other_users_and_unfinished_captures() -> None:
    owned = _vector_document(10, "牛乳を買う", (1, 0))
    documents = [
        owned,
        _vector_document(11, "牛乳を買う", (1, 0), user_id=_OTHER_USER_ID),
        _vector_document(12, "牛乳を買う", (1, 0), status=CAPTURE_STATUS_PENDING),
    ]

    ranked = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await _StubEmbedder({"牛乳": (1, 0)}).embed_text("牛乳"),
    )

    assert ranked == [owned.capture_id]


@pytest.mark.asyncio
async def test_hybrid_keeps_the_semantic_order_when_the_keyword_finds_nothing() -> None:
    # 質問「ミルク」と同じ語を持つ文書が無いので、keyword は空。semantic の順が残る。
    # capture_id の順(10, 20)とは逆にして、tie の並びと区別する
    far = _vector_document(10, "豆乳を買う", (0.6, 0.8))
    near = _vector_document(20, "牛乳を買う", (1, 0))

    ranked = rank_captures_by_hybrid(
        [far, near],
        user_id=_OWNER_ID,
        query="ミルク",
        query_embedding=await _StubEmbedder({"ミルク": (1, 0)}).embed_text("ミルク"),
    )

    assert ranked == [near.capture_id, far.capture_id]


@pytest.mark.asyncio
async def test_hybrid_still_finds_a_document_without_an_embedding() -> None:
    # embedding を作る job が終わっていない、または失敗した行も、語が重なれば見つかる
    without_embedding = _document(10, "牛乳を買う")

    ranked = rank_captures_by_hybrid(
        [without_embedding],
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await _StubEmbedder({"牛乳": (1, 0)}).embed_text("牛乳"),
    )

    assert ranked == [without_embedding.capture_id]


@pytest.mark.asyncio
async def test_hybrid_returns_nothing_when_neither_method_matches() -> None:
    unrelated = _vector_document(10, "パンを買う", (0, 1))

    ranked = rank_captures_by_hybrid(
        [unrelated],
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await _StubEmbedder({"牛乳": (1, 0)}).embed_text("牛乳"),
    )

    assert ranked == []


@pytest.mark.asyncio
async def test_hybrid_defaults_keep_the_current_order() -> None:
    both = _vector_document(10, "牛乳を買う", (0.6, 0.8))
    semantic_only = _vector_document(11, "ミルクを買う", (1, 0))
    keyword_only = _vector_document(12, "牛乳を飲む", (0, 1))
    documents = [keyword_only, semantic_only, both]
    embedder = _StubEmbedder({"牛乳": (1, 0)})

    omitted = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
    )
    explicit = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
        rrf_k=60,
        keyword_weight=1.0,
    )

    assert (
        omitted == explicit == [both.capture_id, semantic_only.capture_id, keyword_only.capture_id]
    )


@pytest.mark.asyncio
async def test_a_lower_keyword_weight_lets_semantic_win() -> None:
    # keyword だけに出る文書と、semantic だけに出る文書は、重み 1.0 では同点(1/61)で、
    # capture_id の昇順になる。重みを下げると、keyword だけの点が下がり、順が入れ替わる
    keyword_only = _vector_document(3, "牛乳を買う", (0, 1))  # semantic は類似度 0
    semantic_only = _vector_document(5, "ミルクを買う", (1, 0))  # keyword に出ない
    documents = [keyword_only, semantic_only]
    embedder = _StubEmbedder({"牛乳": (1, 0)})

    equal = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
        keyword_weight=1.0,
    )
    lowered = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
        keyword_weight=0.25,
    )

    assert equal == [keyword_only.capture_id, semantic_only.capture_id]
    assert lowered == [semantic_only.capture_id, keyword_only.capture_id]


@pytest.mark.asyncio
async def test_keyword_weight_zero_matches_semantic_only() -> None:
    both = _vector_document(10, "牛乳を買う", (0.6, 0.8))
    semantic_only = _vector_document(11, "ミルクを買う", (1, 0))
    keyword_only = _vector_document(12, "牛乳を飲む", (0, 1))
    documents = [keyword_only, semantic_only, both]
    embedder = _StubEmbedder({"牛乳": (1, 0)})

    hybrid = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
        keyword_weight=0,
    )
    semantic = rank_captures_by_semantic(
        documents,
        user_id=_OWNER_ID,
        query_embedding=await embedder.embed_text("牛乳"),
    )

    assert hybrid == semantic == [semantic_only.capture_id, both.capture_id]


@pytest.mark.asyncio
@pytest.mark.parametrize(("rrf_k", "keyword_weight"), [(60, -0.1), (0, 1.0), (-5, 1.0)])
async def test_hybrid_rejects_an_invalid_weight_or_constant(
    rrf_k: int, keyword_weight: float
) -> None:
    with pytest.raises(ValueError):
        rank_captures_by_hybrid(
            [],
            user_id=_OWNER_ID,
            query="x",
            query_embedding=await FakeTextEmbedder().embed_text("x"),
            rrf_k=rrf_k,
            keyword_weight=keyword_weight,
        )


@pytest.mark.asyncio
async def test_semantic_search_keeps_the_order_when_a_document_has_a_zero_vector() -> None:
    # 零ベクトルは向きが決まらず、類似度を出せない。0 で割って nan にすると、並べ替えの
    # 順序が崩れ、他の行の順位まで変わる。零ベクトルの行は結果から除き、他の行の順は保つ
    far = _vector_document(10, "豆乳を買う", (0.6, 0.8))
    zero = _vector_document(11, "!!!", (0, 0))
    near = _vector_document(12, "牛乳を買う", (1, 0))

    ranked = rank_captures_by_semantic(
        [far, zero, near],
        user_id=_OWNER_ID,
        query_embedding=await _StubEmbedder({"ミルク": (1, 0)}).embed_text("ミルク"),
    )

    assert ranked == [near.capture_id, far.capture_id]


@pytest.mark.asyncio
async def test_semantic_search_returns_nothing_for_a_zero_query_vector() -> None:
    # 検索語が語を含まず(記号だけなど)、fake の embedder が零ベクトルを返したとき
    document = _vector_document(10, "牛乳を買う", (1, 0))

    ranked = rank_captures_by_semantic(
        [document],
        user_id=_OWNER_ID,
        query_embedding=await _StubEmbedder({"!!!": (0, 0)}).embed_text("!!!"),
    )

    assert ranked == []


def _bigrams(text: str) -> list[str]:
    return [text[i : i + 2] for i in range(len(text) - 1)]


def test_keyword_search_accepts_a_custom_tokenizer() -> None:
    # 語の分け方を差し替えられる(評価で、別の分け方を、同じ点の付け方で比べるため)。
    # 既定の分け方では、「歯医者」は 1 語で、「医者」に当たらない
    documents = [
        _document(10, "歯医者の予約"),
        _document(11, "医者に相談"),
        _document(12, "牛乳を買う"),
    ]

    default = rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="医者")
    custom = rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="医者", tokenize=_bigrams)

    assert default == [UUID(int=11)]
    assert custom == [UUID(int=10), UUID(int=11)]


def test_fuse_rankings_by_rrf_adds_the_weighted_reciprocal_ranks() -> None:
    a, b, c = UUID(int=1), UUID(int=2), UUID(int=3)

    # a: 1/61(keyword 1 位)、b: 1/62 + 1/61(keyword 2 位と semantic 1 位)、c: 1/62(semantic 2 位)
    fused = fuse_rankings_by_rrf([a, b], [b, c], rrf_k=60, keyword_weight=1.0)

    assert fused == [b, a, c]


def test_fuse_rankings_by_rrf_breaks_ties_by_capture_id_and_drops_zero_weight() -> None:
    a, b = UUID(int=5), UUID(int=3)

    tie = fuse_rankings_by_rrf([a], [b], rrf_k=60, keyword_weight=1.0)
    semantic_only = fuse_rankings_by_rrf([a], [b], rrf_k=60, keyword_weight=0)

    assert tie == [b, a]
    assert semantic_only == [b]


@pytest.mark.parametrize(("rrf_k", "keyword_weight"), [(60, -0.1), (0, 1.0)])
def test_fuse_rankings_by_rrf_rejects_an_invalid_weight_or_constant(
    rrf_k: int, keyword_weight: float
) -> None:
    with pytest.raises(ValueError):
        fuse_rankings_by_rrf([], [], rrf_k=rrf_k, keyword_weight=keyword_weight)


@pytest.mark.asyncio
async def test_hybrid_is_the_fusion_of_the_keyword_and_semantic_rankings() -> None:
    # hybrid の中身を、取り出した関数と同じにする。評価が、別の keyword の順位を渡して、
    # 本番と同じ合わせ方で測れるようにするため
    both = _vector_document(10, "牛乳を買う", (0.6, 0.8))
    semantic_only = _vector_document(11, "ミルクを買う", (1, 0))
    keyword_only = _vector_document(12, "牛乳を飲む", (0, 1))
    documents = [keyword_only, semantic_only, both]
    embedder = _StubEmbedder({"牛乳": (1, 0)})

    keyword = rank_capture_by_keyword(documents, user_id=_OWNER_ID, query="牛乳")
    semantic = rank_captures_by_semantic(
        documents,
        user_id=_OWNER_ID,
        query_embedding=await embedder.embed_text("牛乳"),
    )
    hybrid = rank_captures_by_hybrid(
        documents,
        user_id=_OWNER_ID,
        query="牛乳",
        query_embedding=await embedder.embed_text("牛乳"),
        rrf_k=10,
        keyword_weight=0.25,
    )

    assert hybrid == fuse_rankings_by_rrf(keyword, semantic, rrf_k=10, keyword_weight=0.25)
