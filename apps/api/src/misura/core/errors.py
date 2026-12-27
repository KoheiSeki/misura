from starlette.status import (
    HTTP_401_UNAUTHORIZED,
    HTTP_429_TOO_MANY_REQUESTS,
    HTTP_500_INTERNAL_SERVER_ERROR,
)


class ApplicationError(Exception):
    problem_type = "internal-error"
    title = "Internal server error"
    status = HTTP_500_INTERNAL_SERVER_ERROR
    detail = "An unexpected error occurred."


class AuthenticationError(ApplicationError):
    problem_type = "unauthorized"
    title = "Unauthorized"
    status = HTTP_401_UNAUTHORIZED
    detail = "Authentication is required."


class RateLimitExceededError(ApplicationError):
    """利用者ごとの回数の上限を超えた。応答は 429 で、`Retry-After` に待ち秒数を付ける。

    待ち秒数は、ヘッダーだけに載せ、本文の `detail` には入れない。同じ値が 2 か所に
    あると、食い違うおそれがあるため。

    Attributes:
        retry_after_seconds: もう一度送ってよいまでの秒数。1 以上の整数。
    """

    problem_type = "rate-limited"
    title = "Too many requests"
    status = HTTP_429_TOO_MANY_REQUESTS
    detail = "Too many requests. Try again after the time given in the Retry-After header."
    retry_after_seconds: int

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__()
