from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from uuid import UUID, uuid7

from misura.ai.review_summary import WeeklyReviewInput, WeeklyStats
from misura.core.timezone import local_day_start, utc_now
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.today import rank_today
from misura.modules.digests.composer import DigestCompletion, PreparedDigest
from misura.modules.digests.constants import (
    DIGEST_KIND_DAILY,
    DIGEST_KIND_WEEKLY,
    DIGEST_STATUS_PENDING,
)
from misura.modules.digests.content import (
    DAILY_CONTENT_VERSION,
    DAILY_ITEM_LIMIT,
    WEEKLY_CONTENT_VERSION,
    DigestItem,
    build_daily_content,
    count_deadlines,
)
from misura.modules.digests.errors import DigestReportNotFoundError, DigestReportNotRetryableError
from misura.modules.digests.repository import DigestRepository
from misura.modules.digests.schedule import daily_period_start, weekly_period_start
from misura.modules.digests.types import (
    ActiveUser,
    DigestReport,
    ListDigestReportsQuery,
)

_ACTIVE_USER_LIMIT = 1000
_ACTIVE_WINDOW_DAYS = 14

# 週次レビューの要約に渡す、完了したシナリオの題の上限。要約は 500 文字なので、
# これより多くの題を渡しても、要約は良くならず、プロンプトが長くなるだけ
_WEEKLY_DONE_TITLE_LIMIT = 20


