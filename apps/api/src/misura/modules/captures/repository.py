import hashlib
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, delete, func, insert, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.embedding import Embedding
from misura.modules.captures.constants import (
    CAPTURE_AGGREGATE_TYPE,
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
    CAPTURE_PROCESSING_REQUESTED,
    CAPTURE_ROUTE_CLARIFY,
    CAPTURE_SCENARIO_STATUS_ACCEPTED,
    CAPTURE_SCENARIO_STATUS_PROPOSED,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_FAILED,
    CAPTURE_STATUS_ON_HOLD,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
)
from misura.modules.captures.conversation import ConversationTurn
from misura.modules.captures.models import (
    CaptureEmbeddingModel,
    CaptureMessageModel,
    CaptureModel,
    CaptureScenarioModel,
    CaptureTermModel,
    CaptureTermSetModel,
)
from misura.modules.captures.policies import ScenarioProposal
from misura.modules.captures.search import SearchDocument
from misura.modules.captures.today import TodayCandidate
from misura.modules.captures.types import (
    Capture,
    CaptureMessage,
    CaptureScenario,
)
from misura.modules.outbox.constants import OUTBOX_STATUS_PENDING
from misura.modules.outbox.models import OutboxModel


class CaptureRepository:
    """Capture と、それに付くシナリオ、embedding、outbox の永続化。

    API から呼ぶ読み書きは、すべて `user_id` を条件に含める。`user_id` を取らないのは、
    Worker が `capture_id` と処理世代で操作するメソッドと、outbox の操作だけ。
    更新は条件付き UPDATE で行い、対象でなければ None か False を返す。例外にはしない。
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_capture_id(self, capture_id: UUID) -> Capture | None:
        """所有者を問わず、id で Capture を 1 件読む。

        Worker が job の引数の `capture_id` だけで読むために使う。API からは使わない。
        シナリオは付けない。

        Args:
            capture_id: Capture の id。

        Returns:
            見つかった Capture。無ければ None。
        """

        stmt = select(CaptureModel).where(CaptureModel.id == capture_id)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return _to_capture(row)

    async def get_by_id(self, user_id: UUID, *, capture_id: UUID) -> Capture | None:
        """所有者の Capture を、シナリオ付きで 1 件読む。

        Args:
            user_id: 所有者。別ユーザーの行は読まない。
            capture_id: Capture の id。

        Returns:
            見つかった Capture。無い、または別ユーザーの行なら None。
        """

        stmt = select(CaptureModel).where(
            CaptureModel.id == capture_id, CaptureModel.user_id == user_id
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        scenario_row = await self.get_capture_scenario(user_id, capture_id=capture_id)
        return _to_capture(row, scenario_row)

    async def get_by_idempotency_key(self, user_id: UUID, *, key: str) -> Capture | None:
        """冪等キーで、所有者の Capture を 1 件読む。

        作成 API が、同じキーの再送か、本文が違う衝突かを判定するために使う。
        シナリオは付けない。

        Args:
            user_id: 所有者。
            key: 作成時に受け取った冪等キー。

        Returns:
            見つかった Capture。無ければ None。
        """

        stmt = select(CaptureModel).where(
            CaptureModel.user_id == user_id, CaptureModel.idempotency_key == key
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return _to_capture(row)

    async def get_capture_scenario(
        self, user_id: UUID, *, capture_id: UUID
    ) -> CaptureScenarioModel | None:
        """所有者の Capture に付くシナリオの行を読む。

        他のメソッドと違い、ドメインの型ではなく ORM のモデルを返す。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。

        Returns:
            シナリオの行。無い、または別ユーザーの行なら None。
        """

        stmt = select(CaptureScenarioModel).where(
            CaptureScenarioModel.capture_id == capture_id,
            CaptureScenarioModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        user_id: UUID,
        *,
        limit: int,
        start_created_at: datetime | None = None,
        start_capture_id: UUID | None = None,
    ) -> list[Capture]:
        """所有者の Capture を、新しい順に読む。

        並びは `created_at` と `id` の降順で、続きは keyset で読む。次のページの
        開始位置は、前のページの最後の行の `created_at` と `id` で渡す。2 つが両方
        揃ったときだけ、その位置より古い行から読む。シナリオは、ページ全体を
        1 回の追加クエリでまとめて読む。

        Args:
            user_id: 所有者。
            limit: 読む最大件数。
            start_created_at: 開始位置の作成時刻。
            start_capture_id: 開始位置の id。

        Returns:
            新しい順の Capture。無ければ空のリスト。
        """

        stmt = select(CaptureModel).where(CaptureModel.user_id == user_id)
        if start_created_at is not None and start_capture_id is not None:
            stmt = stmt.where(
                tuple_(CaptureModel.created_at, CaptureModel.id)
                < (start_created_at, start_capture_id)
            )
        stmt = stmt.order_by(CaptureModel.created_at.desc(), CaptureModel.id.desc()).limit(limit)
        result = await self._session.execute(stmt)
        rows = result.scalars().all()
        if not rows:
            return []

        scenario_result = await self._session.execute(
            select(CaptureScenarioModel).where(
                CaptureScenarioModel.user_id == user_id,
                CaptureScenarioModel.capture_id.in_([row.id for row in rows]),
            )
        )
        scenarios = {scenario.capture_id: scenario for scenario in scenario_result.scalars()}
        return [_to_capture(row, scenarios.get(row.id)) for row in rows]

    async def list_search_documents(self, user_id: UUID) -> list[SearchDocument]:
        """検索の候補を読み出す。所有者の completed 行だけを返す。

        embedding が無い行も候補に残す。outer join を使う。キーワード検索は
        embedding を使わないので、無い行も当たる必要がある。意味検索は
        search.py 側で embedding が無い行を除く。

        Args:
            user_id: 所有者。別ユーザーの行は読まない。

        Returns:
            新しい順の SearchDocument。
        """

        stmt = (
            select(CaptureModel, CaptureEmbeddingModel)
            .outerjoin(CaptureEmbeddingModel, CaptureEmbeddingModel.capture_id == CaptureModel.id)
            .where(CaptureModel.user_id == user_id, CaptureModel.status == CAPTURE_STATUS_COMPLETED)
            .order_by(CaptureModel.created_at.desc(), CaptureModel.id.desc())
        )
        result = await self._session.execute(stmt)
        return [
            SearchDocument(
                capture_id=row.id,
                user_id=row.user_id,
                status=row.status,
                text=row.raw_text,
                embedding=_to_embedding(embedding_row),
            )
            for row, embedding_row in result.all()
        ]

    async def list_captures_by_ids(
        self, user_id: UUID, *, capture_ids: Sequence[UUID]
    ) -> list[Capture]:
        """id の一覧から、所有者の Capture を scenario 付きで読む。

        Today、検索、日次ダイジェストが、順位付けで求めた id から、画面や内容に出す
        Capture を引くのに使う。

        返す順序は保証しない。SQL の IN は順序を持たない。呼び出し側が
        順位に合わせて並べ直す。所有者が違う id と、順位付けのあとに削除された id は、
        黙って落とすので、返る件数は `capture_ids` より少ないことがある。

        Args:
            user_id: 所有者。
            capture_ids: 読みたい Capture の id。空なら DB を叩かず空を返す。

        Returns:
            見つかった Capture。scenario が無い Capture は `scenario` が None。
            1 件も無ければ空のリスト。
        """

        if not capture_ids:
            return []

        stmt = (
            select(CaptureModel, CaptureScenarioModel)
            .outerjoin(CaptureScenarioModel, CaptureScenarioModel.capture_id == CaptureModel.id)
            .where(CaptureModel.user_id == user_id, CaptureModel.id.in_(capture_ids))
        )
        result = await self._session.execute(stmt)
        return [_to_capture(row, scenario_row) for row, scenario_row in result.all()]

    async def list_open_scenario_candidates(self, user_id: UUID) -> list[TodayCandidate]:
        """未完了のシナリオを、Today とダイジェストの候補として読む。

        completed の Capture で、シナリオが付き、`done_at` が null の行が対象。
        シナリオが proposed か accepted かは問わない。期限による絞り込みは SQL では
        行わない。今日の終わりの判定は夏時間を含むため、`rank_today` と `count_deadlines`
        の側で、ユーザーの timezone を使って行う。そのため、期限が明日以降の行や、
        期限が過ぎた行も返す。

        Today の一覧と、日次ダイジェストの `items`、期限の件数が、同じ候補を読む。
        読む条件を変えると、両方の結果が変わる。

        Args:
            user_id: 所有者。別ユーザーの行は読まない。

        Returns:
            優先度の計算と、期限の数え上げに必要な項目だけを持つ TodayCandidate。
            並びは保証しない。順位付けは `rank_today` が行う。対象が無ければ空のリスト。
        """

        stmt = (
            select(
                CaptureScenarioModel.capture_id,
                CaptureModel.urgency_score,
                CaptureScenarioModel.due_at,
                CaptureModel.created_at,
            )
            .join(CaptureModel, CaptureModel.id == CaptureScenarioModel.capture_id)
            .where(
                CaptureModel.user_id == user_id,
                CaptureModel.status == CAPTURE_STATUS_COMPLETED,
                CaptureScenarioModel.done_at.is_(None),
            )
        )
        result = await self._session.execute(stmt)
        return [
            TodayCandidate(
                capture_id=capture_id,
                urgency_score=urgency_score,
                due_at=due_at,
                created_at=created_at,
            )
            for capture_id, urgency_score, due_at, created_at in result.all()
        ]

    async def list_messages(self, user_id: UUID, *, capture_id: UUID) -> list[CaptureMessage]:
        """所有者の Capture に付いた、聞き返しと返信を、position の順に読む。

        記録が無いときと、別ユーザーの記録のときは、どちらも空の list を返す。メッセージの
        無い記録と区別しない。区別が要るとき(404 を返すかどうか)は、呼び出し側が、先に
        `get_by_id` で記録を確かめる。

        Args:
            user_id: 所有者。別ユーザーの行は読まない。
            capture_id: Capture の id。

        Returns:
            メッセージの list。古い順。無ければ空。
        """

        stmt = (
            select(CaptureMessageModel)
            .where(
                CaptureMessageModel.capture_id == capture_id, CaptureMessageModel.user_id == user_id
            )
            .order_by(CaptureMessageModel.position)
        )
        rows = await self._session.scalars(stmt)
        return [_to_capture_message(row) for row in rows]

    async def list_conversation(self, capture_id: UUID) -> list[ConversationTurn]:
        """Worker が解析に渡す、記録のやり取りを、position の順に読む。

        `claim_capture` が、記録を processing にする transaction の中で呼ぶ。解析の間は
        DB 接続を持たないので、ここで読んだものだけが、解析器に渡る。Worker は利用者を
        またいで動くので、所有者では絞らない(`get_by_capture_id` と同じ)。

        話し手、本文、書いた日時を返す。日時は、返信の「明日」を、返信した日から数えるために使う。
        position は、AI に渡す文字列に要らないので返さない。

        Args:
            capture_id: Capture の id。

        Returns:
            やり取りの list。古い順。無ければ空。
        """

        stmt = (
            select(
                CaptureMessageModel.role, CaptureMessageModel.body, CaptureMessageModel.created_at
            )
            .where(CaptureMessageModel.capture_id == capture_id)
            .order_by(CaptureMessageModel.position)
        )
        rows = await self._session.execute(stmt)
        return [
            ConversationTurn(role=row.role, body=row.body, created_at=row.created_at)
            for row in rows
        ]

    async def create_capture(
        self,
        user_id: UUID,
        *,
        capture_id: UUID,
        raw_text: str,
        idempotency_key: str,
        request_hash: str,
        outbox_id: UUID,
    ) -> Capture:
        """Capture と outbox の行を、同じ transaction で作る。

        Capture は pending で作る。API の応答を待たせずに、Worker の処理を
        予約するため、2 行を一緒に flush する。同じ所有者と冪等キーの行が既にあれば、
        flush で IntegrityError になる。呼び出し側が、再送か衝突かを判定する。

        Args:
            user_id: 所有者。
            capture_id: 新しい Capture の id。
            raw_text: 検証済みの本文。
            idempotency_key: 冪等キー。
            request_hash: 本文から求めた hash。再送と衝突の判定に使う。
            outbox_id: 新しい outbox の id。

        Returns:
            作った Capture。
        """

        capture = CaptureModel(
            id=capture_id,
            user_id=user_id,
            raw_text=raw_text,
            status=CAPTURE_STATUS_PENDING,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        outbox = _processing_outbox(
            outbox_id=outbox_id,
            user_id=capture.user_id,
            capture_id=capture.id,
            processing_generation=1,
        )
        self._session.add(capture)
        self._session.add(outbox)
        await self._session.flush()
        await self._session.refresh(capture)
        return _to_capture(capture)

    async def update_capture(
        self, user_id: UUID, *, capture_id: UUID, raw_text: str
    ) -> Capture | None:
        """所有者の本文を更新する。pending、on_hold、failed の行だけが対象。

        更新できる状態を、UPDATE の条件に含める。処理中や完了済みの行は更新しない。on_hold は
        止めたままにし、翌月の job が、新しい本文を読む。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。
            raw_text: 検証済みの新しい本文。

        Returns:
            更新後の Capture。対象でなければ None。存在しないのか、更新できない
            状態なのかは区別しないので、呼び出し側が `get_by_id` で判別する。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.user_id == user_id,
                CaptureModel.status.in_(
                    [CAPTURE_STATUS_PENDING, CAPTURE_STATUS_ON_HOLD, CAPTURE_STATUS_FAILED]
                ),
            )
            .values(raw_text=raw_text, updated_at=func.now())
            .returning(CaptureModel)
        )
        row = await self._session.scalar(stmt)
        if row is None:
            return None

        return _to_capture(row)

    async def update_processing_status(
        self,
        *,
        capture_id: UUID,
        processing_generation: int,
        expected_statuses: Collection[str],
        status: str,
    ) -> bool:
        """処理状態を、期待する状態のどれかのときだけ別の状態へ進める。

        `status` が `expected_statuses` のどれかに一致し、かつ `processing_generation` が
        一致するときだけ更新する。古い世代の job や、別の job が先に進めた行は更新されない。
        状態の条件は 1 つの UPDATE 文の `IN` で判定するので、複数の状態を許しても、判定と
        更新の間に状態が変わることは無い。

        Args:
            capture_id: Capture の id。
            processing_generation: job の引数の処理世代。
            expected_statuses: 更新前に期待する状態の集まり。`frozenset` かタプルで渡す。
                str を渡すと、1 文字ずつの集まりとして扱われ、誤動作する。
            status: 更新後の状態。

        Returns:
            更新したら True。条件に合う行が無ければ False。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.status.in_(expected_statuses),
                CaptureModel.processing_generation == processing_generation,
            )
            .values(status=status, updated_at=func.now())
            .returning(CaptureModel.id)
        )
        return await self._session.scalar(stmt) is not None

    async def delete_capture(self, user_id: UUID, *, capture_id: UUID) -> bool:
        """所有者の Capture を削除する。

        シナリオと embedding は外部キーの `on delete cascade` で消える。outbox は外部キーが
        無いので、同じ transaction で明示的に消す。Capture が消えなかったとき(無い、または
        別ユーザーの行)は、outbox にも触れない。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。

        Returns:
            削除したら True。無い、または別ユーザーの行なら False。
        """

        stmt = (
            delete(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.user_id == user_id,
            )
            .returning(CaptureModel.id)
        )
        deleted_id = await self._session.scalar(stmt)
        if deleted_id is None:
            return False

        await self._session.execute(
            delete(OutboxModel).where(
                OutboxModel.aggregate_type == CAPTURE_AGGREGATE_TYPE,
                OutboxModel.aggregate_id == capture_id,
            )
        )
        return True

    async def retry_failed_capture(
        self, user_id: UUID, *, capture_id: UUID, outbox_id: UUID
    ) -> Capture | None:
        """failed の Capture を、次の世代の pending に戻して再処理を予約する。

        `processing_generation` を 1 増やし、その世代の outbox を同じ transaction で
        足す。古い世代の job は、世代が合わず、何も変えない。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。
            outbox_id: 新しい outbox の id。

        Returns:
            戻した Capture。failed でない、または所有者が違えば None。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.user_id == user_id,
                CaptureModel.status == CAPTURE_STATUS_FAILED,
            )
            .values(
                status=CAPTURE_STATUS_PENDING,
                processing_generation=CaptureModel.processing_generation + 1,
                updated_at=func.now(),
            )
            .returning(CaptureModel)
        )

        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None

        outbox = _processing_outbox(
            outbox_id=outbox_id,
            user_id=row.user_id,
            capture_id=row.id,
            processing_generation=row.processing_generation,
        )
        self._session.add(outbox)
        await self._session.flush()

        return _to_capture(row)

    async def hold_capture(
        self, *, capture_id: UUID, processing_generation: int, until: datetime, outbox_id: UUID
    ) -> bool:
        """処理中の Capture を on_hold にして、`until` に再開する予約を足す。

        relay は `available_at` を過ぎた outbox だけを配送するので、`until` を入れた行を
        足せば、再開のための定期処理は要らない。`processing_generation` を 1 増やし、
        その世代の outbox を同じ transaction で足す。止める前の job が重複して届いても、
        世代が合わず、何も変えない。

        Args:
            capture_id: Capture の id。
            processing_generation: job の引数の処理世代。
            until: 処理を再開する時刻。
            outbox_id: 新しい outbox の id。

        Returns:
            止めたら True。processing でないか、世代が違えば False で、予約も足さない。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.status == CAPTURE_STATUS_PROCESSING,
                CaptureModel.processing_generation == processing_generation,
            )
            .values(
                status=CAPTURE_STATUS_ON_HOLD,
                processing_generation=CaptureModel.processing_generation + 1,
                updated_at=func.now(),
            )
            .returning(CaptureModel)
        )
        row = await self._session.scalar(stmt)
        if row is None:
            return False

        outbox = _processing_outbox(
            outbox_id=outbox_id,
            user_id=row.user_id,
            capture_id=row.id,
            processing_generation=row.processing_generation,
            available_at=until,
        )
        self._session.add(outbox)
        await self._session.flush()
        return True

    async def recover_stalled_captures(
        self, *, stalled_before: datetime, outbox_id_factory: Callable[[], UUID]
    ) -> int:
        """処理が止まった Capture を、次の世代の pending に戻して再処理を予約する。

        `updated_at` が `stalled_before` より前の行のうち、次の 2 つを、止まったと見なす。
        どちらも、誰も進めないまま残る。

        - processing: worker が、job の途中で落ちた。
        - pending で、配送待ちの outbox が無い: 配送した後に、始まる前の job か、再試行を待つ
          job が、Redis から失われた。

        配送待ちの outbox がある pending には触れない。relay が届ければ処理されるので、戻すと、
        予約が重なるため。

        `retry_failed_capture` と同じく、`processing_generation` を 1 増やし、その世代の
        outbox を同じ transaction で足す。利用者の操作ではなくシステムが戻すので、
        所有者では絞らず、全ユーザーの行を対象にする。

        世代を進めるのは、止まったと見なした job が、実は遅れて動いていたか、順番を待っていた
        場合に備えるため。
        古い世代の job は、世代が合わず、行を何も変えない。`updated_at` も今にするので、
        戻した行が、次の回復の実行で、すぐにまた拾われることはない。

        戻すのは `UPDATE ... RETURNING` の 1 回で、条件に合う行だけが変わる。回復が
        同時に 2 つ走っても、同じ行を 2 回戻すことはなく、outbox も行ごとに 1 件になる。
        on_hold、completed、failed の行には触れない。on_hold を戻すと、翌月を待たずに AI を
        呼ぶため。

        Args:
            stalled_before: これより前に更新された行だけを、止まったと見なす。
                呼び出し側が、今から `STALLED_AFTER` を引いて渡す。
            outbox_id_factory: 戻した行ごとに呼び、新しい outbox の id を発行する。
                戻した行が無ければ呼ばない。

        Returns:
            戻した行の数。止まった行が無ければ 0。
        """

        undelivered = (
            select(OutboxModel.id)
            .where(
                OutboxModel.aggregate_id == CaptureModel.id,
                OutboxModel.status == OUTBOX_STATUS_PENDING,
            )
            .exists()
        )

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.updated_at < stalled_before,
                or_(
                    CaptureModel.status == CAPTURE_STATUS_PROCESSING,
                    and_(CaptureModel.status == CAPTURE_STATUS_PENDING, ~undelivered),
                ),
            )
            .values(
                status=CAPTURE_STATUS_PENDING,
                processing_generation=CaptureModel.processing_generation + 1,
                updated_at=func.now(),
            )
            .returning(CaptureModel)
        )
        rows = (await self._session.scalars(stmt)).all()
        for row in rows:
            outbox = _processing_outbox(
                outbox_id=outbox_id_factory(),
                user_id=row.user_id,
                capture_id=row.id,
                processing_generation=row.processing_generation,
            )
            self._session.add(outbox)
        await self._session.flush()
        return len(rows)

    async def complete_capture_classification(
        self,
        *,
        capture_id: UUID,
        processing_generation: int,
        category: str,
        route: str,
        urgency: str,
        urgency_score: Decimal | None,
        confidence: Decimal,
        policy_version: str,
        question_version: str,
        clarification_text: str | None,
        scenario: ScenarioProposal | None = None,
        embedding: Embedding | None = None,
    ) -> Capture | None:
        """処理中の Capture を、分類の結果と一緒に completed にする。

        `status` が processing で、`processing_generation` も一致するときだけ
        更新する。分類の列、緊急度、聞き返し文を同じ UPDATE で書き、続けて、
        シナリオと embedding を同じ transaction で書く。

        聞き返し文があるときは、assistant のメッセージとして、記録の中の次の position
        (最大 + 1)にも足す。`clarification_text` の列は、一覧と、返信を受けるかの判定に使う
        最新の聞き返しの写し。メッセージは、詳細の thread と、次の解析が読むやり取りの履歴。
        UPDATE が当たらなかったとき(世代が古い job など)は、メッセージも足さない。足すと、
        古い job の聞き返しが、履歴に残るため。

        embedding は、行が無ければ作り、本文の hash が違えば置き換え、同じなら
        そのまま残す。

        Args:
            capture_id: Capture の id。
            processing_generation: job の引数の処理世代。
            category: 正規化済みの category。
            route: 確定した route。
            urgency: 緊急度の label。
            urgency_score: 保存する緊急度。範囲外なら None。
            confidence: 分類の確信度。
            policy_version: route の policy の版。
            question_version: 分類の質問の版。
            clarification_text: 聞き返し文。clarify でない、または聞き返しが上限に達したときは
                None。None のときは、メッセージを足さない。
            scenario: 保存するシナリオの提案。無ければ None。
            embedding: 保存する embedding。作らなかったときは None。

        Returns:
            完了した Capture。シナリオは付かない。対象でなければ None。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.status == CAPTURE_STATUS_PROCESSING,
                CaptureModel.processing_generation == processing_generation,
            )
            .values(
                status=CAPTURE_STATUS_COMPLETED,
                category=category,
                route=route,
                urgency=urgency,
                urgency_score=urgency_score,
                confidence=confidence,
                policy_version=policy_version,
                question_version=question_version,
                processed_at=func.now(),
                clarification_text=clarification_text,
                updated_at=func.now(),
            )
            .returning(CaptureModel)
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None

        if scenario is not None:
            self._session.add(
                CaptureScenarioModel(
                    capture_id=row.id,
                    user_id=row.user_id,
                    route=scenario.route,
                    status=scenario.status,
                    title=scenario.title,
                    amount=scenario.amount,
                    policy_version=scenario.policy_version,
                    due_at=scenario.due_at,
                    created_at=func.now(),
                    updated_at=func.now(),
                )
            )

        if embedding is not None:
            content_hash = _content_hash(row.raw_text)
            existing = await self._session.get(CaptureEmbeddingModel, row.id)
            if existing is None:
                self._session.add(
                    CaptureEmbeddingModel(
                        capture_id=row.id,
                        user_id=row.user_id,
                        content_text=row.raw_text,
                        content_hash=content_hash,
                        embedding=list(embedding.vector),
                        embedding_model=embedding.model,
                        embedding_dimensions=embedding.dimensions,
                        embedding_version=embedding.version,
                        created_at=func.now(),
                        updated_at=func.now(),
                    )
                )
            elif existing.content_hash != content_hash:
                existing.content_text = row.raw_text
                existing.content_hash = content_hash
                existing.embedding = list(embedding.vector)
                existing.embedding_model = embedding.model
                existing.embedding_dimensions = embedding.dimensions
                existing.embedding_version = embedding.version
                existing.updated_at = func.now()

        if clarification_text is not None:
            position = await self._next_message_position(row.user_id, capture_id=row.id)
            capture_message = CaptureMessageModel(
                capture_id=row.id,
                user_id=row.user_id,
                position=position,
                role=CAPTURE_MESSAGE_ROLE_ASSISTANT,
                body=clarification_text,
            )
            self._session.add(capture_message)

        await self._session.flush()

        return _to_capture(row)

    async def set_scenario_done(self, user_id: UUID, *, capture_id: UUID, done: bool) -> bool:
        """所有者のシナリオを、完了にする、または未完了に戻す。

        done が True なら `done_at` に現在時刻を入れる。既に入っているときは上書きせず、
        最初に完了にした時刻を残す。これにより、同じ操作を繰り返しても結果が変わらない。
        done が False なら `done_at` を null に戻す。シナリオの `status`(proposed か
        accepted か)は見ない。確認済みかどうかと、済ませたかどうかは独立している。

        Args:
            user_id: 所有者。別ユーザーの行は更新しない。
            capture_id: Capture の id。シナリオは Capture と同じ id で 1 行まで。
            done: True なら完了にする。False なら未完了に戻す。

        Returns:
            シナリオの行があれば True。既に同じ状態でも True を返す。行が無い、または
            別ユーザーの行なら False。
        """

        done_at = func.coalesce(CaptureScenarioModel.done_at, func.now()) if done else None
        stmt = (
            update(CaptureScenarioModel)
            .where(
                CaptureScenarioModel.capture_id == capture_id,
                CaptureScenarioModel.user_id == user_id,
            )
            .values(done_at=done_at, updated_at=func.now())
            .returning(CaptureScenarioModel.capture_id)
        )
        return await self._session.scalar(stmt) is not None

    async def accept_capture_scenario(self, user_id: UUID, *, capture_id: UUID) -> bool:
        """所有者の proposed のシナリオを、accepted にする。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。

        Returns:
            更新したら True。無い、別ユーザーの行、または proposed でなければ False。
        """

        stmt = (
            update(CaptureScenarioModel)
            .where(
                CaptureScenarioModel.user_id == user_id,
                CaptureScenarioModel.capture_id == capture_id,
                CaptureScenarioModel.status == CAPTURE_SCENARIO_STATUS_PROPOSED,
            )
            .values(status=CAPTURE_SCENARIO_STATUS_ACCEPTED, updated_at=func.now())
            .returning(CaptureScenarioModel)
        )
        return await self._session.scalar(stmt) is not None

    async def has_same_content_embedding(
        self, user_id: UUID, *, capture_id: UUID, text: str
    ) -> bool:
        """所有者の embedding が、この本文と同じ内容から作られているか確かめる。

        本文の sha256 を、保存済みの `content_hash` と比べる。同じなら、
        embedding を作り直す必要がない。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。
            text: 比べる本文。完了更新が hash を求める本文と同じものを渡す。

        Returns:
            同じ内容の embedding があれば True。
        """

        stmt = select(CaptureEmbeddingModel).where(
            CaptureEmbeddingModel.capture_id == capture_id,
            CaptureEmbeddingModel.user_id == user_id,
            CaptureEmbeddingModel.content_hash == _content_hash(text),
        )
        return await self._session.scalar(stmt) is not None

    async def save_capture_terms(
        self,
        user_id: UUID,
        *,
        capture_id: UUID,
        tokenizer_version: str,
        term_counts: Mapping[str, int],
    ) -> bool:
        """所有者の Capture について、本文を語に分けた結果を保存する。

        keyword 検索が、検索のたびに全文書を語に分け直さずに済むよう、語を書き込み時に
        1 回だけ求めて保存する。語が 1 つも無い本文(記号だけ)も、語の表の行は作る。
        idf の分母(完了した記録の数)に、その本文も数えるため。

        本文の sha256 と分け方の版が、保存済みの行と同じなら、何も変えない。どちらかが
        違えば、古い語を消して入れ直す。同じ内容を何度保存しても、結果が変わらないので、
        job の再試行で呼ばれても、二重にならない。本文の hash は、`captures.raw_text` から
        求める。呼び出し側が渡す語は、同じ本文から作ったものとする。

        Args:
            user_id: 所有者。別ユーザーの Capture には保存しない。
            capture_id: Capture の id。
            tokenizer_version: 語に分けた方式の版。作り直しの判定に使う。
            term_counts: 語から、本文での出現回数への対応。空でもよい。

        Returns:
            保存した(または、すでに同じ内容が保存されていた)ときは True。Capture が
            存在しない、または所有者が違うときは False。
        """

        raw_text = await self._get_raw_text(user_id, capture_id=capture_id)
        if raw_text is None:
            return False

        content_hash = _content_hash(raw_text)
        term_set = await self._session.get(CaptureTermSetModel, capture_id)
        if term_set is None:
            self._session.add(
                CaptureTermSetModel(
                    capture_id=capture_id,
                    user_id=user_id,
                    content_hash=content_hash,
                    tokenizer_version=tokenizer_version,
                )
            )
        elif (
            term_set.content_hash == content_hash
            and term_set.tokenizer_version == tokenizer_version
        ):
            return True
        else:
            await self._session.execute(
                delete(CaptureTermModel).where(
                    CaptureTermModel.capture_id == capture_id,
                )
            )
            term_set.content_hash = content_hash
            term_set.tokenizer_version = tokenizer_version
            term_set.updated_at = func.now()
        await self._session.flush()

        if term_counts:
            await self._session.execute(
                insert(CaptureTermModel),
                [
                    {
                        "capture_id": capture_id,
                        "user_id": user_id,
                        "term": term,
                        "term_count": term_count,
                    }
                    for term, term_count in term_counts.items()
                ],
            )
        return True

    async def count_term_documents(self, user_id: UUID) -> int:
        """語の表がある、所有者の Capture の数を返す(idf の分母 N)。

        TF-IDF の idf は、「その語を含む記録の割合」で決まる。分母は、検索の対象になる
        記録の数で、語が 1 つも無い記録も含む。数えないと、今の検索(`rank_capture_by_keyword`)
        と idf が変わり、順位が入れ替わりうる。ほかの利用者の記録は数えない。他人が記録を
        増やしただけで、自分の結果の順位が変わらないようにするため。

        Args:
            user_id: 所有者。

        Returns:
            語の表の行数。
        """

        stmt = (
            select(func.count())
            .select_from(CaptureTermSetModel)
            .where(CaptureTermSetModel.user_id == user_id)
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def count_captures_without_current_terms(self, *, tokenizer_version: str) -> int:
        """語の表が最新でない、完了した Capture の数を返す。

        語の表が最新でないのは、次のどちらか。`capture_term_sets` に行が無い(PR 3 より前に
        完了した記録など)。行はあるが、`tokenizer_version` が引数と違う(辞書を上げたあと)。
        語が 0 件の記録(記号だけ)も、行があって版が合っていれば、最新と見なす。

        `stored_terms` で検索してよいかの判定に使う。0 件でなければ、語の表に無い記録は、
        検索で見つからない。そのため、呼び出し側は `scan` を使う。

        利用者を絞らず、全利用者の行を数える。1 人でも欠けていれば、切り替えてはいけないため。
        完了していない行(pending、processing、failed)は数えない。語は、完了のときに書く。
        本文の変更は見ない。完了した行の本文は変わらないので、版だけで足りる。

        Args:
            tokenizer_version: 今の語の分け方の版。通常は `CAPTURE_TERMS_TOKENIZER_VERSION`。

        Returns:
            語の表が無い、または版が違う、完了した Capture の数。
        """

        stmt = (
            select(func.count())
            .select_from(CaptureModel)
            .outerjoin(CaptureTermSetModel, CaptureModel.id == CaptureTermSetModel.capture_id)
            .where(
                CaptureModel.status == CAPTURE_STATUS_COMPLETED,
                or_(
                    CaptureTermSetModel.capture_id.is_(None),
                    CaptureTermSetModel.tokenizer_version != tokenizer_version,
                ),
            )
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def find_term_postings(
        self, user_id: UUID, *, terms: Sequence[str]
    ) -> dict[str, dict[UUID, int]]:
        """質問の語ごとに、その語を含む Capture と出現回数を返す(転置索引の引き当て)。

        点の計算は、ここではしない。SQL で計算すると、浮動小数点の丸めの違いで、同点に近い
        記録の順が、今の検索と入れ替わりうるため。DB は、語の引き当てだけを受け持ち、点の
        計算は Python の `rank_by_stored_terms` に任せる。ある語の df(その語を含む記録の
        数)は、返した辞書の長さから求まる。

        Args:
            user_id: 所有者。他人の記録の語は返さない。
            terms: 引き当てる語。重複があっても、結果には 1 回だけ入る。空なら、DB には
                問い合わせない。

        Returns:
            語から、`{capture_id: 出現回数}` への対応。どの記録にも無い語は、キーに入らない。
        """

        if not terms:
            return {}

        stmt = select(
            CaptureTermModel.capture_id, CaptureTermModel.term, CaptureTermModel.term_count
        ).where(CaptureTermModel.user_id == user_id, CaptureTermModel.term.in_(terms))
        postings: dict[str, dict[UUID, int]] = {}
        for capture_id, term, term_count in await self._session.execute(stmt):
            postings.setdefault(term, {})[capture_id] = term_count
        return postings

    async def reply_to_clarification(
        self, user_id: UUID, *, capture_id: UUID, body: str, outbox_id: UUID
    ) -> Capture | None:
        """聞き返しへの返信を保存し、Capture を次の世代の pending に戻して、再処理を予約する。

        戻せるのは、completed で、route が clarify で、答えを待つ聞き返しがある Capture だけ。
        この Capture にはシナリオが無いので、分類を null に戻しても、壊れるものが無い。条件は
        UPDATE の where に置く。読んでから更新すると、2 回の送信が、どちらも条件を通るため。
        1 回目が pending に戻したあとの 2 回目は、条件に当たらず None になる。

        返信のメッセージは、記録の中の次の position(最大 + 1)に足す。UPDATE が行を
        ロックするので、同じ記録への同時の返信は、ここで順番になる。outbox も、新しい世代で、
        同じ transaction で足す。古い世代の job は、世代が合わず、何も変えない。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。
            body: 返信の本文。長さの検証は、呼び出し側が済ませる。
            outbox_id: 新しい outbox の id。

        Returns:
            戻した Capture。条件に当たらない、または所有者が違えば None。
        """

        stmt = (
            update(CaptureModel)
            .where(
                CaptureModel.id == capture_id,
                CaptureModel.user_id == user_id,
                CaptureModel.status == CAPTURE_STATUS_COMPLETED,
                CaptureModel.route == CAPTURE_ROUTE_CLARIFY,
                CaptureModel.clarification_text.is_not(None),
            )
            .values(
                status=CAPTURE_STATUS_PENDING,
                processing_generation=CaptureModel.processing_generation + 1,
                category=None,
                route=None,
                urgency=None,
                urgency_score=None,
                confidence=None,
                policy_version=None,
                question_version=None,
                processed_at=None,
                clarification_text=None,
                updated_at=func.now(),
            )
        ).returning(CaptureModel)
        capture = await self._session.scalar(stmt)
        if capture is None:
            return None

        position = await self._next_message_position(capture.user_id, capture_id=capture.id)
        capture_message = CaptureMessageModel(
            capture_id=capture.id,
            user_id=capture.user_id,
            position=position,
            role=CAPTURE_MESSAGE_ROLE_USER,
            body=body,
        )
        outbox = _processing_outbox(
            outbox_id=outbox_id,
            user_id=capture.user_id,
            capture_id=capture.id,
            processing_generation=capture.processing_generation,
        )
        self._session.add(capture_message)
        self._session.add(outbox)
        await self._session.flush()
        return _to_capture(capture)

    async def _get_raw_text(self, user_id: UUID, *, capture_id: UUID) -> str | None:
        """所有者の Capture の本文だけを読む。

        語の表の保存と照合が、本文の hash を求めるために使う。`get_by_id` は、scenario も
        読んで `Capture` を組み立てるので、本文だけが要るときは、この読み方のほうが軽い。
        所有者の条件を含めるのは、別ユーザーの本文を、読まないため。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。

        Returns:
            本文。存在しない、または所有者が違うときは None。
        """

        return await self._session.scalar(
            select(CaptureModel.raw_text).where(
                CaptureModel.id == capture_id, CaptureModel.user_id == user_id
            )
        )

    async def _next_message_position(self, user_id: UUID, *, capture_id: UUID) -> int:
        """記録に次に足すメッセージの position を返す。

        いまの最大に 1 を足す。メッセージが無ければ 1。呼び出し側は、先に Capture の行を
        UPDATE して、ロックしておく。ロックの前に読むと、同時の書き込みが、同じ position を
        読み、主キーの一意制約で失敗するため。

        Args:
            user_id: 所有者。
            capture_id: Capture の id。

        Returns:
            次の position。
        """

        return (
            await self._session.execute(
                select(func.coalesce(func.max(CaptureMessageModel.position), 0) + 1).where(
                    CaptureMessageModel.capture_id == capture_id,
                    CaptureMessageModel.user_id == user_id,
                )
            )
        ).scalar_one()


def _content_hash(text: str) -> str:
    """本文の内容を表す hash を返す。embedding と語の表が、作り直しの要否を判定するのに使う。

    保存済みの `content_hash` と比べて、本文が変わったかを調べる。求め方を 1 か所に
    まとめるのは、書き込みと照合で、求め方が食い違うと、同じ本文を「違う」と判断して
    作り直し続けてしまうため。

    Args:
        text: 本文。`captures.raw_text` と同じものを渡す。

    Returns:
        本文を UTF-8 で符号化した、SHA-256 の 16 進(64 文字)。
    """

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _to_capture(row: CaptureModel, scenario_row: CaptureScenarioModel | None = None) -> Capture:
    """ORM の行を、ドメインの Capture に直す。

    Args:
        row: Capture の行。
        scenario_row: 付けるシナリオの行。無ければ None。

    Returns:
        scenario_row があれば、シナリオ付きの Capture。
    """

    scenario = None
    if scenario_row is not None:
        scenario = CaptureScenario(
            route=scenario_row.route,
            status=scenario_row.status,
            title=scenario_row.title,
            amount=scenario_row.amount,
            policy_version=scenario_row.policy_version,
            due_at=scenario_row.due_at,
            done_at=scenario_row.done_at,
        )

    return Capture(
        id=row.id,
        user_id=row.user_id,
        raw_text=row.raw_text,
        status=row.status,
        idempotency_key=row.idempotency_key,
        request_hash=row.request_hash,
        processing_generation=row.processing_generation,
        category=row.category,
        route=row.route,
        urgency=row.urgency,
        confidence=row.confidence,
        policy_version=row.policy_version,
        question_version=row.question_version,
        processed_at=row.processed_at,
        clarification_text=row.clarification_text,
        created_at=row.created_at,
        updated_at=row.updated_at,
        scenario=scenario,
    )


def _to_capture_message(row: CaptureMessageModel) -> CaptureMessage:
    """ORM のメッセージの行を、ドメインの CaptureMessage に直す。

    Args:
        row: メッセージの行。

    Returns:
        api が thread に出す、メッセージの値。
    """

    return CaptureMessage(
        capture_id=row.capture_id,
        position=row.position,
        role=row.role,
        body=row.body,
        created_at=row.created_at,
    )


def _to_embedding(row: CaptureEmbeddingModel | None = None) -> Embedding | None:
    """ORM の embedding の行を、ドメインの Embedding に直す。

    Args:
        row: embedding の行。外部結合で行が無いときは None。

    Returns:
        Embedding。row が None なら None。
    """

    if row is None:
        return None
    return Embedding(
        vector=tuple(row.embedding),
        model=row.embedding_model,
        dimensions=row.embedding_dimensions,
        version=row.embedding_version,
    )


def _processing_outbox(
    *,
    outbox_id: UUID,
    user_id: UUID,
    capture_id: UUID,
    processing_generation: int,
    available_at: datetime | None = None,
) -> OutboxModel:
    """Capture の処理を予約する outbox の行を作る。

    記録を作るとき、再試行、止まった行の回復、聞き返しへの返信、上限での停止の 5 か所が、
    同じ種類の予約を足す。種類の値(aggregate と event)を 1 か所にまとめ、どれかだけが違う値で
    予約するのを防ぐ。session には足さない。呼び出し側が、ほかの行と一緒に add する。

    Args:
        outbox_id: 新しい outbox の id。
        user_id: 所有者。
        capture_id: 処理する Capture の id。
        processing_generation: 処理の世代。job は、この世代で動く。
        available_at: 配送を始める時刻。None なら DB の既定値(今)が入り、すぐに配送される。

    Returns:
        session に足す前の outbox の行。
    """

    return OutboxModel(
        id=outbox_id,
        user_id=user_id,
        aggregate_type=CAPTURE_AGGREGATE_TYPE,
        aggregate_id=capture_id,
        event_type=CAPTURE_PROCESSING_REQUESTED,
        processing_generation=processing_generation,
        available_at=available_at,
    )
