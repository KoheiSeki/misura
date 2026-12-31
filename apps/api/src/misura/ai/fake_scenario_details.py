from misura.ai.scenario_details import ScenarioDetails


class FakeScenarioDetailsExtractor:
    """API キーが無いときの代わり。何も読み取らない。

    日時や金額の読み取りを、ここに作り直さないため。ピックアップは、期限と金額が空になる。
    `should_ask` も False なので、聞き返しもしない。
    """

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        """何も読み取らず、空の値を返す。

        Returns:
            すべて既定値の値。
        """

        return ScenarioDetails()
