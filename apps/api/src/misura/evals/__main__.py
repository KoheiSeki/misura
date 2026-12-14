"""評価の CLI。`python -m misura.evals` で動かす。

評価データを本番と同じ経路で分類器に通し、指標を Markdown と JSON のレポートに書く。
分類器を呼ぶ前に、引数、評価データ、キー、git の状態をすべて確かめる。モデルの呼び出しは
費用と時間がかかるため、呼んだ後で失敗するとそれが無駄になる。

メッセージは stderr に、書いたレポートのパスは stdout に出す。パスだけを別のコマンドに
渡せるようにするため。
"""

import argparse
import asyncio
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from misura.ai.classification import CAPTURE_QUESTION_VERSION, CaptureClassifier
from misura.ai.embedding import CAPTURE_EMBED_DIMENSIONS, TextEmbedder
from misura.ai.fake_classifier import FakeCaptureClassifier
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.jev_classifier import JEV_MODEL, JevCaptureClassifier
from misura.ai.llm_classifier import (
    CAPTURE_LLM_CLASSIFY_PROMPT_VERSION,
    LlmCaptureClassifier,
    SdkClassificationClient,
)
from misura.ai.provider_embedder import ProviderTextEmbedder
from misura.core.config import get_settings
from misura.evals.classification import run_classification
from misura.evals.constants import (
    CLASSIFICATION_DATASET,
    DEFAULT_KEYWORD_WEIGHT,
    DEFAULT_RRF_K,
    REPO_ROOT,
    REPORTS_DIR,
    SEARCH_CORPUS,
    SEARCH_QUERIES,
)
from misura.evals.datasets import (
    ClassificationCase,
    DatasetError,
    LoadedDataset,
    SearchDocumentCase,
    SearchQueryCase,
    load_classification_cases,
    load_search_dataset,
)
from misura.evals.keyword_methods import (
    KEYWORD_METHODS,
    SudachiUnavailableError,
    build_keyword_ranker_factory,
    require_sudachi,
)
from misura.evals.report import (
    RunMetadata,
    base_url_host,
    dataset_ref,
    git_state,
    validate_label,
    write_classification_report,
    write_search_report,
)
from misura.evals.search import run_search

# 終了コード。2 は argparse が引数の形の誤りで返す値に揃え、「実行する前の誤り」を
# 1 つの値にまとめる。130 は 128 + SIGINT (2) で、shell が Ctrl-C の中断に使う慣習の値
_EXIT_OK = 0
_EXIT_USAGE = 2
_EXIT_INTERRUPTED = 130

_CLASSIFIER_FAKE = "fake"
_CLASSIFIER_JEV = "jev"
_CLASSIFIER_LLM = "llm"
_CLASSIFIERS = (_CLASSIFIER_FAKE, _CLASSIFIER_JEV, _CLASSIFIER_LLM)

# --concurrency の既定値。手元のサーバー(--base-url を指定したとき)は、並べて呼んでも
# 速くならず、メモリを使うだけなので 1 にする
_DEFAULT_CONCURRENCY = 4
_LOCAL_SERVER_CONCURRENCY = 1

_SUITE_CLASSIFICATION = "classification"
_SUITE_SEARCH = "search"

_EMBEDDER_FAKE = "fake"
_EMBEDDER_PROVIDER = "provider"
_EMBEDDERS = (_EMBEDDER_FAKE, _EMBEDDER_PROVIDER)


@dataclass(frozen=True, slots=True)
class _CallConditions:
    """分類器の呼び出しの条件。分類器によって変わる、metadata の項目をまとめたもの。

    4 つを tuple で返すと、同じ `str | None` の項目を取り違えても気づけない。名前を
    付けて、`RunMetadata` の同じ名前の項目に、そのまま渡せるようにする。

    Attributes:
        model: モデル名。モデルを選ばない実装 (fake) なら None。
        base_url_host: 呼んだ API の host と port。API を指定しない実装なら None。
        prompt_version: prompt か question の版。版を持たない実装なら None。
        temperature: 生成の temperature。指定しない実装なら None。
    """

    model: str | None
    base_url_host: str | None
    prompt_version: str | None
    temperature: float | None


