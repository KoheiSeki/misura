from misura.core.rate_limit import RateLimit

CAPTURE_CREATE = RateLimit(name="capture_create", windows=("10/minute", "200/hour"))
AI_RETRY = RateLimit(name="ai_retry", windows=("5/minute", "60/hour"))
SEARCH = RateLimit(name="search", windows=("30/minute", "600/hour"))
DEFAULT = RateLimit(name="default", windows=("120/minute",))
