# Misura

## docstring と JSDoc

コードを書くときは、言語ごとに次のドキュメントを付ける。日本語で書く。

### Python(`apps/api`)

- 関数、メソッド、クラスに docstring を付ける。private(`_` 始まり)でも、振る舞いや理由が名前から分からないものには付ける。テスト関数には付けない
- 形式は Google style。見出しは `Args:`、`Returns:`、`Raises:`、dataclass のフィールドは `Attributes:`
- 1 行目は「何をするか」を 1 文で書く。長い説明は 1 行空けて続ける。「なぜそうするか」(例外や境界の扱い、順序の理由)を、実装を読めば分かる内容より優先して書く
- `Args:` と `Returns:` に型は書かない。型は型注釈に任せる
- 全角括弧は使わない。ruff の RUF002 と RUF003 が検出する。括弧は半角にするか、言い換える
- API のスキーマ(`schemas.py` の Pydantic モデル)の docstring も、OpenAPI の `description` になる。`Attributes:` は付けず、API の利用者向けに、値が null になる条件を書く。フィールドは camelCase の名前(`dueAt` など)で書く
- router 関数の docstring は OpenAPI の `description` になり、生成される TypeScript client にも載る。API の利用者が読む文として書き、`Args:` と `Returns:` は付けない(そのまま API の説明に出てしまう)。ステータスコードとエラーの条件を書く。変更したら `just openapi` で再生成する

### TypeScript(`apps/web`、`packages`)

- export する関数、React コンポーネント、型に JSDoc(`/** ... */`)を付ける。export しないものは、理由が自明でないときだけ付ける。テストには付けない
- 引数は `@param 名前 - 説明`、戻り値は `@returns 説明`。`{型}` は書かない。型は TypeScript に任せる
- 1 行目は「何をするか」を 1 文で書く。「なぜそうするか」を実装の説明より優先して書く
- `packages/api-client/src/generated/` は生成物なので手で書かない。説明を変えたいときは、API 側の docstring を直して `just openapi` で再生成する

## 設計の方針: 機能が主体で、テストは道具

- 機能の要件が先にある。テストは、機能を確かめる道具であり、設計の目的ではない
- テストのためだけの仕組み(テストで再設定するための目印、テスト用の分岐、テストで読むためだけの引数)を、本体のコードに足さない。足したくなったら、先に、標準の仕組みや、テスト側の工夫(fixture、monkeypatch)で足りないかを確かめる
- 本体の設計を、テストの都合で複雑にする提案をするときは、「機能の要件のためか、テストの都合か」を分けて説明する。テストの都合だけなら、提案しない
- 例外は、テストのために足しても、本体の振る舞いが変わらず、機能の要件にも役立つもの(出力先を引数で受けるなど)。その場合も、理由を書く

## git の commit

- commit メッセージに `Co-Authored-By:` の行を付けない。Claude が作る commit も、メッセージの案も同じ
- PR の説明にも、生成ツールの署名(`Generated with ...` など)を付けない