class DigestService:
    """ダイジェストと週次レビューを、作る時刻の判定から中身の組み立てまで担当する。

    作る時刻の判定は `schedule.py`、中身の組み立ては `content.py` の純粋関数に任せ、
    この service は、repository から読んだ値を渡して、結果を保存する順序だけを持つ。
    優先度の計算は変えず、Today と同じ `rank_today` を使う。

    トランザクションは持たない。commit は呼び出し側(job の `session_scope`)が行う。
    """

    def __init__(
        self,
        digests: DigestRepository,
        captures: CaptureRepository,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """サービスが使う依存を受け取って保持する。

        Args:
            digests: ダイジェストの永続化。
            captures: Today の候補と、Capture の読み出し。
            clock: 現在時刻の取得元。作る時刻の判定と、順位付けの基準になる。
                テストで固定時刻を差し込めるよう、引数にしている。
        """

        self._digests = digests
        self._captures = captures
        self._clock = clock

    async def list_reports(self, query: ListDigestReportsQuery) -> list[DigestReport]:
        """所有者のダイジェストと週次レビューを、期間の日付の新しい順に返す。

        条件はそのまま repository に渡し、ここでは加工しない。値の範囲は router が
        検証済みで、所有者の条件は `query.user_id` で必ず付く。`pending` と `failed` の
        行も、そのまま返す。画面が、作っている途中と、失敗の表示を出すため。

        Args:
            query: 所有者、種類、期間の日付の下限、最大件数。

        Returns:
            新しい順の行。無ければ空のリスト。
        """

        return await self._digests.list_reports(
            query.user_id, kind=query.kind, from_date=query.from_date, limit=query.limit
        )

    async def schedule_due_reports(self) -> int:
        """今が作る時刻の利用者に、足りないダイジェストの行を作り、生成を予約する。

        cron が 15 分ごとに呼ぶ。直近 14 日以内に Capture がある利用者を読み、利用者ごとに、
        ユーザーの timezone で、daily と weekly が今作る時刻かを判定する。作る時刻なら、
        `claim_report` で `pending` の行と outbox を同じ transaction で足す。ユーザーごとの
        予定は持たない。実行のたびに、同じ判定を繰り返す。

        同じ期間の行が既にあれば、`claim_report` が何もしないので、cron を何度回しても、
        複数の worker が重なっても、行と outbox は 1 件のまま。止まっていた間の日は作らない。
        7 時を過ぎた、その日の分だけを作る。

        中身はここでは作らない。outbox を経由して `generate_digest_report_job` が作る。
        1 人の利用者の claim が例外になると、そこで止まる。残りは、次の 15 分後の cron が
        作り直す。

        Returns:
            この呼び出しで、新しく行を作った数。既にあって何もしなかった行は数えない。
        """

        now = self._clock()
        active_since = now - timedelta(days=_ACTIVE_WINDOW_DAYS)
        active_users = await self._digests.list_active_users(
            active_since=active_since, limit=_ACTIVE_USER_LIMIT
        )

        claimed_count = 0
        for user in active_users:
            daily_start = daily_period_start(now, timezone=user.timezone)
            if daily_start is not None:
                claimed_count += await self._claim(
                    user,
                    kind=DIGEST_KIND_DAILY,
                    period_start=daily_start,
                    content_version=DAILY_CONTENT_VERSION,
                )

            weekly_start = weekly_period_start(now, timezone=user.timezone)
            if weekly_start is not None:
                claimed_count += await self._claim(
                    user,
                    kind=DIGEST_KIND_WEEKLY,
                    period_start=weekly_start,
                    content_version=WEEKLY_CONTENT_VERSION,
                )

        return claimed_count

    async def prepare_report(self, report_id: UUID) -> PreparedDigest | None:
        """`pending` の行を読み、中身を作るための材料を返す。LLM は呼ばない。

        transaction の中で呼ぶ。commit のあとで、`DigestComposer` が session なしで
        材料から中身を組み立てるので、LLM の要約を待つ間、DB 接続を握らない。行は変えない
        ので、失敗しても戻す処理は要らず、行は `pending` のまま、job の再試行が最初からやり直す。

        行が無いか、`pending` でなければ None を返す。job は at-least-once で、同じ行に
        重複して届くことがあり、先に別の job が `ready` か `failed` にした行を、作り直さない
        ため。

        daily は LLM を使わず、決定論的に作るので、内容まで作って返す。weekly は、集計と
        完了の題を読み、要約の材料として返す。内容は、`DigestComposer` が組み立てる。

        Args:
            report_id: 中身を作る行の id。

        Returns:
            作るべき材料。行が無いか、`pending` でなければ None。

        Raises:
            Exception: 読み出しに失敗した。job の retry に任せる。
        """

        report = await self._digests.get_report(report_id)
        if report is None or report.status != DIGEST_STATUS_PENDING:
            return None

        if report.kind == DIGEST_KIND_DAILY:
            content = await self._build_daily_content(report)
            return PreparedDigest(user_id=report.user_id, content=content)
        elif report.kind == DIGEST_KIND_WEEKLY:
            review = await self._build_weekly_review(report)
            return PreparedDigest(user_id=report.user_id, review=review)
        raise ValueError(f"unknown digest kind: {report.kind}")

    async def complete_generated_report(
        self, report_id: UUID, completion: DigestCompletion
    ) -> bool:
        """組み立てた中身を保存し、`pending` の行を `ready` にする。

        transaction の中で呼ぶ。`complete_report` が、`pending` の行だけを更新するので、
        先に別の job が `ready` か `failed` にした行は書き換えず、False を返す。重複した job の
        あとから来た結果を捨てるためで、例外にはしない。

        Args:
            report_id: 保存する行の id。
            completion: `DigestComposer` が組み立てた、保存する値。

        Returns:
            保存できたら True。先に別の job が終えていて、保存しなかったら False。
        """

        return await self._digests.complete_report(
            report_id, content=completion.content, summary_model=completion.summary_model
        )

    async def retry_report(self, user_id: UUID, *, report_id: UUID) -> DigestReport:
        """failed の行を pending に戻し、中身の生成をもう一度予約する。

        画面の「もう一度作る」が使う。戻す判断は、repository の 1 回の条件つき更新に
        任せるので、retry が続けて届いても、生成の予約(outbox)は 1 件しか増えない。
        outbox の id は、ここで新しく発行する。

        戻せなかったときだけ、行を読み直して、理由を分ける。行が無いときと、別ユーザーの
        行のときは、どちらも `DigestReportNotFoundError` にする。他人の行が存在することを、
        応答から推測させないため。それ以外(pending か ready)は、`DigestReportNotRetryableError`
        にする。読み直しの前に、別の要求が戻していた場合も、pending なので 409 になる。

        Args:
            user_id: 検証済みの所有者。
            report_id: 戻す行の id。

        Returns:
            pending に戻した行。`content` と `error_code` は None。

        Raises:
            DigestReportNotFoundError: 行が無い、または別ユーザーの行。
            DigestReportNotRetryableError: 行が failed でない。
        """

        report = await self._digests.requeue_failed_report(
            user_id, report_id=report_id, outbox_id=uuid7()
        )
        if report is not None:
            return report

        current = await self._digests.get_report(report_id)
        if current is None or current.user_id != user_id:
            raise DigestReportNotFoundError(report_id)
        raise DigestReportNotRetryableError()

    async def _build_daily_content(self, report: DigestReport) -> dict[str, object]:
        """日次ダイジェストの中身を、Today の候補と昨日の完了数から組み立てる。

        候補は 1 回だけ読み、順位付けと期限の件数の両方に渡す。2 回読むと、間に状態が
        変わったとき、`items` と件数が食い違うため。現在時刻も 1 回だけ読む。

        Args:
            report: 中身を作る行。所有者、timezone、期間の日付を使う。

        Returns:
            `build_daily_content` が作る、`jsonb` に保存できる辞書。
        """

        now = self._clock()
        candidates = await self._captures.list_open_scenario_candidates(report.user_id)
        ranked_ids = rank_today(
            candidates, now=now, timezone=report.timezone, limit=DAILY_ITEM_LIMIT
        )
        items = await self._load_items(report.user_id, ranked_ids)
        deadline_counts = count_deadlines(candidates, now=now, timezone=report.timezone)

        # 昨日は、now ではなく行の期間の日付の前日。作るのが遅れても、その日の前日を数える
        yesterday = report.period_start - timedelta(days=1)
        done_yesterday_count = await self._digests.count_done_between(
            report.user_id,
            start=local_day_start(yesterday, timezone=report.timezone),
            end=local_day_start(report.period_start, timezone=report.timezone),
        )
        return build_daily_content(
            items=items,
            deadline_counts=deadline_counts,
            done_yesterday_count=done_yesterday_count,
        )

    async def _build_weekly_review(self, report: DigestReport) -> WeeklyReviewInput:
        """週次レビューの要約の材料を、先週の集計と完了の題から作る。

        先週は、行の期間の日付(月曜)の 0 時から、翌週の月曜の 0 時までで、行に記録した
        timezone で決める。暦日から求めるので、夏時間の週は 167 時間や 169 時間になる。
        記録の数、完了の数、完了の題は、この範囲で読む。未完了と期限超過の数は、今の
        時点の候補から数える。先週の終わりの時点の状態は、記録が無く求められないため。

        ここでは LLM を呼ばず、内容も作らない。先週に Capture が 1 件も無い週の扱いと、
        要約の呼び出しは、`DigestComposer` が行う。本文の項目は材料に入れず、集計と完了の
        題だけにする。

        Args:
            report: 中身を作る行。所有者、timezone、期間の日付を使う。

        Returns:
            要約の材料(集計と完了の題)。
        """

        week_start = local_day_start(report.period_start, timezone=report.timezone)
        week_end = local_day_start(
            report.period_start + timedelta(days=7), timezone=report.timezone
        )
        captured_count = await self._digests.count_captured_between(
            report.user_id, start=week_start, end=week_end
        )
        done_count = await self._digests.count_done_between(
            report.user_id, start=week_start, end=week_end
        )
        candidates = await self._captures.list_open_scenario_candidates(report.user_id)
        overdue_count = count_deadlines(
            candidates, now=self._clock(), timezone=report.timezone
        ).overdue_count
        done_titles = await self._digests.list_done_titles_between(
            report.user_id, start=week_start, end=week_end, limit=_WEEKLY_DONE_TITLE_LIMIT
        )
        stats = WeeklyStats(
            captured_count=captured_count,
            done_count=done_count,
            open_count=len(candidates),
            overdue_count=overdue_count,
        )
        return WeeklyReviewInput(stats=stats, done_titles=done_titles)

    async def _load_items(self, user_id: UUID, ranked_ids: Sequence[UUID]) -> list[DigestItem]:
        """順位付けで選んだ id から、ダイジェストの行(題と期限)を順位どおりに作る。

        `list_captures_by_ids` は順序を保証しないので、`ranked_ids` の順に並べ直す。
        順位付けのあとに削除された Capture と、シナリオが無い Capture は、黙って外す。

        Args:
            user_id: 所有者。
            ranked_ids: 優先度の高い順の Capture の id。空なら DB を読まない。

        Returns:
            順位どおりの DigestItem。外した分だけ、`ranked_ids` より短くなることがある。
        """

        if not ranked_ids:
            return []

        captures = await self._captures.list_captures_by_ids(user_id, capture_ids=ranked_ids)
        by_id = {capture.id: capture for capture in captures}
        items: list[DigestItem] = []
        for capture_id in ranked_ids:
            capture = by_id.get(capture_id)
            if capture is None or capture.scenario is None:
                continue
            items.append(
                DigestItem(
                    capture_id=capture.id,
                    title=capture.scenario.title,
                    due_at=capture.scenario.due_at,
                )
            )
        return items

    async def _claim(
        self, user: ActiveUser, *, kind: str, period_start: date, content_version: str
    ) -> bool:
        """利用者の 1 つの期間について、`pending` の行と outbox の予約を試みる。

        daily と weekly の違いは、種類と期間と内容の版だけなので、呼び出しをここにまとめる。
        行の id と outbox の id は、呼ぶたびに別の `uuid7` を新しく発行する。行が既にあって
        入らなかったときは、この id は使われずに捨てられる。timezone は、利用者のプロフィールの
        値をそのまま記録する。

        Args:
            user: 対象の利用者。id と timezone を使う。
            kind: daily か weekly。
            period_start: ユーザーの暦日。daily はその日、weekly は週の月曜。
            content_version: 中身の形の版。

        Returns:
            行を新しく作ったら True。既にあって何もしなかったら False。
        """

        return await self._digests.claim_report(
            report_id=uuid7(),
            user_id=user.user_id,
            kind=kind,
            period_start=period_start,
            timezone=user.timezone,
            content_version=content_version,
            outbox_id=uuid7(),
        )
