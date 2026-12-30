"""予定の日時と支出の金額の読み取りを、評価データで測る。

基準は `docs/architecture/49-guide-scenario-dates-and-amounts.md` の 7。本番と同じ関数で文を作り、
読み取った値を期限に直してから、正解と比べる。聞き返すかどうかも、別に比べる。

本物の AI を呼ぶので、費用がかかる。`details` は、件数 x 回数だけ OpenAI を呼ぶ。`replies` は、
聞き返しに返信したあとの分類を見るもので、6 通り x 回数だけ Jev を呼ぶ。設定(`.env.local`)を
読むため、`apps/api` で実行する。

    cd apps/api
    uv run python ../../scripts/evaluate_scenario_details.py details --repeat 3
    uv run python ../../scripts/evaluate_scenario_details.py replies --repeat 3

キーを空にすると fake に切り替わり、AI を呼ばずに、スクリプトが動くことだけを確かめられる。

    MISURA_OPEN_AI_API_KEY= uv run python ../../scripts/evaluate_scenario_details.py details
"""

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from misura.ai.classification import CAPTURE_QUESTION_VERSION
from misura.ai.factory import (
    build_capture_classifier,
    build_scenario_details_extractor,
)
from misura.ai.scenario_details import ScenarioDetailsProviderError
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
    CAPTURE_ROUTE_EXPENSE,
    CAPTURE_ROUTE_REMINDER,
)
from misura.modules.captures.conversation import (
    ConversationTurn,
    build_conversation_text,
    build_scenario_details_text,
)
from misura.modules.captures.policies import (
    SCENARIO_DETAILS_QUESTIONS,
    decide_capture_route,
    normalize_classification,
    propose_capture_scenario,
)

DATASET = (
    Path(__file__).resolve().parents[1]
    / "docs/ai/evals/capture-scenario-details-v1.jsonl"
)
TIMEZONE = "Asia/Tokyo"
WRITTEN_AT = datetime.fromisoformat("2026-11-10T15:00:00+09:00")

# 本文、聞いた種類、返信、返信のあとに期待する route
REPLY_CASES = [
    ("歯医者", CAPTURE_ROUTE_REMINDER, "金曜の10時です", "reminder"),
    ("歯医者", CAPTURE_ROUTE_REMINDER, "未定", "reminder"),
    ("上司と面談", CAPTURE_ROUTE_REMINDER, "まだ決まっていません", "reminder"),
    ("昨日のランチ 高かった", CAPTURE_ROUTE_EXPENSE, "1350円", "expense"),
    ("昨日のランチ 高かった", CAPTURE_ROUTE_EXPENSE, "メモ", "note"),
    ("昨日のランチ 高かった", CAPTURE_ROUTE_EXPENSE, "覚えていない", "expense"),
]


async def evaluate_details(repeat: int) -> None:
    """評価データの全件を読み取らせ、値と聞き返しの正解数を出す。

    呼び出しの失敗は、間違いと分けて数える。混ぜると、通信の問題が正解率に見えるため。

    Args:
        repeat: 1 件を何回読み取らせるか。答えが揺れるかを見るため。
    """

    extractor = build_scenario_details_extractor()
    print(f"extractor: {type(extractor).__name__}")
    rows = [json.loads(line) for line in DATASET.read_text().splitlines()]
    answered = value_correct = ask_correct = failed = 0
    for row in rows:
        created_at = datetime.fromisoformat(row["writtenAt"])
        turns = [_turn(turn) for turn in row["turns"]]
        text = build_scenario_details_text(
            row["rawText"], turns, created_at=created_at, timezone=TIMEZONE
        )
        for _ in range(repeat):
            try:
                details = await extractor.extract(text, category=row["category"])
            except ScenarioDetailsProviderError as error:
                failed += 1
                print(f"FAILED {row['caseId']} {type(error.__cause__).__name__}")
                continue
            scenario = propose_capture_scenario(
                route=row["category"],
                raw_text=row["rawText"],
                details=details,
                written_at=created_at,
                timezone=TIMEZONE,
            )
            assert scenario is not None
            if row["category"] == CAPTURE_ROUTE_REMINDER:
                raw_due_at = row["expectedDueAt"]
                expected = datetime.fromisoformat(raw_due_at) if raw_due_at else None
                actual = scenario.due_at
            else:
                expected, actual = row["expectedAmount"], scenario.amount
            answered += 1
            value_ok = actual == expected
            ask_ok = details.should_ask == row["expectedShouldAsk"]
            value_correct += value_ok
            ask_correct += ask_ok
            if not (value_ok and ask_ok):
                print(
                    f"WRONG {row['caseId']} {row['rawText']} "
                    f"expected={expected} ask={row['expectedShouldAsk']} "
                    f"date={details.due_date} time={details.due_time} "
                    f"amount={details.amount} ask={details.should_ask}"
                )
    print(f"value: {value_correct}/{answered}")
    print(f"ask: {ask_correct}/{answered}")
    print(f"provider errors: {failed}")


async def evaluate_replies(repeat: int) -> None:
    """決まった文の聞き返しに返信したあと、route が期待どおりになるかを出す。

    Args:
        repeat: 1 通りを何回分類させるか。
    """

    classifier = build_capture_classifier()
    print(f"classifier: {type(classifier).__name__}")
    correct = 0
    for raw_text, asked, reply, expected in REPLY_CASES:
        turns = [
            ConversationTurn(
                role=CAPTURE_MESSAGE_ROLE_ASSISTANT,
                body=SCENARIO_DETAILS_QUESTIONS[asked],
                created_at=WRITTEN_AT,
            ),
            ConversationTurn(
                role=CAPTURE_MESSAGE_ROLE_USER, body=reply, created_at=WRITTEN_AT
            ),
        ]
        text = build_conversation_text(raw_text, turns)
        for _ in range(repeat):
            result = normalize_classification(
                await classifier.classify_capture(
                    text, question_version=CAPTURE_QUESTION_VERSION
                )
            )
            route = decide_capture_route(
                category=result.category, confidence=result.confidence
            )
            correct += route == expected
            print(
                f"{'OK' if route == expected else 'WRONG'} {raw_text} / {reply} "
                f"expected={expected} route={route} "
                f"category={result.category} confidence={result.confidence}"
            )
    print(f"route: {correct}/{len(REPLY_CASES) * repeat}")


def _turn(turn: dict[str, Any]) -> ConversationTurn:
    return ConversationTurn(
        role=turn["role"],
        body=turn["body"],
        created_at=datetime.fromisoformat(turn["createdAt"]),
    )


def main() -> None:
    """引数を読み、評価を実行する。"""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["details", "replies"], help="評価する対象")
    parser.add_argument("--repeat", type=int, default=1, help="1 件を何回流すか")
    args = parser.parse_args()
    run = evaluate_details if args.target == "details" else evaluate_replies
    asyncio.run(run(args.repeat))


if __name__ == "__main__":
    main()