def main(argv: Sequence[str] | None = None) -> int:
    """評価の CLI を動かし、終了コードを返す。

    引数を読み、評価の種類(subcommand)に応じて、分類か検索の評価に振り分ける。
    終了コードの意味は、どの評価でも同じにする。0 は完了、2 は実行する前の誤り、
    130 は中断。

    Args:
        argv: コマンドラインの引数。None なら `sys.argv[1:]` を使う。テストから
            引数を渡せるようにするため。

    Returns:
        終了コード。0 は完了、2 は実行する前の誤り、130 は中断。
    """

    args = _build_parser().parse_args(argv)
    if args.suite == _SUITE_CLASSIFICATION:
        return _run_classification(args)
    if args.suite == _SUITE_SEARCH:
        return _run_search(args)
    raise ValueError(f"unknown suite: {args.suite!r}")


def _run_classification(args: argparse.Namespace) -> int:
    """分類の評価を動かし、終了コードを返す。

    分類器を呼ぶ前に、評価データ、label、キー、git の状態をすべて確かめる。呼び出した
    後で誤りに気づくと、モデルの呼び出しの費用と時間が無駄になるため。どれかが不正なら、
    理由を stderr に出して 2 を返す。

    Ctrl-C で止めたときは、途中までの結果をレポートにせず、130 を返す。一部のケース
    だけで計算した指標が、全体の結果のように残るのを避けるため。

    Args:
        args: `classification` の subcommand として読んだ引数。

    Returns:
        終了コード。0 は完了、2 は実行する前の誤り、130 は中断。
    """

    if (reason := _invalid_argument(args)) is not None:
        return _fail(reason)

    try:
        dataset = _load_cases(args.dataset, args.max_cases)
    except (DatasetError, FileNotFoundError) as error:
        return _fail(str(error))

    if (reason := _missing_setting(args)) is not None:
        return _fail(reason)

    started_at = datetime.now().astimezone()
    try:
        metadata = _build_metadata(args, dataset, started_at=started_at)
    except (RuntimeError, FileNotFoundError, ValueError) as error:
        return _fail(str(error))

    classifier = _build_classifier(args)

    calls = len(dataset.cases) * args.repeats
    print(
        f"classifying {len(dataset.cases)} cases x {args.repeats} = {calls} calls", file=sys.stderr
    )

    try:
        result = asyncio.run(
            run_classification(
                dataset.cases, classifier, repeats=args.repeats, concurrency=_concurrency(args)
            )
        )
    except KeyboardInterrupt:
        print("interrupted; no report was written", file=sys.stderr)
        return _EXIT_INTERRUPTED

    md_path, json_path = write_classification_report(
        metadata=metadata,
        metrics=result.metrics,
        cases=[asdict(prediction) for prediction in result.predictions],
        reports_dir=args.reports_dir,
    )
    print(md_path)
    print(json_path)
    return _EXIT_OK


def _run_search(args: argparse.Namespace) -> int:
    """検索の評価を動かし、終了コードを返す。

    embedding を作る前に、引数、評価データ、キー、git の状態をすべて確かめる。embedding の
    API は、文書の件数と質問の件数だけ呼ぶ。呼び出した後で誤りに気づくと、その費用と
    時間が無駄になるため。どれかが不正なら、理由を stderr に出して 2 を返す。

    評価の本体は `run_search` (`evals/search.py`) で、この関数は、引数から embedder と
    metadata を作り、結果をレポートに書くだけ。

    Ctrl-C で止めたときは、途中までの結果をレポートにせず、130 を返す。一部の質問
    だけで計算した指標が、全体の結果のように残るのを避けるため。

    Args:
        args: `search` の subcommand として読んだ引数。

    Returns:
        終了コード。0 は完了、2 は実行する前の誤り、130 は中断。
    """

    if (reason := _invalid_search_argument(args)) is not None:
        return _fail(reason)

    if (reason := _missing_keyword_method_requirement(args)) is not None:
        return _fail(reason)

    try:
        corpus, queries = load_search_dataset(args.corpus, args.queries)
    except (DatasetError, FileNotFoundError) as error:
        return _fail(str(error))

    if (reason := _missing_search_setting(args)) is not None:
        return _fail(reason)

    started_at = datetime.now().astimezone()
    try:
        metadata = _build_search_metadata(args, corpus, queries, started_at=started_at)
    except (RuntimeError, FileNotFoundError, ValueError) as error:
        return _fail(str(error))

    embedder = _build_embedder(args)
    keyword_ranker_factory = build_keyword_ranker_factory(
        args.keyword_method, database_url=get_settings().database_url
    )

    try:
        result = asyncio.run(
            run_search(
                corpus.cases,
                queries.cases,
                embedder=embedder,
                rrf_k=args.rrf_k,
                keyword_weight=args.keyword_weight,
                keyword_ranker_factory=keyword_ranker_factory,
            )
        )
    except KeyboardInterrupt:
        print("interrupted; no report was written", file=sys.stderr)
        return _EXIT_INTERRUPTED

    md_path, json_path = write_search_report(
        metadata=metadata,
        metrics=result.metrics,
        cases=[asdict(r) for r in result.results],
        reports_dir=args.reports_dir,
    )
    print(md_path)
    print(json_path)
    return _EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    """評価の CLI の引数の読み方を決めた parser を作る。

    評価の種類(classification と search)を subcommand にする。引数は、種類ごとの
    `_add_*_parser` が登録する。

    Returns:
        引数の parser。
    """

    parser = argparse.ArgumentParser(
        prog="python -m misura.evals",
        description="Evaluate Misura's AI features against versioned datasets.",
    )
    suites = parser.add_subparsers(dest="suite", required=True)
    _add_classification_parser(suites)
    _add_search_parser(suites)
    return parser


