from uuid import UUID, uuid7

import structlog

from misura.ai.usage import AiCall
from misura.db import session_scope
from misura.modules.usage.models import AiUsageEventModel

logger = structlog.get_logger(__name__)


class DbAiCallRecorder:
    """AI の呼び出しを、`app.ai_usage_events` に 1 行ずつ保存する `AiCallRecorder` の実装。

    呼び出しごとに、専用の短い transaction を開いて書く。処理の transaction に混ぜると、処理が
    失敗したときに一緒に取り消され、AI を使った記録が消えるため。
    """

    def __init__(
        self,
        user_id: UUID,
        *,
        capture_id: UUID | None = None,
        processing_generation: int | None = None,
    ) -> None:
        """記録に付ける、呼び出しの持ち主を受け取る。

        Args:
            user_id: AI を使った利用者。session の RLS も、この利用者で設定する。
            capture_id: 処理中の Capture。検索と振り返りでは None。
            processing_generation: Capture の処理の世代。`capture_id` が None なら None。
        """

        self._user_id = user_id
        self._capture_id = capture_id
        self._processing_generation = processing_generation

    async def record(self, call: AiCall) -> None:
        """呼び出し 1 回を保存する。

        保存に失敗しても例外を出さず、`ai_usage_not_recorded` をログに残す。使用量を残せない
        ことを理由に、利用者の記録や検索を失敗させないため。処理の途中で Capture が削除された
        ときも、外部キーの違反で、ここに来る。

        Args:
            call: 終わった呼び出し。
        """

        try:
            async with session_scope(user_id=self._user_id) as session:
                session.add(
                    AiUsageEventModel(
                        id=uuid7(),
                        user_id=self._user_id,
                        capture_id=self._capture_id,
                        processing_generation=self._processing_generation,
                        operation=call.operation,
                        model=call.model,
                        outcome=call.outcome,
                        input_tokens=call.input_tokens,
                        output_tokens=call.output_tokens,
                    )
                )
        except Exception as error:
            logger.warning(
                "ai_usage_not_recorded",
                operation=call.operation,
                outcome=call.outcome,
                error_type=type(error).__name__,
                exc_info=True,
            )
