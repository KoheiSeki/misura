from datetime import date

from misura.core.models import ApiModel


class MonthlyUsageResponse(ApiModel):
    """今月、AI を呼んだ回数と、その上限。

    periodStart は、数え始めの日(今月の 1 日)で、利用者の timezone での暦日。limit は、
    1 か月の上限の回数で、全員同じ値。

    totalCount は今月の合計で、limit を超えることがある。内訳は、captureCount が記録の整理
    (分類、聞き返し、日時と金額の読み取り、検索用の準備)、digestCount が振り返りの要約、
    searchCount が検索。3 つを足すと totalCount になる。失敗した呼び出しも数える。
    """

    period_start: date
    limit: int
    total_count: int
    capture_count: int
    digest_count: int
    search_count: int
