from misura.ai.metrics import record_llm_call
from misura.ai.scenario_details import ScenarioDetails


class FakeScenarioDetailsExtractor:
    """API キーが無いときの代わり。何も読み取らない。

    日時や金額の読み取りを、ここに作り直さないため。ピックアップは、期限と金額が空になる。
    `should_ask` も False なので、聞き返しもしない。
    """

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        """呼び出しを数えて、空の値を返す。

        ほかの fake と同じく、AI を呼んだ回数をテストで確かめられるように、数える。

        Returns:
            すべて既定値の値。
        """

        record_llm_call()
        return ScenarioDetails()
