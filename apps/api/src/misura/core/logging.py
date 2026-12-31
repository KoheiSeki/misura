import logging
import sys
from functools import partial
from typing import Any, TextIO

import structlog
from structlog.types import EventDict, Processor

from misura.core.config import get_settings

_LEADING_KEYS = ["timestamp", "level", "event", "service", "environment", "release"]
_SECRET_KEYS = ["authorization", "cookie", "token", "password", "secret", "api_key"]


def configure_logging(*, service: str, stream: TextIO | None = None) -> None:
    """structlog と標準の logging を、同じ形の JSON(1 行 1 件)で、出力するように設定する。

    structlog のログも、標準の logging のログ(SQLAlchemy など)も、1 つの handler と
    `ProcessorFormatter` を通して、最終段で、伏せ字、camelCase、JSON にする。そのため、どちらから
    来ても、同じ形になる。`basicConfig` の `force=True` で、root の handler を入れ替えるので、
    2 回呼んでも、行は重ならない。プロセスの起動時に、最初に呼ぶ。

    Args:
        service: ログの `service` に入れる、プロセスの名前。`api` か `worker`。
        stream: 出力先。None なら、呼び出し時点の標準出力。

    Raises:
        ValidationError: 設定(`MISURA_*`)の読み込みに失敗したとき。起動の時点で分かる。
    """

    shared = _shared_processors(service)

    # structlogの設定
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    # 標準ログの設定
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            _redact_secrets,
            _camelize_keys,
            _order_keys,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(formatter)
    logging.basicConfig(handlers=[handler], level=logging.INFO, force=True)


def _shared_processors(service: str) -> list[Processor]:
    """structlog と標準の logging の、両方で使う前処理を並べる。

    structlog の logger から来た行と、標準の logging から来た行(uvicorn など)の、両方に、
    同じ項目を足すために、1 つのリストにする。JSON にする処理と、伏せ字、camelCase は、
    ここに入れない。前処理が終わった後の、出力の段階で行う。

    traceback に、変数の値は出さない(`show_locals=False`)。structlog の既定は出すので、記録の本文や
    API キーが、ログに残る。

    設定の値は、ログの 1 行ごとではなく、この関数が呼ばれたときに、1 回だけ読む。設定の読み込みの
    失敗が、ログを出す最中ではなく、起動のときに分かるようにするため。

    Args:
        service: ログの `service` に入れる、プロセスの名前。`api` か `worker`。

    Returns:
        前処理の並び。
    """

    setting = get_settings()
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.ExceptionRenderer(
            structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
        ),
        partial(
            _add_static_fields,
            service=service,
            environment=setting.environment,
            release=setting.release,
        ),
    ]


def _add_static_fields(
    _logger: Any,
    _method: str,
    event_dict: EventDict,
    *,
    service: str,
    environment: str,
    release: str,
) -> EventDict:
    """service などの、プロセスで変わらない項目を、1 行ごとに足す。"""

    event_dict["service"] = service
    event_dict["environment"] = environment
    event_dict["release"] = release
    return event_dict


def _redact_secrets(_logger: Any, _method: str, event_dict: EventDict) -> EventDict:
    """秘密を含みそうな項目の値を、`[redacted]` にする、最後の安全網。

    項目名に `_SECRET_KEYS` のどれかを含むものを対象にする。大文字小文字と、`-` と `_` の違いは
    無視する。値が dict のときは、中の項目も同じ規則で調べる。値の中身は見ない。キーが無害で、
    値に秘密が混ざる場合は、守れない。書く人の注意の代わりではない。

    `_camelize_keys` より前に置く。キーの名前が変わる前の、元の名前で判定するため。

    Args:
        _logger: structlog が渡す、元の logger。使わない。
        _method: 呼ばれたログのメソッド名。使わない。
        event_dict: 1 行分の項目。

    Returns:
        秘密の値を伏せた、新しい項目。
    """

    return _redact(event_dict)


def _redact(value: Any) -> Any:
    """値が dict なら、秘密のキーの値を伏せた新しい dict を返す。dict でなければ、そのまま返す。

    入れ子の dict は、自分自身を呼んで、同じ規則を深くまで当てる。元の dict は、書き換えない。
    list の中の dict は、調べない。

    Args:
        value: 項目の値。dict、文字列、数値など。

    Returns:
        dict なら、伏せた新しい dict。それ以外は、渡された値。
    """
    if isinstance(value, dict):
        return {k: "[redacted]" if _is_secret_key(k) else _redact(v) for k, v in value.items()}
    return value


def _is_secret_key(key: str) -> bool:
    """項目名が、秘密の語を含むかを返す。

    大文字小文字と、`-` と `_` の違いは無視する(`Set-Cookie` は `set_cookie` として調べる)。
    語の単位ではなく、部分文字列で調べるので、`input_tokens` のような、秘密でない項目も
    対象になる。

    Args:
        key: 項目名。

    Returns:
        `_SECRET_KEYS` のどれかを含めば True。
    """
    normalized = key.lower().replace("-", "_")
    return any(secret in normalized for secret in _SECRET_KEYS)


def _order_keys(_logger: Any, _method: str, event_dict: EventDict) -> EventDict:
    """共通の項目を、行の先頭に並べる。

    JSON の項目の順は、意味を持たない。ただ、人が、端末で読むときに、時刻、レベル、出来事の
    名前が先頭にあると追いやすい。`_camelize_keys` の後に置く(camelCase の名前で並べるため)。

    Args:
        _logger: structlog が渡す、元の logger。使わない。
        _method: 呼ばれたログのメソッド名。使わない。
        event_dict: 1 行分の項目。

    Returns:
        `_LEADING_KEYS` を先頭に、残りを元の順に並べた、新しい項目。
    """

    leading = {key: event_dict[key] for key in _LEADING_KEYS if key in event_dict}
    rest = {key: value for key, value in event_dict.items() if key not in leading}
    return {**leading, **rest}


def _camelize_keys(_logger: Any, _method: str, event_dict: EventDict) -> EventDict:
    """項目名を、snake_case から camelCase にする。

    呼び出し側の項目(`job_name` など)は、そのまま書き、出力の段階で、運用の文書(09)の名前
    (`jobName`)に揃える。最上位の項目だけが対象で、dict の中は変えない。

    Args:
        _logger: structlog が渡す、元の logger。使わない。
        _method: 呼ばれたログのメソッド名。使わない。
        event_dict: 1 行分の項目。

    Returns:
        項目名を直した、新しい項目。
    """

    camelize_dict = {}
    for key, value in event_dict.items():
        splitted_key = key.split("_")
        camelized_key = splitted_key[0] + "".join(word.capitalize() for word in splitted_key[1:])
        camelize_dict[camelized_key] = value
    return camelize_dict
