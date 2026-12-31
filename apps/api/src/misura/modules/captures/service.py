import hashlib
import json
import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from uuid import UUID, uuid7

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.embedding import Embedding
from misura.ai.tokens import tokenize_sudachi
from misura.core.timezone import utc_now
from misura.modules.captures.analysis import CaptureAnalysis, CaptureProcessingInput
from misura.modules.captures.constants import (
    CAPTURE_KEYWORD_BACKEND_SCAN,
    CAPTURE_KEYWORD_BACKEND_STORED_TERMS,
    CAPTURE_SEARCH_LIMIT,
    CAPTURE_SEARCH_MODE_KEYWORD,
    CAPTURE_SEARCH_MODE_SEMANTIC,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_FAILED,
    CAPTURE_STATUS_ON_HOLD,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
    CAPTURE_TERMS_TOKENIZER_VERSION,
    HYBRID_KEYWORD_WEIGHT,
    HYBRID_KEYWORD_WEIGHT_STORED_TERMS,
    HYBRID_RRF_K,
)
from misura.modules.captures.conversation import MAX_REPLY_LENGTH
from misura.modules.captures.errors import (
    CaptureNotEditableError,
    CaptureNotFoundError,
    CaptureNotRepliableError,
    CaptureNotRetryableError,
    CaptureReplyInvalidError,
    CaptureTextInvalidError,
    IdempotencyKeyConflictError,
    IdempotencyKeyInvalidError,
    IdempotencyKeyRequiredError,
    MalformedCursorError,
    ScenarioNotAcceptableError,
)
from misura.modules.captures.policies import (
    CAPTURE_ROUTE_POLICY_VERSION,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.search import (
    Tokenizer,
    rank_capture_by_keyword,
    rank_captures_by_hybrid,
    rank_captures_by_semantic,
)
from misura.modules.captures.search_readiness import StoredTermsReadiness
from misura.modules.captures.search_terms import count_terms, rank_by_stored_terms
from misura.modules.captures.today import rank_today
from misura.modules.captures.types import (
    Capture,
    CaptureMessage,
    CapturePage,
    CreateCaptureCommand,
    CreateCaptureResult,
    ListCapturesQuery,
    ReplyToCaptureCommand,
    SearchCapturesQuery,
    TodayCapturesQuery,
    UpdateCaptureCommand,
)
from misura.modules.profiles.repository import ProfileRepository

_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[\x20-\x7E]{8,128}$")
_MAX_CAPTURE_LENGTH = 2_000

# 失敗扱いにできる状態。processing は claim 済みの処理、pending は claim できないまま
# 最後の試行を終えた処理(claim 自体の失敗)
_FAILABLE = frozenset({CAPTURE_STATUS_PROCESSING, CAPTURE_STATUS_PENDING})


class CaptureService:
    """Capture の作成、参照、更新、削除、AI 処理、検索をまとめるサービス。

    DB アクセスは repository に、分類や埋め込みは AI クライアントに任せる。
    ここでは入力の検証、冪等性の判定、処理の順序を決める。
    """

    def __init__(
        self,
        session: AsyncSession,
        repository: CaptureRepository,
        profiles: ProfileRepository,
        *,
        clock: Callable[[], datetime] = utc_now,
        tokenize: Tokenizer = tokenize_sudachi,
        keyword_backend: str = CAPTURE_KEYWORD_BACKEND_SCAN,
        terms_readiness: StoredTermsReadiness | None = None,
    ) -> None:
        """サービスが使う依存を受け取って保持する。

        Args:
            session: 冪等キー衝突時の rollback に使うセッション。
            repository: Capture の永続化。
            profiles: ユーザーのタイムゾーンの取得。
            clock: 現在時刻の取得元。シナリオの期限を決める基準になる。
                テストで固定時刻を差し込めるよう、引数にしている。
            tokenize: 本文と検索語を語に分ける関数。完了のときに保存する語と、`stored_terms` の
                検索語の分け方に使う。両方で同じ関数を使わないと、語が一致しない。`scan` の
                keyword 検索は、この関数を使わず、`tokenize_text` のまま。テストが、辞書を
                読まない軽い関数を差し込めるよう、引数にしている。
            keyword_backend: keyword 検索の実装。`scan` か `stored_terms`。`stored_terms` を
                選んでも、語の表が最新でない行が残っている間は、`scan` を使う。検索をしない
                呼び出し(worker)は、既定のままでよい。
            terms_readiness: 保存した語で検索してよいかの判定。`keyword_backend` が
                `stored_terms` のときは必須。プロセスで 1 つを共有する。サービスは、リクエスト
                ごとに作られ、結果を覚えておけないため。

        Raises:
            ValueError: `keyword_backend` が `stored_terms` なのに、`terms_readiness` が無い
                とき。検索の途中ではなく、組み立ての時点で、設定のミスに気づくため。
        """

        self._session = session
        self._repository = repository
        self._profiles = profiles
        self._clock = clock
        self._tokenize = tokenize
        self._keyword_backend = keyword_backend
        self._terms_readiness = terms_readiness

        if keyword_backend == CAPTURE_KEYWORD_BACKEND_STORED_TERMS and terms_readiness is None:
            raise ValueError("terms_readiness is required when keyword_backend is stored_terms")

    async def create_capture(self, command: CreateCaptureCommand) -> CreateCaptureResult:
        """Capture を作成する。同じ冪等キーと本文の再送なら、既存の Capture を返す。

        本文は前後の空白を除いてからハッシュ化し、冪等キーに紐づけて比べる。
        同時リクエストで先に保存された場合は IntegrityError になるので、
        rollback して取り直し、再送か衝突かを改めて判定する。

        Args:
            command: 所有者、本文、冪等キー。

        Returns:
            Capture と、新規作成かどうか。再送なら created は False。

        Raises:
            IdempotencyKeyRequiredError: 冪等キーが未指定または空。
            IdempotencyKeyInvalidError: 冪等キーが形式に合わない。
            CaptureTextInvalidError: 本文が空、または長すぎる。
            IdempotencyKeyConflictError: 同じキーで本文が違う。
        """
        idempotency_key = command.idempotency_key
        if idempotency_key is None or idempotency_key == "":
            raise IdempotencyKeyRequiredError()
        if _IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key) is None:
            raise IdempotencyKeyInvalidError()

        stripped_raw_text = self._normalize_raw_text(command.raw_text)

        request_hash = hashlib.sha256(stripped_raw_text.encode("utf-8")).hexdigest()

        existing = await self._repository.get_by_idempotency_key(
            command.user_id, key=idempotency_key
        )
        result = self._replay_or_conflict(existing, request_hash)
        if result is not None:
            return result

        try:
            new = await self._repository.create_capture(
                command.user_id,
                capture_id=uuid7(),
                raw_text=stripped_raw_text,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                outbox_id=uuid7(),
            )
            return CreateCaptureResult(capture=new, created=True)
        except IntegrityError:
            await self._session.rollback()

            existing = await self._repository.get_by_idempotency_key(
                command.user_id, key=idempotency_key
            )
            result = self._replay_or_conflict(existing, request_hash)
            if result is not None:
                return result
            raise

    async def claim_capture(
        self, capture_id: UUID, generation: int
    ) -> CaptureProcessingInput | None:
        """Capture の処理を引き受け、AI の解析に必要な入力を返す。

        job の最初の transaction で呼ぶ。世代が違う場合と、完了済みか失敗済みの場合は、
        何もせずに `None` を返す。pending か on_hold から processing への更新(CAS)に成功した
        1 回だけが、入力を返す。on_hold を含めるのは、翌月の job が、止めていた処理を再開するため。
        CAS にするのは、ジョブの重複実行や再試行で、同じ Capture を二重に処理しないため。負けた
        ときは、入力を読まずに戻る。

        呼び出し側は、この transaction を AI の呼び出しの前に commit する。processing が
        他から見えるので、worker が落ちても、回復(`recover_stalled_work`)が拾える。

        route は解析してからでないと分からないので、タイムゾーンは、route に関係なく
        読む。embedding は、同じ本文のものが保存済みかだけを調べ、作り直しの要否を入力
        に入れる。これまでの聞き返しと返信も、この transaction で読んで、入力に入れる。
        解析の間は DB を読めないため。CAS に負けたときは、どれも読まない。

        Args:
            capture_id: 処理する Capture。
            generation: job が想定する処理の世代。

        Returns:
            解析の入力。処理を引き受けられなかったときは None。
        """

        capture = await self._repository.get_by_capture_id(capture_id)
        if (
            capture is None
            or capture.processing_generation != generation
            or capture.status in {CAPTURE_STATUS_COMPLETED, CAPTURE_STATUS_FAILED}
        ):
            return

        # statusをprocessingに更新
        is_started = await self._repository.update_processing_status(
            capture_id=capture_id,
            processing_generation=capture.processing_generation,
            expected_statuses=(CAPTURE_STATUS_PENDING, CAPTURE_STATUS_ON_HOLD),
            status=CAPTURE_STATUS_PROCESSING,
        )
        if not is_started:
            return
        timezone = await self._profiles.get_timezone(capture.user_id)
        # hashの照合はcomplete_capture_classificationと同じraw_textで行う
        has_embedding = await self._repository.has_same_content_embedding(
            capture.user_id, capture_id=capture_id, text=capture.raw_text
        )
        conversation = await self._repository.list_conversation(capture_id)
        return CaptureProcessingInput(
            capture_id=capture.id,
            user_id=capture.user_id,
            raw_text=capture.raw_text,
            processing_generation=capture.processing_generation,
            timezone=timezone,
            has_same_content_embedding=has_embedding,
            created_at=capture.created_at,
            conversation=tuple(conversation),
        )

    async def get_capture(self, user_id: UUID, capture_id: UUID) -> Capture:
        """所有者の Capture を 1 件返す。

        他人の Capture は存在を知らせないため、存在しない場合と同じ扱いにする。

        Args:
            user_id: 所有者。
            capture_id: 取得する Capture。

        Returns:
            該当の Capture。

        Raises:
            CaptureNotFoundError: 存在しない、または他人の Capture。
        """
        result = await self._repository.get_by_id(user_id, capture_id=capture_id)
        if result is None:
            raise CaptureNotFoundError(capture_id)
        return result

    async def list_captures(self, query: ListCapturesQuery) -> CapturePage:
        """所有者の Capture を、新しい順にカーソルでページングして返す。

        limit は 1 から 50 に丸め、未指定なら 20 にする。次ページの有無を
        知るため、1 件多く取得してから切り詰める。

        Args:
            query: 所有者、件数、前ページの続きを示すカーソル。

        Returns:
            Capture の一覧と、次ページのカーソル。

        Raises:
            MalformedCursorError: カーソルが壊れている。
        """
        limit = 20 if query.limit is None else query.limit
        limit = min(max(limit, 1), 50)

        start_created_at = None
        start_capture_id = None
        if query.cursor is not None and query.cursor != "":
            start_created_at, start_capture_id = self._decode_cursor(query.cursor)

        rows = await self._repository.list_for_user(
            query.user_id,
            limit=limit + 1,
            start_created_at=start_created_at,
            start_capture_id=start_capture_id,
        )
        items = rows[:limit]
        has_next_page = len(rows) > limit
        next_cursor = None
        if has_next_page:
            last = items[-1]
            next_cursor = self._encode_cursor(last.created_at, last.id)

        return CapturePage(items=items, next_cursor=next_cursor, has_next_page=has_next_page)

    async def list_capture_messages(self, user_id: UUID, capture_id: UUID) -> list[CaptureMessage]:
        """所有者の Capture に付いた、聞き返しと返信を、古い順に返す。

        先に Capture を読んで、所有者の記録かを確かめる。メッセージの一覧は、記録が無いとき、
        他人の記録のとき、メッセージが無いときの、どれも空になり、区別できないため。他人の
        Capture は存在を知らせないため、存在しない場合と同じ扱いにする。

        Args:
            user_id: 所有者。
            capture_id: メッセージを読む Capture。

        Returns:
            メッセージの list。聞き返しの無い記録なら空。

        Raises:
            CaptureNotFoundError: 存在しない、または他人の Capture。
        """

        capture = await self._repository.get_by_id(user_id, capture_id=capture_id)
        if capture is None:
            raise CaptureNotFoundError(capture_id)
        return await self._repository.list_messages(user_id, capture_id=capture_id)

    async def list_today_captures(self, query: TodayCapturesQuery) -> list[Capture]:
        """今日やることを、優先度の高い順に最大 limit 件の Capture で返す。

        所有者の未完了のシナリオを候補として読み、ユーザーの timezone の暦日で
        今日の終わりを決めて、順位付けを `rank_today` に任せる。期限が今日の終わり
        以降の行は除く。期限が過ぎた行は、日付に関係なく含める。現在時刻は
        `clock` から、timezone はプロフィールから読む。プロフィールが無いか、
        名前が不正なら UTC として扱う。

        候補が無ければ、Capture を読まずに空のリストを返す。

        Args:
            query: 所有者と、返す最大件数。

        Returns:
            優先度の高い順の Capture。シナリオを含む。0 件なら空のリスト。
        """

        timezone = await self._profiles.get_timezone(query.user_id)
        candidates = await self._repository.list_open_scenario_candidates(query.user_id)
        ranked_candidate_ids = rank_today(
            candidates, now=self._clock(), timezone=timezone, limit=query.limit
        )
        if not ranked_candidate_ids:
            return []
        captures = await self._repository.list_captures_by_ids(
            user_id=query.user_id, capture_ids=ranked_candidate_ids
        )
        by_id = {capture.id: capture for capture in captures}
        return [by_id[capture_id] for capture_id in ranked_candidate_ids if capture_id in by_id]

    async def search_captures(
        self, query: SearchCapturesQuery, query_embedding: Embedding | None
    ) -> list[Capture]:
        """所有者の完了済みCaptureを、近い順に最大 CAPTURE_SEARCH_LIMIT 件返す。

        順位の求め方は、検索方式(`query.mode`)で、3 つのメソッドに振り分ける。順位付けの計算は
        search.py と search_terms.py に任せる。

        - semantic(`_rank_semantic`): 受け取った検索語の embedding を、保存済みの本文の
          embedding と比べる。本文の embedding は作り直さない。
        - hybrid(`_rank_hybrid`): keyword と意味の両方の順位を、Reciprocal Rank Fusion で
          まとめる。語が重なる記録も、意味が近い記録も落とさないため。keyword の重みは、
          言い換えの質問で、意味が近い記録を押し下げすぎないよう、1 より小さくしている。
        - keyword(`_rank_keyword`): TF-IDF のキーワード検索。

        keyword の順位は、設定(`keyword_search_backend`)で、本文から求める `scan` と、保存した
        語から求める `stored_terms` に分かれる。`stored_terms` でも、語の表が最新でない間は
        `scan` で求める。判定と重みの違いは、`_rank_keyword` と `_rank_hybrid` が持つ。

        検索語の embedding は、ここでは作らない。transaction の中で AI を待たないよう、呼び出し側
        (`CaptureSearcher`)が、session を開く前に作って渡す。

        上限(`CAPTURE_SEARCH_LIMIT`)で切るのは、ここ。0 件なら空リストを返し、例外にはしない。

        Args:
            query: 所有者、検索語、検索方式。
            query_embedding: 検索語の embedding。keyword では使わないので、None でよい。

        Returns:
            順位の高い順の Capture。scenario も含む。

        Raises:
            ValueError: semantic と hybrid で、`query_embedding` が None のとき。黙って keyword に
                切り替えると、渡し忘れに気づけないため。
        """

        if query.mode == CAPTURE_SEARCH_MODE_KEYWORD:
            ranked = await self._rank_keyword(query)
        elif query_embedding is None:
            raise ValueError("query_embedding is required for semantic and hybrid search")
        elif query.mode == CAPTURE_SEARCH_MODE_SEMANTIC:
            ranked = await self._rank_semantic(query, query_embedding)
        else:
            ranked = await self._rank_hybrid(query, query_embedding)
        capture_ids = ranked[:CAPTURE_SEARCH_LIMIT]
        if not capture_ids:
            return []

        captures = await self._repository.list_captures_by_ids(
            query.user_id, capture_ids=capture_ids
        )
        by_id = {capture.id: capture for capture in captures}
        return [by_id[capture_id] for capture_id in capture_ids if capture_id in by_id]

    async def update_capture(self, command: UpdateCaptureCommand) -> Capture:
        """Capture の本文を更新する。

        更新できる状態かどうかは repository の更新条件で判定する。
        更新できなかったときだけ読み直し、存在しないのか、編集できない
        状態なのかを区別する。

        Args:
            command: 所有者、対象の Capture、新しい本文。

        Returns:
            更新後の Capture。

        Raises:
            CaptureTextInvalidError: 本文が空、または長すぎる。
            CaptureNotFoundError: 存在しない、または他人の Capture。
            CaptureNotEditableError: 編集できない状態の Capture。
        """
        stripped_raw_text = self._normalize_raw_text(command.raw_text)

        updated = await self._repository.update_capture(
            command.user_id, capture_id=command.capture_id, raw_text=stripped_raw_text
        )

        if updated is not None:
            return updated

        current = await self._repository.get_by_id(command.user_id, capture_id=command.capture_id)
        if current is None:
            raise CaptureNotFoundError(capture_id=command.capture_id)

        raise CaptureNotEditableError()

    async def delete_capture(self, user_id: UUID, capture_id: UUID) -> None:
        """所有者の Capture を削除する。

        Args:
            user_id: 所有者。
            capture_id: 削除する Capture。

        Raises:
            CaptureNotFoundError: 存在しない、または他人の Capture。
        """
        is_deleted = await self._repository.delete_capture(user_id, capture_id=capture_id)
        if not is_deleted:
            raise CaptureNotFoundError(capture_id=capture_id)

    async def retry_capture(self, user_id: UUID, capture_id: UUID) -> Capture:
        """失敗した Capture の AI 処理を、もう一度キューに載せる。

        再試行できる状態かどうかは repository の更新条件で判定する。
        再試行できなかったときだけ読み直し、存在しないのか、再試行できない
        状態なのかを区別する。

        Args:
            user_id: 所有者。
            capture_id: 再試行する Capture。

        Returns:
            再試行を受け付けた後の Capture。

        Raises:
            CaptureNotFoundError: 存在しない、または他人の Capture。
            CaptureNotRetryableError: 失敗状態ではない Capture。
        """
        retried = await self._repository.retry_failed_capture(
            user_id, capture_id=capture_id, outbox_id=uuid7()
        )
        if retried is not None:
            return retried

        current = await self._repository.get_by_id(user_id, capture_id=capture_id)
        if current is None:
            raise CaptureNotFoundError(capture_id)

        raise CaptureNotRetryableError()

    async def reply_to_capture(self, command: ReplyToCaptureCommand) -> Capture:
        """聞き返しへの返信を受け付け、Capture の AI 処理を、もう一度キューに載せる。

        本文は、前後の空白を除いてから検証する。空、または `MAX_REPLY_LENGTH`(500)文字を
        超える本文は、repository を呼ばずに拒否する。DB の check 制約でも弾けるが、制約違反は
        500 になるため、利用者に直せる 422 を、先に返す。

        返信できる状態かどうかは、repository の更新条件で判定する。返信できなかったときだけ
        読み直し、存在しないのか、返信できない状態なのかを区別する。先に読んでから判定すると、
        同時の 2 回の送信が、どちらも判定を通るため。

        Args:
            command: 返信の入力。

        Returns:
            返信を受け付けた後の Capture。pending で、世代が 1 つ進んでいる。

        Raises:
            CaptureReplyInvalidError: 本文が空、または長すぎるとき。
            CaptureNotFoundError: 存在しない、または他人の Capture。
            CaptureNotRepliableError: 返信を待つ聞き返しが無い Capture。完了前、聞き返しの
                無い完了、返信済みで再処理を待つ Capture が当たる。
        """

        stripped_body = self._validate_reply_body(command.body)
        capture = await self._repository.reply_to_clarification(
            command.user_id, capture_id=command.capture_id, body=stripped_body, outbox_id=uuid7()
        )
        if capture is not None:
            return capture

        current = await self._repository.get_by_id(command.user_id, capture_id=command.capture_id)
        if current is None:
            raise CaptureNotFoundError(command.capture_id)
        raise CaptureNotRepliableError()

    async def release_for_retry(self, capture_id: UUID, generation: int) -> None:
        """処理に失敗した Capture を、同じ世代の pending に戻す。

        job が、最後ではない試行に失敗したときに呼ぶ。processing のままだと、arq の
        再試行の claim(pending から processing への更新)が負けて、何も処理されない。
        そのため、再試行の予約(`Retry`)の前に、pending へ戻す。世代は変えない。

        processing で、世代が一致する行だけを戻す。回復(`recover_stalled_work`)が世代を
        進めた行や、完了済みの行には触れない。更新できなくても、例外にはしない。呼び出し側は
        この結果を使わず、`Retry` を予約する。

        Args:
            capture_id: pending に戻す Capture。
            generation: 失敗した job の処理の世代。
        """
        await self._repository.update_processing_status(
            capture_id=capture_id,
            processing_generation=generation,
            expected_statuses=(CAPTURE_STATUS_PROCESSING,),
            status=CAPTURE_STATUS_PENDING,
        )

    async def hold_capture(self, capture_input: CaptureProcessingInput, *, until: datetime) -> None:
        """引き受けた Capture の処理を止め、`until` に自動で再開させる。

        AI の月の上限に達したとき、job が、`claim_capture` と同じ transaction で呼ぶ。
        上限に達したかどうかは job が決め、ここでは判定しない。

        Args:
            capture_input: `claim_capture` が返した入力。
            until: 再開する時刻。
        """

        await self._repository.hold_capture(
            capture_id=capture_input.capture_id,
            processing_generation=capture_input.processing_generation,
            until=until,
            outbox_id=uuid7(),
        )

    async def complete_capture(
        self, capture_input: CaptureProcessingInput, analysis: CaptureAnalysis
    ) -> bool:
        """解析の結果を保存し、Capture を completed にする。

        job の 2 つ目の transaction で呼ぶ。分類の結果、シナリオ、embedding を書き、
        続けて、本文を語に分けた結果を、同じ transaction で保存する。processing で、世代が
        一致する行だけを完了にする。AI を呼んでいる間に、回復が世代を進めた行や、別の job
        が完了にした行には書かない。その場合は、語も保存せず、`False` を返す。

        AI の結果ではない値(緊急度の label と route の policy の版)は、ここで足す。
        語の分割は、本文だけで決まるので、解析器ではなく、ここで行う。

        Args:
            capture_input: `claim_capture` が返した、解析の入力。
            analysis: `CaptureAnalyzer.analyze` が返した、解析の結果。

        Returns:
            完了にできたら True。世代か状態が合わず、書かなかったときは False。
        """
        completed = await self._repository.complete_capture_classification(
            capture_id=capture_input.capture_id,
            processing_generation=capture_input.processing_generation,
            category=analysis.category,
            route=analysis.route,
            urgency="normal",
            urgency_score=analysis.urgency_score,
            confidence=analysis.confidence,
            policy_version=CAPTURE_ROUTE_POLICY_VERSION,
            question_version=analysis.question_version,
            clarification_text=analysis.clarification_text,
            scenario=analysis.scenario,
            embedding=analysis.embedding,
        )
        if completed is None:
            return False

        await self._repository.save_capture_terms(
            capture_input.user_id,
            capture_id=capture_input.capture_id,
            tokenizer_version=CAPTURE_TERMS_TOKENIZER_VERSION,
            term_counts=count_terms(capture_input.raw_text, self._tokenize),
        )
        return True

    async def mark_processing_failed(self, capture_id: UUID, processing_generation: int) -> None:
        """Capture の処理状態を failed にする。

        processing と pending のどちらからでも failed にする。最後の試行で claim が失敗
        すると、行が pending のまま残るため、pending も対象にする。世代が一致するときだけ
        更新するので、古いジョブの失敗が、再試行後の処理を上書きすることは無い。

        Args:
            capture_id: 失敗扱いにする Capture。
            processing_generation: 失敗したジョブの処理の世代。
        """
        await self._repository.update_processing_status(
            capture_id=capture_id,
            processing_generation=processing_generation,
            expected_statuses=_FAILABLE,
            status=CAPTURE_STATUS_FAILED,
        )

    async def accept_capture_scenario(self, user_id: UUID, capture_id: UUID) -> Capture:
        """Capture に提案されたシナリオを承認する。

        承認できなかったときだけ読み直し、Capture かシナリオが無いのか、
        承認できない状態なのかを区別する。

        Args:
            user_id: 所有者。
            capture_id: シナリオを承認する Capture。

        Returns:
            承認後の Capture。

        Raises:
            CaptureNotFoundError: Capture かシナリオが存在しない、または他人のもの。
            ScenarioNotAcceptableError: 承認できない状態のシナリオ。
        """
        is_accepted = await self._repository.accept_capture_scenario(user_id, capture_id=capture_id)
        if is_accepted:
            capture = await self._repository.get_by_id(user_id, capture_id=capture_id)
            if capture is None:
                raise CaptureNotFoundError(capture_id)
            return capture

        current = await self._repository.get_by_id(user_id, capture_id=capture_id)
        scenario = None
        if current is not None:
            scenario = await self._repository.get_capture_scenario(user_id, capture_id=capture_id)
        if current is None or scenario is None:
            raise CaptureNotFoundError(capture_id)

        raise ScenarioNotAcceptableError()

    async def set_capture_scenario_done(
        self, user_id: UUID, capture_id: UUID, *, done: bool
    ) -> Capture:
        """所有者の Capture のシナリオを、完了にする、または未完了に戻す。

        同じ操作を繰り返しても結果は変わらない。完了にしたあとに、もう一度完了に
        しても、最初の完了時刻が残る。シナリオの確認状態は見ない。更新したあと、
        シナリオを含む最新の Capture を読み直して返す。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。
            done: True なら完了にする。False なら未完了に戻す。

        Returns:
            更新後の Capture。シナリオを含む。

        Raises:
            CaptureNotFoundError: Capture が無い、別ユーザーの Capture、
                またはシナリオが無い。存在を隠すため、理由は区別しない。
        """

        is_updated = await self._repository.set_scenario_done(
            user_id, capture_id=capture_id, done=done
        )
        if not is_updated:
            raise CaptureNotFoundError(capture_id)

        capture = await self._repository.get_by_id(user_id, capture_id=capture_id)
        if capture is None:
            raise CaptureNotFoundError(capture_id)
        return capture

    def _replay_or_conflict(
        self, existing: Capture | None, request_hash: str
    ) -> CreateCaptureResult | None:
        """既存の Capture があれば、再送として返すか、衝突として例外にする。

        Args:
            existing: 同じ冪等キーで保存済みの Capture。無ければ None。
            request_hash: 今回の本文のハッシュ。

        Returns:
            再送なら created が False の結果。既存が無ければ None。

        Raises:
            IdempotencyKeyConflictError: 同じキーで本文のハッシュが違う。
        """
        if existing is None:
            return None
        if existing.request_hash == request_hash:
            return CreateCaptureResult(capture=existing, created=False)
        raise IdempotencyKeyConflictError()

    def _normalize_raw_text(self, raw_text: str) -> str:
        """本文の前後の空白を除き、長さを検証する。

        空白だけの本文を空として扱うため、長さは除いた後で数える。

        Args:
            raw_text: 入力された本文。

        Returns:
            前後の空白を除いた本文。

        Raises:
            CaptureTextInvalidError: 除いた後が空、または上限を超える。
        """
        stripped_raw_text = raw_text.strip()
        if len(stripped_raw_text) == 0 or len(stripped_raw_text) > _MAX_CAPTURE_LENGTH:
            raise CaptureTextInvalidError()
        return stripped_raw_text

    def _decode_cursor(self, cursor: str) -> tuple[datetime, UUID]:
        """一覧のカーソルを、作成日時と Capture ID に戻す。

        クライアントが任意の文字列を送れるため、形式の誤りは全て
        MalformedCursorError にそろえる。タイムゾーンの無い日時は、
        比較の基準がずれるので拒否する。

        Args:
            cursor: _encode_cursor が作った文字列。

        Returns:
            カーソルが指す Capture の作成日時と ID。

        Raises:
            MalformedCursorError: 復号できない、または必要な値が無い。
        """
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = urlsafe_b64decode(padded)
            payload = json.loads(raw)
            created_at = datetime.fromisoformat(str(payload["c"]).replace("Z", "+00:00"))
            capture_id = UUID(str(payload["i"]))
        except KeyError, TypeError, ValueError, json.JSONDecodeError:
            raise MalformedCursorError() from None

        if created_at.tzinfo is None:
            raise MalformedCursorError() from None
        return created_at, capture_id

    def _encode_cursor(self, created_at: datetime, capture_id: UUID) -> str:
        """作成日時と Capture ID を、一覧の次ページ用カーソルにする。

        URL に載せやすいよう、JSON を padding 無しの URL-safe base64 にする。
        日時は UTC にそろえ、同じ時刻なら同じカーソルになるようにする。

        Args:
            created_at: 現在のページ末尾の Capture の作成日時。
            capture_id: 現在のページ末尾の Capture の ID。

        Returns:
            _decode_cursor で戻せる文字列。
        """
        payload = {
            "c": created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "i": str(capture_id),
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    async def _rank_semantic(
        self, query: SearchCapturesQuery, query_embedding: Embedding
    ) -> list[UUID]:
        """意味検索で、検索語に近い順の capture_id を返す。

        所有者の完了した行の embedding を全件読み、検索語の embedding とのコサイン類似度で
        並べる。keyword の実装(`scan` か `stored_terms`)とは無関係なので、保存した語も、準備の
        判定(`StoredTermsReadiness`)も使わない。判定は、完了した行の件数に比例して重い。
        語を使わない検索で、数える必要は無い。

        Args:
            query: 所有者、検索語、検索方式。
            query_embedding: 検索語の embedding。

        Returns:
            類似度の高い順の capture_id。上限(`CAPTURE_SEARCH_LIMIT`)は、ここでは切らない。
            呼び出し側が、先頭から切る。
        """

        documents = await self._repository.list_search_documents(query.user_id)
        return rank_captures_by_semantic(
            documents, user_id=query.user_id, query_embedding=query_embedding
        )

    async def _rank_hybrid(
        self, query: SearchCapturesQuery, query_embedding: Embedding
    ) -> list[UUID]:
        """keyword と意味の両方の順位を、RRF でまとめた順の capture_id を返す。

        意味検索は、所有者の完了した行の embedding が全件要るので、`list_search_documents` を
        読む。keyword 側は、実装で分かれる。`stored_terms` で準備ができているときは、保存した語
        で求めた順位(`_rank_by_stored_terms`)を `keyword_ranking` で渡し、重みは
        `HYBRID_KEYWORD_WEIGHT_STORED_TERMS`(0.75)にする。それ以外(`scan`、または準備ができて
        いない間)は、`documents` から求め、重みは `HYBRID_KEYWORD_WEIGHT`(0.25)にする。

        重みを方式ごとに持つのは、`scan` の挙動を変えず、`stored_terms` の採用を取りやめても
        元に戻せるようにするため。0.75 は、D2 を採用する決定の一部として選んだ値で、`scan` の
        重みは、事前登録の規則の結果(現行のまま)の 0.25。0.75 の効果は、sudachi 固有ではない
        (docs/architecture/30-week10-5-evaluation-and-hybrid-search.md)。

        keyword の順位は、`stored_terms` でも、本文を読まずに求まる。それでも `documents` を読む
        のは、意味検索のため。hybrid の遅さの主な原因は、この全件の読み込みで、`stored_terms` でも
        残る(doc 37 のリスク)。

        Args:
            query: 所有者、検索語、検索方式。
            query_embedding: 検索語の embedding。

        Returns:
            RRF の点の高い順の capture_id。上限(`CAPTURE_SEARCH_LIMIT`)は、ここでは切らない。
            呼び出し側が、先頭から切る。
        """

        use_stored_terms = await self._should_use_stored_terms()
        keyword_ranking = None
        if use_stored_terms:
            keyword_ranking = await self._rank_by_stored_terms(query)
        documents = await self._repository.list_search_documents(query.user_id)
        return rank_captures_by_hybrid(
            documents,
            user_id=query.user_id,
            query=query.q,
            rrf_k=HYBRID_RRF_K,
            keyword_weight=HYBRID_KEYWORD_WEIGHT_STORED_TERMS
            if use_stored_terms
            else HYBRID_KEYWORD_WEIGHT,
            keyword_ranking=keyword_ranking,
            query_embedding=query_embedding,
        )

    async def _rank_keyword(self, query: SearchCapturesQuery) -> list[UUID]:
        """keyword 検索で、検索語の語を含む順(TF-IDF の点が高い順)の capture_id を返す。

        順位の求め方は、実装で分かれる。`stored_terms` で準備ができているときは、保存した語から
        求める(`_rank_by_stored_terms`)。本文は読まない。それ以外(`scan`、または準備ができて
        いない間)は、所有者の完了した行の本文を全件読み、`rank_capture_by_keyword` で、検索のたびに
        語に分けて求める。この場合の語の分け方は `tokenize_text` で、`self._tokenize` ではない。

        どちらの順位も、同じ点の付け方(`tf x idf`)なので、検索語の分け方が同じなら、同じ並びになる。
        分け方は、`scan` が `tokenize_text`、`stored_terms` が sudachi で違うので、並びは、完全には
        一致しない。

        準備の判定(`_should_use_stored_terms`)は、1 回の検索で 1 回だけ呼ぶ。判定は一定時間使い回す
        とはいえ、結果を変数に持たずに複数回呼ぶと、途中で判定が変わったときに、`scan` と
        `stored_terms` の結果が混ざるため。

        Args:
            query: 所有者、検索語、検索方式。

        Returns:
            点の高い順の capture_id。同点は capture_id の昇順。検索語の語を含む記録が無ければ
            空。上限(`CAPTURE_SEARCH_LIMIT`)は、ここでは切らない。呼び出し側が、先頭から切る。
        """

        use_stored_terms = await self._should_use_stored_terms()
        if use_stored_terms:
            return await self._rank_by_stored_terms(query)
        documents = await self._repository.list_search_documents(query.user_id)
        return rank_capture_by_keyword(documents, user_id=query.user_id, query=query.q)

    async def _rank_by_stored_terms(self, query: SearchCapturesQuery) -> list[UUID]:
        """保存した語から、keyword の順位(TF-IDF の点が高い順の capture_id)を求める。

        質問を `self._tokenize` で語に分け、その語を含む記録と出現回数(転置索引)、利用者の
        完了した記録の数(idf の分母 N)を DB から引いて、`rank_by_stored_terms` で点を付ける。
        本文は読まない。検索のたびに全件の本文を分け直す `scan` と違い、読むのは、質問の語に
        当たる行だけで済む。

        質問の分け方は、書き込み時に語を保存した分け方(`tokenize`)と同じでなければ、語が
        一致しない。`scan` の `tokenize_text` ではない。

        質問に語が 1 つも無いとき(記号だけなど)は、DB を引かずに空を返す。`scan` の
        `rank_capture_by_keyword` と同じ扱い。

        呼ぶ前に、`_should_use_stored_terms` で、語の表が最新であることを確かめておく。最新で
        ない行が残っていると、その記録は、この順位に出てこない。ここでは、確かめない。

        Args:
            query: 所有者、検索語、検索方式。所有者の行だけを引く。

        Returns:
            点の高い順の capture_id。同点は capture_id の昇順。質問の語を含む記録が無ければ空。
        """

        terms = self._tokenize(query.q)
        if not terms:
            return []
        postings = await self._repository.find_term_postings(
            query.user_id, terms=list(dict.fromkeys(terms))
        )
        corpus_size = await self._repository.count_term_documents(query.user_id)
        return rank_by_stored_terms(terms, postings=postings, corpus_size=corpus_size)

    async def _should_use_stored_terms(self) -> bool:
        """keyword の順位を、保存した語から求めてよいかを返す。

        設定が `stored_terms` で、かつ、語の表が最新でない完了した Capture が 0 件のときだけ
        True。語が欠けた記録は、保存した語で検索すると見つからないので、1 件でも残っていれば
        False にして、呼び出し側は `scan` を使う。判定は `StoredTermsReadiness` が、一定時間
        使い回す。

        設定が `scan` のときは、判定(件数の問い合わせ)を呼ばない。語を使わない検索で、完了した
        行の件数に比例する問い合わせを、走らせる必要は無いため。

        keyword と hybrid の検索で、1 回の検索につき、1 回だけ呼ぶ。重みの選択と、keyword の
        順位の取得で、別々に呼ぶと、判定が切り替わる瞬間に、2 つが食い違うため。

        Returns:
            保存した語を使ってよければ True。
        """

        if self._keyword_backend != CAPTURE_KEYWORD_BACKEND_STORED_TERMS:
            return False
        assert self._terms_readiness is not None
        return await self._terms_readiness.is_ready(
            partial(
                self._repository.count_captures_without_current_terms,
                tokenizer_version=CAPTURE_TERMS_TOKENIZER_VERSION,
            )
        )

    def _validate_reply_body(self, body: str) -> str:
        """返信の本文の前後の空白を除き、長さを検証する。

        Args:
            body: 返信の本文。

        Returns:
            前後の空白を除いた本文。

        Raises:
            CaptureReplyInvalidError: 除いたあとの本文が空、または `MAX_REPLY_LENGTH` を超えるとき。
        """

        stripped_body = body.strip()
        if not stripped_body or len(stripped_body) > MAX_REPLY_LENGTH:
            raise CaptureReplyInvalidError()
        return stripped_body
