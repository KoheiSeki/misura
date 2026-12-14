"""評価の run の条件を記録し、レポートを書き出す。

レポートの数字を後で比べられるように、どのコード、どの評価データ、どの実装と設定で
測ったかを、結果と一緒に残す。
"""

import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from misura.modules.captures.constants import CAPTURE_SEARCH_MODES

_LABEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


@dataclass(frozen=True, slots=True)
class DatasetRef:
    """run が読んだ評価データ 1 つと、その中身の hash。

    path だけでは、同じファイル名のまま中身を直したときに区別できない。hash も残し、
    レポートの数字がどの版のデータで測ったものかを確かめられるようにする。

    Attributes:
        path: 評価データのパス。リポジトリの中ならリポジトリからの相対パス、
            外ならそのままのパス。相対にするのは、手元の directory の名前を
            レポートに残さないため。
        sha256: 読み込んだときのファイルのバイト列の SHA-256 (16 進)。
    """

    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class RunMetadata:
    """1 回の評価の run の条件。レポートの先頭に、結果と一緒に書く。

    Attributes:
        suite: 評価の種類。classification か search。
        label: run の名前。レポートのファイル名に使う。既定は実装の名前。
        started_at: run を始めた時刻。aware な datetime。
        git_sha: run を始めたときの HEAD の commit。
        git_dirty: commit していない変更があったなら True。True のときは、git_sha の
            コードと完全には一致しないので、レポートにその旨を書く。
        datasets: 読み込んだ評価データ。読んだ順。
        implementation: 評価した実装の名前。fake、jev、llm など。
        model: モデル名。Jev は `JEV_MODEL`。モデルを選ばない実装 (fake) なら None。
        base_url_host: 呼び出した API の host と port。認証情報とパスは含めない。
            API を指定しない実装なら None。
        prompt_version: プロンプトか、Jev の question の版。版を持たない実装なら None。
        temperature: 生成の temperature。指定しない実装なら None。
        repeats: 同じ評価を流した回数。1 以上。
        dimensions: embedding の次元数。search だけが使う。次元数を持たない評価
            (classification)は None。
        rrf_k: hybrid の RRF の定数。search だけが使う。それ以外は None。
        keyword_weight: hybrid の keyword の重み。search だけが使う。それ以外は None。
        keyword_method: keyword 検索の方式。tfidf、pgroonga、sudachi のどれか。search だけが使う。
            それ以外は None。
    """

    suite: str
    label: str
    started_at: datetime
    git_sha: str
    git_dirty: bool
    datasets: tuple[DatasetRef, ...]
    implementation: str
    model: str | None
    base_url_host: str | None
    prompt_version: str | None
    temperature: float | None
    repeats: int
    dimensions: int | None = None
    rrf_k: int | None = None
    keyword_weight: float | None = None
    keyword_method: str | None = None


def write_classification_report(
    *,
    metadata: RunMetadata,
    metrics: Mapping[str, object],
    cases: Sequence[Mapping[str, object]],
    reports_dir: Path,
) -> tuple[Path, Path]:
    """分類の run の結果を、Markdown と JSON のレポートに書き出す。

    本文は `render_classification_markdown` で、metrics から作る。JSON に書く metrics と
    同じ値から本文を作り、2 つのレポートの中身が食い違わないようにするため。
    分類の型 (`ClassificationRunResult`) は受け取らない。report が分類の module を
    import せずに済み、互いに import し合わないようにするため。

    Args:
        metadata: run の条件。suite は classification。
        metrics: `run_classification` が集計した指標。
        cases: 予測ごとの結果。呼び出し側が `asdict(prediction)` の list にして渡す。
        reports_dir: レポートを置く directory。無ければ作る。

    Returns:
        書き出した Markdown と JSON のパス。

    Raises:
        ValueError: label が、ファイル名に使えない文字を含むとき。
    """

    return write_report(
        metadata=metadata,
        metrics=metrics,
        cases=cases,
        markdown=render_classification_markdown(metadata, metrics),
        reports_dir=reports_dir,
    )


