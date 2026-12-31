from dataclasses import dataclass
from uuid import UUID

from misura.ai.review_summary import ReviewSummarizer, WeeklyReviewInput
from misura.modules.digests.content import (
    EMPTY_WEEK_SUMMARY,
    SUMMARY_FALLBACK_TEXT,
    build_weekly_content,
    normalize_summary,
)


@dataclass(frozen=True, slots=True)
class PreparedDigest:
    """ダイジェストの中身を作るための、DB の外へ持ち出す材料。

    `DigestService.prepare_report` が、transaction の中で読んで返す。commit のあとで、
    session の外から使うので、ORM のオブジェクトではなく、値だけの dataclass にする。
    LLM の要約を待つ間は DB 接続を持たないので、`DigestComposer` は、ここに無い値を
    読めない。

    `content` と `review` は、どちらか一方だけに値が入る。daily は LLM を使わないので、
    内容まで作って `content` に入れる。weekly は、要約の材料を `review` に入れ、内容は
    `DigestComposer` が組み立てる。

    Attributes:
        user_id: ダイジェストの持ち主。LLM の使用量を、この利用者の分として残すために使う。
        content: 作り終えた内容。daily のとき。weekly のときは None。
        review: 要約の材料(集計と完了の題)。weekly のとき。daily のときは None。
    """

    user_id: UUID
    content: dict[str, object] | None = None
    review: WeeklyReviewInput | None = None


@dataclass(frozen=True, slots=True)
class DigestCompletion:
    """組み立てが終わった、保存する値。`complete_generated_report` が、この値を保存する。

    集計と要約は、`content` の中に組み込み済みなので、別のフィールドにしない。

    Attributes:
        content: `jsonb` に保存できる、ダイジェストの内容。
        summary_model: 要約に使ったモデル名。LLM を呼ばなかったとき
            (daily、記録の無い週、AI の月の上限に達したとき)は None。
    """

    content: dict[str, object]
    summary_model: str | None


class DigestComposer:
    """準備した材料から、ダイジェストの中身を組み立てる。DB には触れない。

    LLM の要約が要るのは、記録のある週の weekly だけ。リポジトリも session も受け取らない
    ので、要約を待つ間に、DB 接続や行ロックを握らない。
    """

    def __init__(self, summarizer: ReviewSummarizer | None) -> None:
        """要約器を受け取る。

        Args:
            summarizer: weekly の要約器。None なら LLM を呼ばず、定型文を使う。AI の月の
                上限に達したとき、job が None を渡す。
        """

        self._summarizer = summarizer

    async def compose(self, prepared: PreparedDigest) -> DigestCompletion:
        """材料から保存する値を作る。要約が要るときだけ、LLM を 1 回呼ぶ。

        `content` があれば(daily)、そのまま返す。weekly で先週の記録が 1 件も無ければ、
        要約の材料が無いので、LLM を呼ばず、定型文(`EMPTY_WEEK_SUMMARY`)にする。要約器が
        無いときも、LLM を呼ばず、`SUMMARY_FALLBACK_TEXT` にする。集計は、いつもどおり載せる。
        それ以外は LLM を呼び、返った要約を `normalize_summary` に通す。空や長すぎるときは、
        再試行せず定型文になる。LLM が失敗したときは、例外をそのまま投げる。再試行と失敗の扱いは、
        呼び出し側(job)が決める。

        Args:
            prepared: `prepare_report` が返した材料。

        Returns:
            保存する内容と、要約に使ったモデル名。

        Raises:
            ReviewProviderError: LLM の一時的な障害のとき。
            ValueError: `content` と `review` の両方が None のとき。
        """

        if prepared.content is not None:
            return DigestCompletion(content=prepared.content, summary_model=None)

        review = prepared.review
        if review is None:
            raise ValueError("PreparedDigest needs either content or review")

        if review.stats.captured_count == 0:
            content = build_weekly_content(stats=review.stats, summary=EMPTY_WEEK_SUMMARY)
            return DigestCompletion(content=content, summary_model=None)

        if self._summarizer is None:
            content = build_weekly_content(stats=review.stats, summary=SUMMARY_FALLBACK_TEXT)
            return DigestCompletion(content=content, summary_model=None)

        summary = await self._summarizer.summarize_week(review)
        content = build_weekly_content(stats=review.stats, summary=normalize_summary(summary))
        return DigestCompletion(content=content, summary_model=self._summarizer.model_name)