def _add_classification_parser(
    suites: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """分類の評価の subcommand と、その引数を登録する。

    --label には既定値を付けない。既定は --classifier の名前で、2 つを読んだ後でないと
    決められないため、`_label` で決める。--concurrency も同じ理由で既定値を付けず、
    `_concurrency` で決める。--dataset と --reports-dir の既定は、リポジトリの中の
    評価データとレポートの置き場所。

    引数の誤り (必須の引数が無い、--classifier の値が違う、数が読めない) は、
    parser が使い方を stderr に出して、終了コード 2 で止める。範囲の誤りは、parser
    ではなく `_invalid_argument` が確かめる。

    Args:
        suites: `_build_parser` が作った、subcommand の入れ物。
    """

    classification = suites.add_parser(
        _SUITE_CLASSIFICATION,
        help="evaluate the capture classifier",
    )
    classification.add_argument(
        "--classifier",
        choices=_CLASSIFIERS,
        required=True,
        help="the classifier to evaluate",
    )
    classification.add_argument(
        "--base-url",
        help="the API base URL for --classifier llm, e.g. http://localhost:8080/v1",
    )
    classification.add_argument(
        "--model",
        help="the model name for --classifier llm",
    )
    classification.add_argument(
        "--label",
        help="the run name used in the report file name (default: the classifier name)",
    )
    classification.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="how many times to classify each case; 2 or more adds the mean and spread",
    )
    classification.add_argument(
        "--max-cases",
        type=int,
        help="evaluate only the first N cases, for a quick check",
    )
    classification.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="how many classifier calls to run at once (default: 1 with --base-url, else 4)",
    )
    classification.add_argument(
        "--dataset",
        type=Path,
        default=CLASSIFICATION_DATASET,
        help="the classification dataset (JSONL)",
    )
    classification.add_argument(
        "--reports-dir",
        type=Path,
        default=REPORTS_DIR,
        help="where to write the reports",
    )