def write_search_report(
    *,
    metadata: RunMetadata,
    metrics: Mapping[str, object],
    cases: Sequence[Mapping[str, object]],
    reports_dir: Path,
) -> tuple[Path, Path]:
    """検索の run の結果を、Markdown と JSON のレポートに書き出す。

    本文は `render_search_markdown` で、metrics から作る。JSON に書く metrics と同じ値
    から本文を作り、2 つのレポートの中身が食い違わないようにするため。検索の型
    (`SearchRunResult`)は受け取らない。report が検索の module を import せずに済み、
    互いに import し合わないようにするため。

    Args:
        metadata: run の条件。suite は search。
        metrics: `run_search` が集計した指標。
        cases: 質問と mode ごとの結果。呼び出し側が `asdict(result)` の list にして渡す。
        reports_dir: レポートを置く directory。無ければ作る。

    Returns:
        書き出した Markdown と JSON のパス。

    Raises:
        ValueError: label が、ファイル名に使えない文字を含むとき。
    """

    return write_report(
        metadata=metadata,
        metrics=metrics,
        cases=cases,
        markdown=render_search_markdown(metadata, metrics),
        reports_dir=reports_dir,
    )


def write_report(
    *,
    metadata: RunMetadata,
    metrics: Mapping[str, object],
    cases: Sequence[Mapping[str, object]],
    markdown: str,
    reports_dir: Path,
) -> tuple[Path, Path]:
    """run の結果を、人が読む Markdown と、機械が読む JSON に書き出す。

    Markdown は、呼び出し側が組み立てた本文をそのまま書く。JSON は
    `{"metadata", "metrics", "cases"}` の 3 つの key にまとめ、後で run どうしを
    プログラムで比べられるようにする。既にあるレポートは上書きせず、
    `report_paths` で空いている名前を選ぶ。

    JSON は日本語をエスケープせずに書く。cases には評価データの本文が入り、
    `\\u725b` のような形だと、差分や中身を読めなくなるため。

    Args:
        metadata: run の条件。
        metrics: 集計した指標。値は JSON にそのまま書ける型にしておく。
        cases: ケースごとの結果。1 件が 1 つの dict。
        markdown: レポートの本文。`render_metadata_markdown_section` の節から始まる。
        reports_dir: レポートを置く directory。無ければ作る。

    Returns:
        書き出した Markdown と JSON のパス。
    """

    md_path, json_path = report_paths(
        reports_dir, suite=metadata.suite, label=metadata.label, started_at=metadata.started_at
    )
    reports_dir.mkdir(parents=True, exist_ok=True)

    metadata_dict = asdict(metadata)
    metadata_dict["started_at"] = metadata.started_at.isoformat()

    json_report = {
        "metadata": metadata_dict,
        "metrics": dict(metrics),
        "cases": [dict(case) for case in cases],
    }

    json_path.write_text(
        json.dumps(json_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(markdown, encoding="utf-8")
    return md_path, json_path


def render_classification_markdown(metadata: RunMetadata, metrics: Mapping[str, object]) -> str:
    """分類の run の結果を、レポートの Markdown の本文にする。

    `## Run` の後に、Summary、Per category、Confusion matrix、Clarification、Calibration、
    By tag、Latency and cost の節を、この順に並べる。どのレポートも同じ節が同じ順に
    並ぶようにして、run どうしを見比べやすくするため。本文は英語にする。

    分類の型 (`ClassificationRunResult`) ではなく、metrics の dict を受け取る。JSON に
    書くのと同じ値を表にして、2 つのレポートの中身が食い違わないようにするため。また、
    report が分類の module を import せずに済み、互いに import し合わないようにするため。

    Args:
        metadata: run の条件。
        metrics: `run_classification` が集計した指標。key は Task 4 のプランを参照。

    Returns:
        レポートの本文。節の間は空行で区切り、末尾は改行で終わる。
    """

    sections = [
        _metadata_section(metadata),
        _classification_summary_section(metrics),
        _per_category_section(metrics),
        _confusion_matrix_section(metrics),
        _clarification_section(metrics),
        _calibration_section(metrics),
        _by_tag_section(metrics),
        _latency_and_cost_section(metrics),
    ]
    return "\n".join(sections)


def render_search_markdown(metadata: RunMetadata, metrics: Mapping[str, object]) -> str:
    """検索の run の結果を、レポートの Markdown の本文にする。

    `## Run` の後に、Comparison、By tag、Latency の節を、この順に並べる。3 つの mode を
    同じ表に並べて、どの mode が良いかを 1 度に見比べられるようにするため。本文は
    英語にする。

    `run_search` の型ではなく、metrics の dict を受け取る。JSON に書くのと同じ値を表に
    して、2 つのレポートの中身が食い違わないようにするため。また、report が検索の
    module を import せずに済み、互いに import し合わないようにするため。

    Args:
        metadata: run の条件。
        metrics: `run_search` が集計した指標。構造は `run_search` の docstring を参照。

    Returns:
        レポートの本文。節の間は空行で区切り、末尾は改行で終わる。
    """

    sections = [
        _metadata_section(metadata),
        _search_comparison_section(metrics),
        _search_by_tag_section(metrics),
        _search_latency_section(metrics),
    ]
    return "\n".join(sections)


def base_url_host(base_url: str | None) -> str | None:
    """API の base URL から、レポートに残してよい host と port だけを取り出す。

    base URL には `https://user:secret@host/v1` のように認証情報が入ることがあり、
    レポートは commit するので、そのまま残すと漏れる。どの API を呼んだかが分かれば
    足りるので、host と port 以外 (認証情報、パス、query) は捨てる。

    Args:
        base_url: `--base-url` に渡された URL。指定しなかったなら None。

    Returns:
        `host` か `host:port`。port は URL に書いてあるときだけ付ける。
        base_url が None なら None。

    Raises:
        ValueError: base_url から host を読み取れないとき。`localhost:8080` のように
            scheme (`http://` など) が無いと、`urlsplit` は host を読めない。
    """

    if base_url is None:
        return None

    url = urlsplit(base_url)
    host = url.hostname
    port = url.port
    if host is None:
        raise ValueError("base_url must start with http:// or https:// and include a host")

    if port is not None:
        return f"{host}:{port}"
    return host


def dataset_ref(path: Path, sha256: str, *, repo_root: Path) -> DatasetRef:
    """レポートに残す、評価データのパスと hash を作る。

    リポジトリの中のデータは、リポジトリからの相対パスにする。レポートは commit するので、
    絶対パスだと手元の directory の名前が残り、環境ごとにも文字列が変わるため。
    リポジトリの外のデータは相対にできないので、そのままのパスを残す。

    Args:
        path: 読み込んだ評価データのパス。
        sha256: 読み込んだときのファイルのバイト列の SHA-256 (16 進)。
        repo_root: リポジトリの root。

    Returns:
        評価データの参照。パスの区切りは `/` にする。
    """

    resolved = path.resolve()
    root = repo_root.resolve()
    is_relative = resolved.is_relative_to(root)
    return DatasetRef(
        path=resolved.relative_to(root).as_posix() if is_relative else str(resolved), sha256=sha256
    )


def git_state(repo_root: Path) -> tuple[str, bool]:
    """リポジトリの HEAD の commit と、commit していない変更があるかを返す。

    レポートの数字がどのコードで測ったものかを、後から確かめられるようにする。
    untracked のファイルも変更として数える。commit していない新しい module を使って
    測った結果も、HEAD のコードでは再現できないため。

    run の最初に呼ぶ。レポートを書いた後に呼ぶと、そのレポート自身が untracked の
    ファイルとして数えられてしまうため。

    Args:
        repo_root: リポジトリの root。git はこの directory で動かす。

    Returns:
        HEAD の commit の SHA (40 文字の 16 進) と、変更があれば True。

    Raises:
        RuntimeError: git が 0 以外の終了コードで終わったとき。メッセージに git の stderr を含める。
        FileNotFoundError: git が入っていないとき。
    """

    git_sha = _git_process(repo_root, "rev-parse", "HEAD").strip()
    git_dirty = _git_process(repo_root, "status", "--porcelain").strip() != ""
    return (git_sha, git_dirty)


def report_paths(
    reports_dir: Path, *, suite: str, label: str, started_at: datetime
) -> tuple[Path, Path]:
    """レポートの Markdown と JSON を書くパスを決める。既にあるレポートは上書きしない。

    名前は `<日付>-<suite>-<label>` にする。同じ名前が既にあれば、`-2`、`-3` と番号を
    付けて、空いている名前を探す。md と json のどちらか片方でも既にあれば、その番号は
    使わない。同じ run の 2 つのファイルが、必ず同じ名前になるようにするため。

    ファイルは作らない。パスを決めるだけで、書き出すのは `write_report`。

    Args:
        reports_dir: レポートを置く directory。まだ無くてもよい。
        suite: 評価の種類。classification か search。
        label: run の名前。
        started_at: run を始めた時刻。日付をファイル名に使う。

    Returns:
        Markdown と JSON のパス。拡張子だけが違う。

    Raises:
        ValueError: label が、ファイル名に使えない文字を含むとき。
    """

    validate_label(label)

    stem = f"{started_at.date().isoformat()}-{suite}-{label}"
    run_number = 1
    while True:
        file_name = stem if run_number == 1 else f"{stem}-{run_number}"
        md_path = reports_dir / f"{file_name}.md"
        json_path = reports_dir / f"{file_name}.json"
        if not md_path.exists() and not json_path.exists():
            return (md_path, json_path)
        run_number += 1


def validate_label(label: str) -> None:
    """label がレポートのファイル名に使える形か確かめる。

    label はそのままファイル名の一部になる。`/` や `..` が入るとレポートの置き場所の外に
    書けてしまい、大文字や空白は OS によって扱いが変わる。そのため英小文字、数字、
    `.`、`_`、`-` だけを許す。先頭は英小文字か数字に限る。`-` で始まると CLI の
    option に見え、`.` で始まると隠しファイルになるため。

    規則を 1 か所にまとめるために public にしている。report_paths と、CLI の引数の
    確認の両方から呼ぶ。

    Args:
        label: run の名前。

    Raises:
        ValueError: label が規則に合わないとき。
    """

    if not _LABEL_PATTERN.fullmatch(label):
        raise ValueError(
            f"label must use only lowercase letters, digits, '.', '_' and '-', got {label!r}"
        )


def _metadata_section(metadata: RunMetadata) -> str:
    """run の条件を、レポートの先頭に置く `## Run` の節にする。

    レポートの本文は英語にする。分類と検索のどちらのレポートも、この節から始めて、
    条件を同じ形で見比べられるようにする。

    commit していない変更があったときは、commit の行に `uncommitted changes` と書く。
    その run の結果は、commit の SHA のコードだけでは再現できないことを、読む人が
    見落とさないようにするため。値の無い項目は、行を消さずに `-` と書く。
    どのレポートも同じ行が同じ順に並ぶようにするため。

    Args:
        metadata: run の条件。

    Returns:
        `## Run` の見出しと、条件の表。末尾は改行で終わる。
    """

    commit = metadata.git_sha
    if metadata.git_dirty:
        commit += " (uncommitted changes)"

    rows = [
        ("Suite", metadata.suite),
        ("Label", metadata.label),
        ("Started at", metadata.started_at.isoformat()),
        ("Commit", commit),
        ("Implementation", metadata.implementation),
        ("Model", _or_dash(metadata.model)),
        ("Base URL host", _or_dash(metadata.base_url_host)),
        ("Prompt version", _or_dash(metadata.prompt_version)),
        ("Temperature", _or_dash(metadata.temperature)),
        ("Repeats", str(metadata.repeats)),
        ("Dimensions", _or_dash(metadata.dimensions)),
        ("RRF k", _or_dash(metadata.rrf_k)),
        ("Keyword weight", _or_dash(metadata.keyword_weight)),
        ("Keyword method", _or_dash(metadata.keyword_method)),
    ]
    rows.extend(
        ("Dataset", f"{dataset.path} (sha256:{dataset.sha256[:12]})")
        for dataset in metadata.datasets
    )

    return _markdown_section("Run", _markdown_table(["Item", "Value"], rows))


def _classification_summary_section(metrics: Mapping[str, object]) -> str:
    """正解率、macro-F1、失敗などの件数をまとめる。repeats が 2 以上なら平均と標準偏差も並べる。"""

    rows = [
        ("Accuracy", _format_ratio(cast(float, metrics["accuracy"]))),
        ("Macro-F1", _format_ratio(cast(float, metrics["macro_f1"]))),
        ("Failures", _format_count(cast(int, metrics["failures"]))),
        ("Invalid outputs", _format_count(cast(int, metrics["invalid_outputs"]))),
        ("Disputed cases", _format_count(cast(int, metrics["disputed"]))),
    ]
    if "accuracy_mean" in metrics:
        rows.extend(
            [
                ("Accuracy (mean ± std)", _format_mean_and_std(metrics, "accuracy")),
                ("Macro-F1 (mean ± std)", _format_mean_and_std(metrics, "macro_f1")),
                ("Clarify F1 (mean ± std)", _format_mean_and_std(metrics, "clarify_f1")),
            ]
        )
    return _markdown_section("Summary", _markdown_table(["Metric", "Value"], rows))


def _per_category_section(metrics: Mapping[str, object]) -> str:
    """category ごとの precision、recall、F1、support を、1 行 1 category の表にする。"""

    per_label = cast(dict[str, dict[str, float]], metrics["per_label"])
    rows = [
        (
            label,
            _format_ratio(scores["precision"]),
            _format_ratio(scores["recall"]),
            _format_ratio(scores["f1"]),
            _format_count(int(scores["support"])),
        )
        for label, scores in per_label.items()
    ]
    return _markdown_section(
        "Per category", _markdown_table(["Category", "Precision", "Recall", "F1", "Support"], rows)
    )


def _confusion_matrix_section(metrics: Mapping[str, object]) -> str:
    """行を正解、列を予測にして、組み合わせごとの件数を並べる。

    表の前に、行と列のどちらが正解かを 1 文で書く。混同行列は、道具によって
    行と列の向きが違い、読み違えやすいため。正しく当てたマス (対角線) は太字にする。
    """

    matrix = cast(dict[str, dict[str, int]], metrics["confusion_matrix"])
    columns = list(next(iter(matrix.values())))
    rows = [
        [
            expected,
            *(_confusion_cell(expected, predicted, count) for predicted, count in counts.items()),
        ]
        for expected, counts in matrix.items()
    ]
    body = (
        "Rows are the expected category and columns are the predicted category. "
        "The diagonal counts correct predictions.\n\n"
        + _markdown_table(["Expected \\ Predicted", *columns], rows)
    )
    return _markdown_section("Confusion matrix", body)


def _clarification_section(metrics: Mapping[str, object]) -> str:
    """聞き返すべき記録を、聞き返せたかの precision、recall、F1 を表にする。"""

    clarify = cast(dict[str, float], metrics["clarify"])
    row = [
        _format_ratio(clarify["precision"]),
        _format_ratio(clarify["recall"]),
        _format_ratio(clarify["f1"]),
        _format_count(int(clarify["support"])),
    ]
    body = (
        "Support is the number of records that should be clarified. Failed calls are excluded.\n\n"
        + _markdown_table(["Precision", "Recall", "F1", "Support"], [row])
    )
    return _markdown_section("Clarification", body)


def _calibration_section(metrics: Mapping[str, object]) -> str:
    """confidence の区間ごとに、件数と正解率を並べる。閾値 0.70 が妥当かを見るため。"""

    calibration_bins = cast(list[dict[str, float | None]], metrics["calibration"])
    rows = [
        (
            _format_bin_range(calibration_bin),
            _format_count(cast(int, calibration_bin["count"])),
            _format_ratio(calibration_bin["accuracy"]),
        )
        for calibration_bin in calibration_bins
    ]
    return _markdown_section(
        "Calibration", _markdown_table(["Confidence", "Count", "Accuracy"], rows)
    )


def _by_tag_section(metrics: Mapping[str, object]) -> str:
    """tag ごとの正解率を並べる。"""

    by_tag = cast(dict[str, dict[str, float]], metrics["by_tag"])
    rows = [
        (tag, _format_ratio(scores["accuracy"]), _format_count(int(scores["cases"])))
        for tag, scores in by_tag.items()
    ]
    return _markdown_section("By tag", _markdown_table(["Tag", "Accuracy", "Cases"], rows))


def _latency_and_cost_section(metrics: Mapping[str, object]) -> str:
    """latency の p50 と p95、呼び出し回数とトークン数を並べる。

    usage が無い分類器 (Jev、fake) は、使用量の行を `not recorded` にする。`-` だと、
    記録したが値が不明なのか、そもそも記録しないのかが区別できないため。
    """

    usage = cast(dict[str, int | None] | None, metrics["usage"])
    rows = [
        ("Latency p50", f"{_format_ms(cast(float | None, metrics['latency_p50_ms']))}"),
        ("Latency p95", f"{_format_ms(cast(float | None, metrics['latency_p95_ms']))}"),
        ("Calls", _format_usage(usage, "calls")),
        ("Input tokens", _format_usage(usage, "input_tokens")),
        ("Output tokens", _format_usage(usage, "output_tokens")),
    ]
    body = (
        "Latency covers every call, including failed ones, "
        "and excludes time spent waiting for a free slot.\n\n"
        + _markdown_table(["Item", "Value"], rows)
    )
    return _markdown_section("Latency and cost", body)


def _search_comparison_section(metrics: Mapping[str, object]) -> str:
    """3 つの mode の Recall、MRR、nDCG を 1 つの表に並べ、表の上に件数を書く。

    mode を行にして並べるのは、どの mode が良いかを 1 度に見比べられるようにするため。
    行の順は `CAPTURE_SEARCH_MODES` で、他の節の列の順と同じになる。

    表の上に、文書と質問の件数を書く。平均の分母が分からないと、数字の重みを読み
    取れないため。disputed の質問は、指標から外した数も一緒に書く。外した数が見えない
    と、質問の数が評価データの件数より少ない理由が、レポートから分からなくなる。

    指標に入れる質問が無いときの値(None)は、`-` と書く。0 と書くと、「全部外した」と
    区別できなくなるため。
    """

    keys = ("recall_at_5", "recall_at_10", "mrr", "ndcg_at_5")
    rows: list[list[str]] = []
    for mode in CAPTURE_SEARCH_MODES:
        mode_metrics = cast(dict[str, object], metrics[mode])
        row = [mode, *(_format_ratio(cast(float | None, mode_metrics[key])) for key in keys)]
        rows.append(row)
    documents = cast(int, metrics["documents"])
    scored = cast(int, metrics["queries"])
    disputed = cast(int, metrics["disputed"])
    summary = (
        f"Documents: {documents}. Queries: {scored} scored, {disputed} disputed (excluded).\n\n"
    )
    body = summary + _markdown_table(["Mode", "Recall@5", "Recall@10", "MRR", "nDCG@5"], rows)
    return _markdown_section("Comparison", body)


def _search_by_tag_section(metrics: Mapping[str, object]) -> str:
    """tag ごとの Recall@5 を、mode を列にして並べる。

    どの種類の質問(言い換え、表記ゆれなど)に、どの mode が強いかを見るための表。
    mode を列にするのは、hybrid が keyword や semantic より効く tag を、1 行で見つけ
    られるようにするため。

    1 つの tag の質問は 8 問ほどで、1 問の違いで値が大きく動く。そのため、質問の数
    (`Queries`)も一緒に書く。数字の差が、たまたまの 1 問によるものか、読む人が判断
    できるようにするため。

    3 つの mode は同じ質問の集まりで数えるので、tag と質問の数は、どの mode でも同じ。
    最初の mode の値を使う。
    """

    by_tag = {
        mode: cast(
            dict[str, dict[str, float]],
            cast(dict[str, object], metrics[mode])["by_tag"],
        )
        for mode in CAPTURE_SEARCH_MODES
    }
    first = by_tag[CAPTURE_SEARCH_MODES[0]]
    rows = [
        [
            tag,
            _format_count(int(scores["queries"])),
            *(_format_ratio(by_tag[mode][tag]["recall_at_5"]) for mode in CAPTURE_SEARCH_MODES),
        ]
        for tag, scores in first.items()
    ]
    body = _markdown_table(["Tag", "Queries", *CAPTURE_SEARCH_MODES], rows)
    return _markdown_section("By tag", body)


def _search_latency_section(metrics: Mapping[str, object]) -> str:
    """mode ごとの検索 1 回の latency を、p50 と p95 で並べる。

    表の上に、何を測った時間かを書く。semantic と hybrid は、質問の embedding を作る
    API の呼び出しを含み、keyword は含まない。注記が無いと、keyword が速いのは検索の
    方式の差なのか、API を呼ばない差なのか、読む人が区別できないため。

    disputed の質問も数える。速さは、正解かどうかに関係ないため。
    """

    rows: list[list[str]] = []
    for mode in CAPTURE_SEARCH_MODES:
        mode_metrics = cast(dict[str, object], metrics[mode])
        rows.append(
            [
                mode,
                _format_ms(cast(float | None, mode_metrics["latency_p50_ms"])),
                _format_ms(cast(float | None, mode_metrics["latency_p95_ms"])),
            ]
        )
    body = (
        "Latency is per query. semantic and hybrid include embedding the query, "
        "keyword does not. Disputed queries are counted.\n\n"
        + _markdown_table(["Mode", "p50", "p95"], rows)
    )
    return _markdown_section("Latency", body)


def _confusion_cell(expected: str, predicted: str, count: int) -> str:
    """件数を書く。正しく当てたマスは太字にする。"""

    cell = _format_count(count)

    return f"**{cell}**" if expected == predicted else cell


def _git_process(repo_root: Path, *args: str) -> str:
    """repo_root で git を動かし、標準出力を返す。

    失敗したら例外を投げる。呼び出し側に、記録できない値を返さないため。

    Raises:
        RuntimeError: repo_root が git のリポジトリでないとき、または commit が 1 つも無いとき。
        FileNotFoundError: git が入っていないとき。
    """

    try:
        result = subprocess.run(
            ["git", *args], cwd=repo_root, check=True, capture_output=True, text=True
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"git {' '.join(args)} failed: {error.stderr.strip()}") from error
    return result.stdout


def _format_mean_and_std(metrics: Mapping[str, object], name: str) -> str:
    """`<name>_mean` と `<name>_std` を、`0.750 ± 0.071` の形で書く。"""

    mean = cast(float, metrics[f"{name}_mean"])
    std = cast(float, metrics[f"{name}_std"])
    return f"{_format_ratio(mean)} ± {_format_ratio(std)}"


def _format_usage(usage: dict[str, int | None] | None, key: str) -> str:
    """使用量の 1 項目を書く。分類器が使用量を記録しないなら `not recorded`。"""

    if usage is None:
        return "not recorded"
    return _format_count(usage[key])


def _format_ratio(value: float | None) -> str:
    """0 から 1 の割合を、レポートの表に書く文字列にする。

    小数 3 桁にする。評価データは 60 件ほどで、1 件の違いが 0.017 になるので、2 桁だと
    違いが見えにくいため。丸めるのは表に書くときだけで、JSON には丸めない値を残す。

    Args:
        value: accuracy、F1 などの割合。値が無ければ None (件数 0 の calibration の区間など)。

    Returns:
        `0.833` のような文字列。value が None なら `-`。
    """

    return f"{value:.3f}" if value is not None else "-"


def _format_bin_range(calibration_bin: Mapping[str, float | None]) -> str:
    """calibration の区間を、`0.7 to 0.8` の形で書く。"""

    return (
        f"{_format_bin_bound(calibration_bin['lower'])} "
        f"to {_format_bin_bound(calibration_bin['upper'])}"
    )


def _format_bin_bound(value: float | None) -> str:
    """calibration の区間の端を、小数 1 桁で書く。"""

    return f"{cast(float, value):.1f}"


def _format_count(value: int | None) -> str:
    """件数やトークン数を、レポートの表に書く文字列にする。

    3 桁ごとにカンマを付ける。トークン数は数千から数万になり、桁が読み取りにくいため。

    Args:
        value: 件数。値が無ければ None (トークン数を返さない手元のモデルなど)。

    Returns:
        `7,200` のような文字列。value が None なら `-`。
    """

    return f"{value:,}" if value is not None else "-"


def _format_ms(value: float | None) -> str:
    return f"{value:,.1f} ms" if value is not None else "-"


def _markdown_section(title: str, body: str) -> str:
    """見出しと本文を、レポートの 1 つの節にする。"""

    return f"## {title}\n\n{body}"


def _markdown_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """見出しの行と区切りの行を付けて、Markdown の表にする。末尾は改行で終わる。"""

    lines = [_markdown_row(headers), _markdown_row(["---"] * len(headers))]
    lines.extend(_markdown_row(row) for row in rows)
    return "\n".join(lines) + "\n"


def _markdown_row(cells: Sequence[str]) -> str:
    """マスを `|` で区切って、表の 1 行にする。"""

    return "| " + " | ".join(cells) + " |"


def _or_dash(value: object | None) -> str:
    """値が None なら、表のマスに `-` を書く。0 や 0.0 は値として書く。"""

    return str(value) if value is not None else "-"