def _add_search_parser(suites: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """検索の評価の subcommand と、その引数を登録する。

    --dimensions と --label には既定値を付けない。--dimensions は provider だけが使う
    ので、既定の 8 を付けると、fake に付けた誤りと、付けなかったことを区別できない。
    --label の既定は --embedder と次元数から決まり、2 つを読んだ後でないと決められない
    ため、`_label` で決める。--corpus、--queries、--reports-dir の既定は、リポジトリの
    中の評価データとレポートの置き場所。

    引数の誤り (必須の引数が無い、--embedder の値が違う、数が読めない) は、parser が
    使い方を stderr に出して、終了コード 2 で止める。範囲の誤り (--dimensions が 1 未満、
    fake に --dimensions) は、parser ではなく `_invalid_search_argument` が確かめる。

    Args:
        suites: `_build_parser` が作った、subcommand の入れ物。
    """

    search = suites.add_parser(
        _SUITE_SEARCH,
        help="compare keyword, semantic and hybrid search",
    )
    search.add_argument(
        "--embedder",
        choices=_EMBEDDERS,
        required=True,
        help="the embedder to evaluate",
    )
    search.add_argument(
        "--dimensions",
        type=int,
        help=(
            "the embedding dimensions for --embedder provider "
            f"(default: {CAPTURE_EMBED_DIMENSIONS}, the production value)"
        ),
    )
    search.add_argument(
        "--rrf-k",
        type=int,
        default=DEFAULT_RRF_K,
        help=f"the RRF constant of the hybrid search (default: {DEFAULT_RRF_K})",
    )
    search.add_argument(
        "--keyword-weight",
        type=float,
        default=DEFAULT_KEYWORD_WEIGHT,
        help=(
            "the weight of the keyword ranking in the hybrid search; "
            f"the semantic ranking always has 1 (default: {DEFAULT_KEYWORD_WEIGHT})"
        ),
    )
    search.add_argument(
        "--label",
        help=(
            "the run name used in the report file name "
            "(default: <embedder>-<dimensions>d, followed by -k<N> and -w<X> "
            "when --rrf-k or --keyword-weight differ from the defaults)"
        ),
    )
    search.add_argument(
        "--corpus",
        type=Path,
        default=SEARCH_CORPUS,
        help="the search corpus (JSONL)",
    )
    search.add_argument(
        "--queries",
        type=Path,
        default=SEARCH_QUERIES,
        help="the search queries (JSONL)",
    )
    search.add_argument(
        "--reports-dir",
        type=Path,
        default=REPORTS_DIR,
        help="where to write the reports",
    )
    search.add_argument(
        "--keyword-method",
        choices=KEYWORD_METHODS,
        default="tfidf",
        help="how to rank keyword matches: tfidf (current), pgroonga, or sudachi",
    )


def _fail(message: str) -> int:
    """実行する前の誤りを stderr に出し、終了コード 2 を返す。

    引数、評価データ、キー、git の状態の誤りを、同じ出し方と同じ終了コードにまとめる。
    main で `return _fail(reason)` と 1 行で止められるようにするため。

    stdout には出さない。stdout はレポートのパスだけにして、他のコマンドに渡せるように
    するため。先頭に `error:` を付けるのは、argparse が引数の誤りに付ける形と揃えるため。

    Args:
        message: 止めた理由。どの引数やファイルが原因かが分かる文にする。

    Returns:
        終了コード 2。
    """

    print(f"error: {message}", file=sys.stderr)
    return _EXIT_USAGE


def _invalid_argument(args: argparse.Namespace) -> str | None:
    """引数の値が使えなければ、その理由を返す。使えるなら None。

    parser は数として読めるかまでしか確かめないので、範囲はここで確かめる。
    --repeats が 0 だと評価が 1 回も流れず、--concurrency が 0 だと、分類器を
    呼ぶ順番が永遠に回ってこないため。

    label は、ファイル名を決める report_paths より前に確かめる。
    """

    if args.repeats < 1:
        return "--repeats must be 1 or more"
    if args.concurrency is not None and args.concurrency < 1:
        return "--concurrency must be 1 or more"
    if args.max_cases is not None and args.max_cases < 1:
        return "--max-cases must be 1 or more"
    if args.classifier == _CLASSIFIER_LLM and args.base_url is not None and not args.model:
        return (
            "--model is required with --base-url; "
            "MISURA_OPEN_AI_MODEL names the default API's model, not this server's"
        )

    try:
        validate_label(_label(args))
    except ValueError as error:
        return str(error)
    return None


def _invalid_search_argument(args: argparse.Namespace) -> str | None:
    """検索の引数の値が使えなければ、その理由を返す。使えるなら None。

    parser は数として読めるかまでしか確かめないので、範囲と、引数どうしの組み合わせは
    ここで確かめる。fake の次元数は固定なので、--dimensions を付けると、label が実際の
    次元数と食い違う。黙って無視せず、誤りにする。--dimensions が 0 以下だと、API が
    使えない次元を返し、embedding の呼び出しの費用だけがかかる。

    label は、ファイル名を決める report_paths より前に確かめる。
    """

    if args.embedder == _EMBEDDER_FAKE and args.dimensions is not None:
        return (
            f"--dimensions cannot be used with --embedder {_EMBEDDER_FAKE}; "
            f"it always uses {CAPTURE_EMBED_DIMENSIONS} dimensions"
        )
    if args.dimensions is not None and args.dimensions < 1:
        return "--dimensions must be 1 or more"
    if args.rrf_k < 1:
        return "--rrf-k must be 1 or more"
    if not math.isfinite(args.keyword_weight) or args.keyword_weight < 0:
        return "--keyword-weight must be a finite number, 0 or more"

    try:
        validate_label(_search_label(args))
    except ValueError as error:
        return str(error)
    return None


def _missing_keyword_method_requirement(args: argparse.Namespace) -> str | None:
    """--keyword-method に要る道具や設定が環境に無ければ、その理由を返す。揃っていれば None。

    評価データを読む前に確かめる。sudachi の入れ忘れや、pgroonga のデータベースの URL の
    設定漏れは、評価データの内容と関係なく分かる。embedding を作ったあとの途中で失敗すると、
    API の呼び出しの費用が無駄になるため。

    引数の値だけを見る `_invalid_search_argument` には入れない。この関数は、インストールの
    状況と環境変数に依存するので、引数の検証を、環境に左右させないため。

    Args:
        args: 読んだ引数。--keyword-method で、何が要るかを決める。

    Returns:
        足りないものと、その直し方を含む理由。tfidf は何も要らないので、常に None。
    """

    if args.keyword_method == "sudachi":
        try:
            require_sudachi()
        except SudachiUnavailableError as error:
            return str(error)
    if args.keyword_method == "pgroonga" and not get_settings().database_url.strip():
        return "MISURA_DATABASE_URL is required for --keyword-method pgroonga"
    return None


def _load_cases(path: Path, max_cases: int | None) -> LoadedDataset[ClassificationCase]:
    """分類の評価データを読み、--max-cases があれば先頭の N 件だけにする。

    件数を絞っても、sha256 はファイル全体の hash のまま残す。レポートに残すのは
    「どのファイルを読んだか」で、同じファイルの先頭 N 件なら、hash と件数から
    同じ条件の run だと分かるため。

    読めないときの例外はそのまま投げ、終了コード 2 にするかは main が決める。
    メッセージ (ファイル名と行番号) をそのまま stderr に出せるようにするため。

    Args:
        path: 評価データのパス。
        max_cases: 評価する件数の上限。None なら全件。

    Returns:
        評価に使うケースと、ファイル全体の hash。

    Raises:
        DatasetError: 評価データの形が不正なとき。
        FileNotFoundError: ファイルが無いとき。
    """

    dataset = load_classification_cases(path)
    if max_cases is None:
        return dataset
    return replace(dataset, cases=dataset.cases[:max_cases])


def _missing_setting(args: argparse.Namespace) -> str | None:
    """選んだ分類器に要るキーかモデルが、設定と引数に無ければ、その理由を返す。揃っていれば None。

    分類器を作る前、評価データを読んだ後に確かめる。キーが無いまま始めると、
    1 件目の呼び出しで認証の誤りになり、全ケースが失敗として数えられたレポートが
    残ってしまう。モデルが無いまま始めると、空のモデル名で呼んだ API が 400 で拒否し、
    最初の 1 件で評価が止まるため。

    空白だけの値も、無いものとして扱う。.env に `MISURA_JEV_API_KEY= ` と書いた
    ときに、設定したつもりのまま認証の誤りになるのを防ぐため。

    llm は、`--base-url` を指定したときは、ここでは何も確かめない。手元のサーバー
    (`mlx_lm.server` など) はキーを見ないため。モデルは、`--base-url` があるとき
    `--model` を必須にしており、それは引数だけで分かる確認なので `_invalid_argument` が
    行う。`--base-url` が無いときは、キー (`MISURA_OPEN_AI_API_KEY`)、モデル
    (`--model` か `MISURA_OPEN_AI_MODEL`) の順に確かめる。両方が無いときは、先に確かめた
    キーの理由を返す。

    Args:
        args: 読んだ引数。--classifier で、どの設定が要るかを決める。

    Returns:
        足りない設定の名前 (環境変数名か引数名) を含む理由。fake は何も要らないので、
        常に None。
    """

    setting = get_settings()
    if args.classifier == _CLASSIFIER_LLM and args.base_url is None:
        if not setting.open_ai_api_key.get_secret_value().strip():
            return (
                "MISURA_OPEN_AI_API_KEY is required for --classifier llm unless --base-url is given"
            )
        if not args.model and not setting.open_ai_model.strip():
            return "--model or MISURA_OPEN_AI_MODEL is required for --classifier llm"

    if args.classifier == _CLASSIFIER_JEV and not setting.jev_api_key.get_secret_value().strip():
        return "MISURA_JEV_API_KEY is required for --classifier jev"
    return None


def _missing_search_setting(args: argparse.Namespace) -> str | None:
    """provider に要る embedding のキーが設定に無ければ、その理由を返す。揃っていれば None。

    embedder を作る前、評価データを読んだ後に確かめる。キーが無いまま始めると、1 件目の
    呼び出しで認証の誤りになり、API の呼び出しの費用だけがかかるため。

    空白だけの値も、無いものとして扱う。.env に `MISURA_OPEN_AI_EMBEDDING_API_KEY= ` と
    書いたときに、設定したつもりのまま認証の誤りになるのを防ぐため。

    Args:
        args: 読んだ引数。--embedder で、どの設定が要るかを決める。

    Returns:
        足りない環境変数名を含む理由。fake は何も要らないので、常に None。
    """

    if (
        args.embedder == _EMBEDDER_PROVIDER
        and not get_settings().open_ai_embedding_api_key.get_secret_value().strip()
    ):
        return "MISURA_OPEN_AI_EMBEDDING_API_KEY is required for --embedder provider"
    return None


def _build_metadata(
    args: argparse.Namespace,
    dataset: LoadedDataset[ClassificationCase],
    *,
    started_at: datetime,
) -> RunMetadata:
    """分類の run の条件を、レポートに残す metadata にまとめる。

    分類器を呼ぶ前に作る。git の状態や base URL の誤りに、モデルを呼んだ後で
    気づくと、呼び出しの費用と時間が無駄になるため。

    git の状態は、分類器を呼ぶ前に読む。run の途中で commit や変更をしても、
    評価したときのコードを指すようにするため。

    分類器ごとに変わる項目 (model、base_url_host、prompt_version、temperature) は、
    `_call_conditions` が決める。ここでは、どの分類器でも同じ項目だけを集める。

    Args:
        args: 読んで確かめた引数。
        dataset: 読み込んだ評価データ。パスと hash をレポートに残す。
        started_at: run を始めた時刻。main が timezone 付きで決め、ファイル名の
            日付と metadata で同じ値を使う。

    Returns:
        run の条件。

    Raises:
        RuntimeError: git が失敗したとき (リポジトリの外で動かしたなど)。
        FileNotFoundError: git のコマンドが無いとき。
        ValueError: --base-url から host を取り出せないとき。
    """

    git_sha, git_dirty = git_state(REPO_ROOT)
    datasets = dataset_ref(dataset.path, dataset.sha256, repo_root=REPO_ROOT)
    conditions = _call_conditions(args)

    return RunMetadata(
        suite=args.suite,
        label=_label(args),
        started_at=started_at,
        git_sha=git_sha,
        git_dirty=git_dirty,
        datasets=(datasets,),
        implementation=args.classifier,
        model=conditions.model,
        base_url_host=conditions.base_url_host,
        prompt_version=conditions.prompt_version,
        temperature=conditions.temperature,
        repeats=args.repeats,
    )


def _build_search_metadata(
    args: argparse.Namespace,
    corpus: LoadedDataset[SearchDocumentCase],
    queries: LoadedDataset[SearchQueryCase],
    *,
    started_at: datetime,
) -> RunMetadata:
    """検索の run の条件を、レポートに残す metadata にまとめる。

    embedding を作る前に作る。git の状態や設定の誤りに、API を呼んだ後で気づくと、
    呼び出しの費用と時間が無駄になるため。

    git の状態は、embedding を作る前に読む。run の途中で commit や変更をしても、評価した
    ときのコードを指すようにするため。

    embedder ごとに変わる項目 (model、base_url_host) は、`_call_search_conditions` が
    決める。ここでは、どの embedder でも同じ項目だけを集める。

    repeats は常に 1 にする。keyword の順位は実行のたびに変わらず、provider の embedding
    は、呼ぶたびにわずかに違うが、指標への影響は小数 3 桁に出ない(spec の「embedding の次元」
    を参照)。繰り返して平均を取るほどのばらつきではないため。

    Args:
        args: 読んで確かめた引数。
        corpus: 読み込んだ、検索される文書。パスと hash をレポートに残す。
        queries: 読み込んだ、質問と正解。パスと hash をレポートに残す。
        started_at: run を始めた時刻。timezone 付きで、ファイル名の日付と metadata で
            同じ値を使う。

    Returns:
        run の条件。datasets は corpus、queries の順。

    Raises:
        RuntimeError: git が失敗したとき (リポジトリの外で動かしたなど)。
        FileNotFoundError: git のコマンドが無いとき。
        ValueError: 設定の embedding の接続先から host を取り出せないとき。
    """

    git_sha, git_dirty = git_state(REPO_ROOT)
    datasets = (
        dataset_ref(corpus.path, corpus.sha256, repo_root=REPO_ROOT),
        dataset_ref(queries.path, queries.sha256, repo_root=REPO_ROOT),
    )
    conditions = _call_search_conditions(args)

    return RunMetadata(
        suite=args.suite,
        label=_search_label(args),
        started_at=started_at,
        git_sha=git_sha,
        git_dirty=git_dirty,
        datasets=datasets,
        implementation=args.embedder,
        model=conditions.model,
        base_url_host=conditions.base_url_host,
        prompt_version=conditions.prompt_version,
        temperature=conditions.temperature,
        repeats=1,
        dimensions=_dimensions(args),
        rrf_k=args.rrf_k,
        keyword_weight=args.keyword_weight,
        keyword_method=args.keyword_method,
    )


def _label(args: argparse.Namespace) -> str:
    """run の名前を返す。--label が無ければ --classifier の名前を使う。"""

    return args.label or args.classifier


def _search_label(args: argparse.Namespace) -> str:
    """run の名前を返す。--label が無ければ `<embedder>-<dimensions>d` にする。

    --rrf-k と --keyword-weight が既定と違うときだけ、`-k10`、`-w0.5` のように後ろに足す。
    設定の違う run が、同じ label で、レポートのファイルを上書きしないようにするため。
    既定のときは、重みを足す前の label と同じ。
    """

    if args.label:
        return str(args.label)
    label = f"{args.embedder}-{_dimensions(args)}d"
    if args.rrf_k != DEFAULT_RRF_K:
        label += f"-k{args.rrf_k}"
    if args.keyword_weight != DEFAULT_KEYWORD_WEIGHT:
        label += f"-w{args.keyword_weight:g}"
    if args.keyword_method != "tfidf":
        label += f"-{args.keyword_method}"
    return label


def _build_classifier(args: argparse.Namespace) -> CaptureClassifier:
    """--classifier で選んだ分類器を作る。

    本番の `build_capture_classifier` は使わない。本番はキーが無ければ黙って fake に
    切り替えるので、評価で使うと、jev を測ったつもりで fake のレポートが残るため。
    評価では、指定した実装をそのまま作る。キーの確認は、これを呼ぶ前に main が行う。

    分類器を作る処理を 1 つの関数に分けているのは、テストで差し替えるため。
    テストはこの関数を差し替え、外部の API を呼ばずに CLI 全体を通す。

    Args:
        args: 読んで確かめた引数。--classifier で実装を選ぶ。

    Returns:
        評価する分類器。
    """

    classifier = args.classifier
    if classifier == _CLASSIFIER_JEV:
        return JevCaptureClassifier()
    elif classifier == _CLASSIFIER_LLM:
        return LlmCaptureClassifier(
            SdkClassificationClient(base_url=args.base_url, model=args.model)
        )
    else:
        return FakeCaptureClassifier()


def _build_embedder(args: argparse.Namespace) -> TextEmbedder:
    """--embedder で選んだ embedder を作る。

    本番の `build_text_embedder` は使わない。本番はキーが無ければ黙って fake に切り替える
    ので、評価で使うと、provider を測ったつもりで fake のレポートが残るため。評価では、
    指定した実装をそのまま作る。キーの確認は、これを呼ぶ前に `_run_search` が行う。

    provider には `_dimensions` の次元数を渡す。metadata の `dimensions` と label も同じ
    関数で決めるので、レポートに書いた次元数と、実際に API へ求めた次元数が一致する。
    fake の次元数は固定で、次元数を受け取らない。

    embedder を作る処理を 1 つの関数に分けているのは、テストで差し替えるため。
    テストは `ProviderTextEmbedder` を差し替え、外部の API を呼ばずに CLI 全体を通す。

    Args:
        args: 読んで確かめた引数。--embedder で実装を、--dimensions で provider の
            次元数を選ぶ。

    Returns:
        評価する embedder。

    Raises:
        ValueError: embedder が fake でも provider でもないとき。
    """

    embedder = args.embedder
    if embedder == _EMBEDDER_FAKE:
        return FakeTextEmbedder()
    if embedder == _EMBEDDER_PROVIDER:
        return ProviderTextEmbedder(dimensions=_dimensions(args))
    raise ValueError(f"unknown embedder: {embedder!r}")


def _call_conditions(args: argparse.Namespace) -> _CallConditions:
    """選んだ分類器の、モデル、接続先、prompt の版、temperature を決める。

    llm は、引数を優先し、無ければ設定の値を使う。`--base-url` を省いたときも、
    実際に呼ぶ設定の接続先の host をレポートに残す。残さないと、どの API で測った
    結果か分からなくなるため。設定の URL が空のときは、None にする。空の文字列を
    `base_url_host` に渡すと `ValueError` になり、SDK の既定の接続先で測る場合まで
    止まってしまう。

    jev は、モデルと question の版を固定の値で残す。接続先は SDK が決めるので、残さない。
    fake は、どれも持たないので、すべて None にする。

    Args:
        args: 読んで確かめた引数。

    Returns:
        metadata に残す、呼び出しの条件。

    Raises:
        ValueError: --base-url から host を取り出せないとき。
    """

    classifier = args.classifier
    if classifier == _CLASSIFIER_JEV:
        return _CallConditions(
            model=JEV_MODEL,
            base_url_host=None,
            prompt_version=CAPTURE_QUESTION_VERSION,
            temperature=None,
        )
    elif classifier == _CLASSIFIER_LLM:
        return _CallConditions(
            model=args.model or get_settings().open_ai_model,
            base_url_host=base_url_host(args.base_url or get_settings().open_ai_base_url or None),
            prompt_version=CAPTURE_LLM_CLASSIFY_PROMPT_VERSION,
            temperature=0.0,
        )
    else:
        return _CallConditions(
            model=None,
            base_url_host=None,
            prompt_version=None,
            temperature=None,
        )


def _call_search_conditions(args: argparse.Namespace) -> _CallConditions:
    """選んだ embedder の、モデルと接続先を決める。

    provider は、モデルと接続先を設定から読む。接続先は host と port だけを残す。
    URL に認証情報が入っていても、commit するレポートに漏れないようにするため。設定の
    URL が空のときは None にする。空の文字列を `base_url_host` に渡すと `ValueError`
    になり、SDK の既定の接続先で測る場合まで止まってしまう。

    fake は、どちらも持たないので None にする。prompt の版と temperature は、検索には
    無いので、どちらの embedder でも None。

    Args:
        args: 読んで確かめた引数。

    Returns:
        metadata に残す、呼び出しの条件。

    Raises:
        ValueError: embedder が fake でも provider でもないとき。別の embedder の結果を、
            fake の条件でレポートに残さないため。設定の URL から host を取り出せない
            ときも。
    """

    embedder = args.embedder
    if embedder == _EMBEDDER_FAKE:
        return _CallConditions(
            model=None, base_url_host=None, prompt_version=None, temperature=None
        )
    if embedder == _EMBEDDER_PROVIDER:
        return _CallConditions(
            model=get_settings().open_ai_embedding_model,
            base_url_host=base_url_host(get_settings().open_ai_embedding_base_url or None),
            prompt_version=None,
            temperature=None,
        )
    raise ValueError(f"unknown embedder: {embedder!r}")


def _concurrency(args: argparse.Namespace) -> int:
    """同時に呼ぶ回数を返す。--concurrency が無ければ、接続先から既定値を決める。

    `--base-url` を指定したときは、手元のサーバーに向けていることが多い。手元のサーバーは
    並べて呼んでも速くならず、メモリを使うだけなので、1 にする。商用の API に向けるときは、
    `--concurrency` を指定すれば上げられる。
    """

    if args.concurrency is not None:
        return args.concurrency
    return _LOCAL_SERVER_CONCURRENCY if args.base_url is not None else _DEFAULT_CONCURRENCY


def _dimensions(args: argparse.Namespace) -> int:
    """embedding の次元数を返す。--dimensions が無ければ、本番の次元数にする。

    label、metadata、embedder の 3 か所が同じ値を使うように、1 か所で決める。別々に
    決めると、label は `provider-8d` なのに、実際は別の次元で測った、という食い違いが
    起きうる。fake は --dimensions を受け付けないので、常に本番の次元数になる。
    """

    return args.dimensions if args.dimensions is not None else CAPTURE_EMBED_DIMENSIONS


if __name__ == "__main__":
    raise SystemExit(main())
