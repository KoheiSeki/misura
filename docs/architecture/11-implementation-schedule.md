# Phase 14 Misura 実装スケジュール

## 前提

- 稼働: 週10時間（実装8時間、テスト・文書化・セルフレビュー2時間）
- 本体: 12週間、約120時間
- バッファ: 2週間、約20時間
- 完了条件: 14-A〜14-G、3シナリオ以上、クラウド公開、比較計測
- 実装者: 一人
- リポジトリ: `misura`(Week 10.6 で `hibi` から変えた)

設計基準:

- [Phase 14 設計方針](./README.md)
- [アーキテクチャ方針](./01-architecture.md)
- [プロジェクト構成](./02-project-structure.md)
- [API・データ契約](./06-api-data-contracts.md)
- [テスト・品質管理](./08-testing-quality.md)

## Week 1: リポジトリと品質基盤

- `hibi`モノレポを作成する
- `apps/web`、`apps/api`、`packages/api-client`、`supabase`を作成する
- Next.js 16、React 19、Python 3.14、FastAPIを導入する
- pnpm、uv、Docker、Supabase localを起動可能にする
- Ruff、型検査、ESLint、pytest、Webテスト、buildを設定する
- GitHub Actionsで最小構成のCIを通す
- Python 3.14とarq、DB driver、Jev SDKの互換性を検証する

完了条件:

- clean checkoutからローカル環境を構築できる
- WebとAPIのhealth checkが成功する
- CIがGREENになる

## Week 2: 認証・API契約・エラー基盤

- Supabase Authを設定する
- Next.jsでSSR sessionを管理する
- FastAPIでSupabase JWTをJWKS検証する
- 認証済みPrincipalを実装する
- Global Exception Handlerを実装する
- RFC 9457 Problem Detailsへエラー形式を統一する
- `ApiResponse[T]`と`ApiResult<T>`を実装する
- FastAPI OpenAPIからTypeScript clientを生成する
- private schema、runtime role、migration workflowを確立する

完了条件:

- login/logoutが動作する
- 保護APIが未認証リクエストを拒否する
- 別ユーザーのresourceへアクセスできない
- エラーがProblem Details形式で返る
- 認証失敗が401 Problem Detailsとしてテスト固定されている（[12-week2-auth-failure-contract.md](./12-week2-auth-failure-contract.md)）
- OpenAPI clientを再生成できる

## Week 3: Captureドメインの同期縦切り

- ER図とOpenAPIを確定する（[13-week3-capture-contract.md](./13-week3-capture-contract.md)、[14-er.md](./14-er.md)）
- Capture schemaとmigrationを作成する
- Repository、Service、Routerを実装する
- Captureの作成・単一取得・一覧・更新・削除を実装する
- モバイル向け入力画面と一覧画面を実装する
- `Idempotency-Key`と所有者条件を組み込む

完了条件:

- AIなしでCapture CRUDがFEからPostgreSQLまでE2Eで動作する
- 同一冪等キーによる重複作成が発生しない
- 別ユーザーのCaptureが取得できない

## Week 4: 非同期処理基盤

方針は [22-week4-async-capture.md](./22-week4-async-capture.md)。

- Transactional Outboxを実装する
- arq queueとWorkerを実装する
- retry回数とfailed状態を実装する
- Capture処理状態のpolling UIを実装する。見た目は [21-capture-visual.md](./21-capture-visual.md) の苔の糸の上に足し、一覧を別デザインにしない。処理中は status バッジを新設せず、節の動きと短い文言で表す
- Capture保存とoutbox作成を同一transactionにする
- jobをat-least-once前提で冪等化する。Week 3 の `Idempotency-Key` は作成APIの入口に残し、Worker の重複実行防止とは別に扱う

完了条件:

- Capture作成APIが`202 Accepted`を返す
- Worker完了まで状態を追跡できる
- jobが重複実行されても結果が壊れない
- 一時障害時のretryと上限到達後のfailed遷移を確認できる

## Week 5: Jev System One

方針は [23-week5-jev-system-one.md](./23-week5-jev-system-one.md)。

- `docs/ai/jev-questions.md`を作成する
- route、category、urgency、confidenceを設計する
- policy versionを定義する
- Jev portとadapterを実装する
- timeout、fake、結果保存を実装する
- 基礎評価datasetを作成する

完了条件:

- shopping、reminder、expense、note、chatを分類できる
- confidence閾値境界をテストできる
- mockを利用して課金なしでCIを実行できる
- 評価結果を再現できる

## Week 6: LLM System Twoとハイブリッド分岐

方針は [24-week6-llm-system-two.md](./24-week6-llm-system-two.md)。

- LLM portとadapterを実装する
- structured outputを実装する
- timeout、rate limit、invalid outputを処理する
- 低confidence時の聞き返しを実装する
- 高confidence時の確定処理を実装する
- 定型応答とLLM生成の使い分けを実装する

完了条件:

- LLMが不要な処理では呼び出されない
- 曖昧な入力だけLLMへfallbackする
- LLM呼び出し回数をmetricで確認できる
- provider障害時のエラーとretry方針をテストできる

## Week 7: 3つの日常シナリオ

方針は [25-week7-daily-scenarios.md](./25-week7-daily-scenarios.md)。

- shoppingシナリオを縦切り実装する
- reminder/appointmentシナリオを縦切り実装する
- expenseシナリオを縦切り実装する
- AI判定後の不可逆操作に決定論的policyを適用する
- 必要な操作に確認UIを追加する

完了条件:

- 3シナリオが認証済みE2Eで動作する
- ユーザー分離を確認できる
- loading、empty、error、failed状態を確認できる

## Week 8: 検索

方針は [26-week8-search.md](./26-week8-search.md)。

- pgvector embeddingとRAGを実装する
- embedding modelとversionを記録する
- ユーザー条件付きvector検索を実装する
- TF-IDFキーワード検索を実装する
- 検索APIとUIを実装する

完了条件:

- 過去のメモやレシートを意味検索できる
- キーワード検索が動作する
- 別ユーザーの検索結果が混入しない
- vector検索とTF-IDFの違いをテストで確認できる

## Week 9: Today優先度

方針は [27-week9-today-priority.md](./27-week9-today-priority.md)。

- Jev urgencyと決定論的補正から優先度を計算する
- Today Top N APIを実装する
- Today画面を実装する
- timezone、期限、完了状態を考慮する
- 同点時の順序を固定する

完了条件:

- 「今日やること」が安定した順序で返る
- 日付境界とtimezoneをテストできる
- 対象がない場合のempty stateを表示できる

## Week 10: 朝ダイジェスト・週次レビュー

方針は [28-week10-digest-and-review.md](./28-week10-digest-and-review.md)。

- arq cronを実装する
- ユーザーtimezoneとDSTを考慮する
- ダイジェストを冪等upsertする
- LLM週次要約を実装する
- queue/outboxの再試行とfailed再実行を整備する
- 通知は余力がある場合だけ追加する

完了条件:

- cronを複数回実行してもデータが重複しない
- ダイジェストAPIとUIが動作する
- failed jobを安全に再実行できる

## Week 10.5: デプロイ前の拡張(4 週)

Week 10 のあと、本番化の前に挟む。新しい AI 機能は増やさず、品質を測る仕組みと、画面の構成を固める。デプロイ後の改善を、すべて数字で比べられるようにするため。

- 分類と route の評価データを、`docs/ai/evals/capture-route-v1.jsonl` の 7 件から 50〜100 件に増やす
- 評価の runner(`just eval`)を作る。指標、model と prompt の version、トークン数と費用をレポートに残す。通常の CI は fake のまま、実モデルは手で実行する
- LLM の接続先(OpenAI 互換)を切り替えて、手元の open-weight モデルも同じ方法で測れるようにする
- 検索の評価データを作り、キーワード、意味、hybrid(RRF)を Recall@5、MRR、latency で比べる。結果がよければ hybrid を既定にする
- 画面の構成を整理する。将来のチャット(「聞く」)と興味の設定まで含めて、ナビゲーションを決める。[画面の構成](./32-week10-5-screen-structure.md)に、5 つのタブ、ビューの定義、アプリ名(Misura)までを記録した
- UI のデザインを詰める。[UI のデザイン](./33-week10-5-ui-design.md)に、色、書体、アイコン、アプリのアイコン、今日、記録、チャット、ビューの画面を記録した。ビュー(一覧、新着、中身、メニュー)と設定の画面、今日の「ひとこと」、ログイン、ダイジェストとニュースの中身、記録の詳細、検索の結果、初回起動と空の状態、エラーなどの状態の決まりまで決めた。UI のデザインは、これで決まった
- 本番の embedding を 256 次元に上げる(評価で、semantic の Recall@5 が 0.477 から 0.814 に上がることを確かめた)

完了条件:

- 現行の分類と route の baseline レポートがある
- 検索の 3 方式の比較レポートがあり、既定の方式を数字で説明できる
  - 結果と判断は、[Week 10.5 の文書](./30-week10-5-evaluation-and-hybrid-search.md#結果と判断)に記録している
- 画面の構成と見た目の設計が、決まっている([33](./33-week10-5-ui-design.md)、[画面一覧](./33-week10-5-ui-screens.html))。既存の画面への反映は、Week 10.6

## Week 10.6: 名前の切り替え、既存画面への UI の反映、SSO(2 週)

Week 10.5 で決めた設計を、デプロイの前に、既存の画面に反映する。新しい機能は足さない。置き換えと、ログインの方式の変更だけにする。デプロイの前に行う理由は、次の 3 つ。

- Week 12 の E2E が、ボタンの文言や画面の構造を使う。見た目をあとで変えると、E2E を書き直すことになる
- クラウドの資源(Vercel、Render、Supabase、Sentry、ドメイン、OAuth の同意画面)を、最初から新しい名前で作れる。あとで名前を変えると、作り直しや、環境変数の付け替えが出る
- 最初の公開の入口(ログイン)を、新しい見た目と、SSO にしておける

稼働は、週 10 時間のまま、約 20 時間。Week 11 以降は、2 週間後ろにずれる(バッファの 2 週間は、そのまま)。

範囲と、決めたこと(URL の構成、タブの状態、SSO の方式)は、[34](./34-week10-6-rename-ui-and-sso.md)。実装の計画は、[名前の切り替え](../superpowers/plans/2026-12-12-week10-6-rename.md)、[検索の重み](../superpowers/plans/2026-12-12-week10-6-search-weights.md)、[UI の反映](../superpowers/plans/2026-12-12-week10-6-ui.md)、[SSO](../superpowers/plans/2026-12-12-week10-6-sso.md)。ブランチは、機能ごとに `main` から作る。順番は、名前の切り替え(2 つのブランチと、リポジトリ名とディレクトリ名の変更)、検索の重み、UI の反映(2 つのブランチ)、SSO。検索は、画面から方式の選択を外す変更を、UI の反映の前に済ませるため、名前の切り替えの次に入れる。

**進み具合(2026-12-24 時点。マージ済みの PR と、コードから確認した):**

- 名前の切り替え: 内部の名前(パッケージ、環境変数の接頭辞、npm のスコープ、DB のロール)は、完了(#4 など)
- 検索の重み: 完了(#5)
- 既存の画面への UI の反映: 完了(#6 から #11)
- **SSO(Google と GitHub): 未着手。** ログインは、今も `signInWithPassword`(`apps/web/src/app/login/actions.ts`)。デプロイの前に要る。着手の順は、下の Week 11 の表の外に、別に決める
- この間に、予定にない作業を挟んだ: 保存した語によるキーワード検索(#12 から #23)。長い本文での精度と速さを、先に確かめる必要があったため([36](./36-keyword-search-evaluation-criteria.md)、[37](./37-stored-terms-keyword-search.md))

### 1. 名前の切り替え(Hibi から Misura へ)
順番は、次のとおり。内部の名前の変更は、機械的な作業なので、**画面の変更とは別の commit** にして、テストと CI が緑のままであることを、確かめながら進める。

1. 表示名: 画面の文字、`title`、メタデータ、CI の確認(`<h1>Hibi</h1>`)を、1 か所(定数)にまとめて、Misura にする
2. ドメイン: `misura.app` などを取る。遅くとも、SSO の設定(Google と GitHub の同意画面に、アプリ名とドメインを入れる)の前に取る
3. 内部の名前: 次を、1 つの作業で、そろえて変える
   - Python のパッケージ `hibi`(`apps/api/src/hibi`、import している約 108 ファイル、`pyproject.toml` の `hibi-api`、`justfile`、Dockerfile)
   - npm のスコープ `@hibi/web` と `@hibi/api-client`、ルートの `package.json`、`pnpm-lock.yaml`、`.github/workflows/ci.yml`
   - 環境変数の接頭辞 `HIBI_*`(設定の読み込み、`.env.example`、`docker-compose.yml`、`render.yaml`、CI、`scripts/`)
   - DB のロール `hibi_runtime` と `hibi_runtime_user`。適用済みの migration は書き換えず、新しい migration でロール名を変える(ロールの名前を変えても、付与した権限は、そのまま残る)。`supabase/roles.sql` と、`scripts/verify_migration.sh` も合わせる
   - `render.yaml` のサービス名(`hibi-api`)、Docker のイメージ名(`hibi-api`、`hibi-web`)
   - 文書: 現行の文書(スケジュール、設計方針、README、`CLAUDE.md`)は、Misura に直す。過去の評価レポートと、当時の経緯を書いた文書は、当時の名前のまま残す
4. GitHub のリポジトリ名: `KoheiSeki/hibi` を `misura` に変える(Settings から。古い URL は、自動で転送される)。ローカルの `origin` を、`git remote set-url` で付け替える。Vercel と Render は、変えたあとの名前で、つなぐ
5. ローカルのディレクトリ名: `~/dev/git/hibi` を `~/dev/git/misura` に変える。最後に、1 回だけ行う。影響するもの: Claude Code のプロジェクトの記憶と履歴(`~/.claude/projects/` の下の、パスから付いた名前のフォルダ。新しい名前のフォルダに、移す)、git の worktree(今は 1 つだけ)、エディタのワークスペース。リポジトリの中に、絶対パスを書いた箇所は、見つからなかった

### 2. 既存の画面への UI の反映(置き換えだけ)
- 色と書体: Primary などの値と、Shippori Mincho、Noto Sans JP に置き換える(`globals.css`、色が直接書かれている箇所)。[21-capture-visual.md](./21-capture-visual.md) の色の表を、新しい値に直す
- ヘッダー(マークと Misura)、アプリのアイコン(SVG から、各サイズの PNG)、ファビコン、PWA 用の maskable のアイコン
- タブバー: 5 つ(今日、記録、チャット、ビュー、設定)を、すべて出す。**未実装のものは、非活性にする**(薄くして、押せない。`aria-disabled`)。この週で使えるのは、今日、記録、ビュー(中身はダイジェストだけ)、設定(中身はアカウントと、Misura についてだけ)。非活性は、チャット、ビューの中のニュース、設定の中の記憶、自動実行、通知、使用量、削除したビュー、アカウント削除
- 画面の見た目: 今日、記録の一覧と詳細(日付の帯と、虫めがねの入口は、除く)、ダイジェスト(ビューの一覧の 1 行から開く)、アカウント(設定の中)、検索の欄(結果の見た目)
- エラー、読み込み中、見つからない、オフラインの帯を、決まり([33](./33-week10-5-ui-design.md))どおりに置き換える
- 文言: 状態は体言止め、「記録中」「記録に失敗」「もう一度記録する」、ボタンは動作そのまま
- 検索の欄(**完了**。API の `mode` の既定は hybrid、設定は `k=10`、重み 0.25。[30](./30-week10-5-evaluation-and-hybrid-search.md#hybrid-の重みの決定v2-2026-12-12)): 方式の選択(ラジオボタン)を外す。既定の方式は **hybrid**([32](./32-week10-5-screen-structure.md#検索の既定の方式)。固有名詞を拾えないリスクを避けるため)。今の等しい重みでは、言い換えの質問で semantic より下がる(Recall@5 は 0.741 対 0.814)ので、重みを決める作業を、この項目に含める
  - 検索の評価データに、固有名詞(人名、店名、地名など)を狙った質問を足す(いまは 32 問)
  - RRF の `k` と、keyword の重みを、増やした評価データで比べ、既定の設定を決める(候補: `k=10`、重み 0.5)。評価データに合わせた調整にならないよう、質問を足してから動かす
  - 決めた設定を、本番の既定にして、レポートを `docs/ai/reports/` に残す

この週に含めないもの(新しい機能や、API の変更が要るため):
- 記録の日付の帯(JST の 1 日分の取得と、日付ごとの有無の API が要る。出来事の日時の列も要る)
- 今日の「ひとこと」(新しい種類の記録)
- チャット、ビューの作成、興味とニュース、通知、記憶、自動実行、使用量
- アカウント削除(API と、データの削除の設計が要る)

### 3. SSO(Google と GitHub)
- Supabase Auth の Google と GitHub の OAuth を使う。ログイン画面は、[33](./33-week10-5-ui-design.md) のとおり(ボタンは 2 つ、パスワードの欄はなし)
- 許可するメールアドレスだけにする(サインアップを無効にして、管理側でユーザーを作るか、許可リストで拒否する)。許可されていないアカウントは、「このアカウントでは利用できません」を出す
- GitHub は、メールアドレスを非公開にしている場合があるため、確認済みのメールアドレスを取る設定にする。Google と GitHub で、同じメールアドレスのアカウントが、別々に分かれないようにする
- パスワードのログイン(`signInWithPassword`)は、画面から外す。開発用と E2E のために残すかは、この項目の最初に決める
- Google Cloud の同意画面と、GitHub の OAuth App に、アプリ名(Misura)とドメインを入れる
- 認可の契約([12](./12-week2-auth-failure-contract.md))は、そのまま保つ。ログインの失敗と、インフラの障害は、別の文言にする

完了条件:

- 既存の画面が、設計([33](./33-week10-5-ui-design.md)、[画面一覧](./33-week10-5-ui-screens.html))の見た目と文言になっている
- アプリの表示名が 1 か所(定数)にあり、画面の文字としての「Hibi」が、現行のコードに残っていない
- 内部の名前(パッケージ、環境変数、DB のロール、GitHub のリポジトリ名、ローカルのディレクトリ名)が、Misura に変わり、テストと CI が緑
- 未実装のタブと行が、非活性で、押せない
- Google と GitHub でログインでき、許可されていないアカウントは、拒否される
- パスワードの入力欄が、ログイン画面にない

## Week 11: 本番運用品質とデプロイ

**2026-12-21 の変更:** 学習が目的で、費用を抑えたいため、**デプロイ(Vercel、Render、Supabase production)は、当面見送る。** この週の、デプロイを前提にしない項目(構造化ログ、request ID の伝播、Sentry、health check、rate limit と AI の費用の上限、RLS、AI 使用量の記録)は、ローカルで進める。デプロイと、デプロイ先での測定は、提出の時期に合わせて行う。詳細は [38](./38-production-infrastructure.md) の 6 と [40](./40-second-opinion-response.md)。LLM、AI エージェント、LangGraph の学習は、デプロイを待たずに始める。

### 進み具合と、これからの順序(2027-01-01 時点)

番号は、[38](./38-production-infrastructure.md) の 6 の表の「順」。詳細(ブランチの案、先に要るもの)は、38 を見る。

**完了:**

| 順 | 作業 | 状態 |
| --- | --- | --- |
| 0、1 | 運用の手順と、インフラ構成の決定 | 完了(#23、#24) |
| 2b | プーラー(セッションモード)に対応する DB 接続。engine の作成と終了を、起動と終了に結ぶ | 完了(#25。ローカルのプーラーで確認) |
| 2b2 | トランザクション境界の見直し。capture と digest の job を、短い transaction に分け、AI の呼び出しを接続の外に出す。Redis が空でも、回復する | 完了(#26、#27、#28。実際の worker で、capture と digest の両方を確認。[42](./42-guide-short-capture-transactions.md)) |
| 2c | RLS(ロールの分離、`set_config`、policy、分離のテスト) | 完了(#30、2026-12-25。api は RLS が効くロール、worker は迂回するロール。api は、実際に起動して確認した。**worker の実機の確認は、未確認**。[43](./43-guide-row-level-security.md)) |
| 2 | `/health/live` と `/health/ready` | 完了(#31、2026-12-25。live は依存を見ない 200、ready は DB に `select 1` を流して 200 か 503。OpenAPI には出さない。CI の smoke test に、live の 200 と ready の 503 を追加。DB を止めた実機の確認は済み(live 200、ready 503)。**Render の health check の振る舞いは、未確認**。[44](./44-guide-health-endpoints.md)) |
| 3 | JSON 構造化ログ、request ID と trace ID | 完了(#32、2026-12-26。api と worker の全ログを、1 行 1 JSON、camelCase で出す。`requestId` と `traceId` を、middleware で決めて、リクエスト中の全てのログに付ける。`request_completed` を 1 行出し、uvicorn のアクセスログは止めた。標準の logging のログも、同じ形。秘密の項目は、`[redacted]`。api は、実際に起動して確認した。**worker の起動の実機の確認(arq)と、Render のログ検索は、未確認**。[45](./45-guide-structured-logs.md)) |
| 3b | Correlation ID を job に伝播 | 完了(#33、2026-12-26。outbox の行に `request_id` と `trace_id` を持たせ、relay が job に渡し、worker の job のログに、api と同じ `requestId` と `traceId` が付く。定期バッチは、実行ごとに `traceId` を作る。api と worker を実際に起動して確認した(`process_capture_job` を worker のロールで実行、`Retry` の後も ID が残る)。**旧い worker と新しい relay の入れ替え時の失敗と、Render のログ検索は、未確認**。[46](./46-guide-correlation-id.md)) |
| 4 | 利用者ごとの rate limit(1 分と 1 時間あたり。`limits` + Redis) | 完了(#34、2026-12-28。13 の経路に、利用者ごとの回数の上限(`capture_create` 毎分 10・毎時 200、`ai_retry` 毎分 5・毎時 60、`search` 毎分 30・毎時 600、`default` 毎分 120)。超えると、429 と `Retry-After`。Redis が使えないときと、0.3 秒を超える遅れは、通して `rate_limit_unavailable` を記録(fail-open)。依存は `limits[redis]`(`implementation="redispy"`)。検索は、api が AI を同期で呼ぶので、対象に足した。api を実際に起動して確認した(11 回目が 429、Redis に繋がらなくても通る)。1 回の検査は、ローカルで 1 ms 前後。画面での設定は済み(OpenAI の hard limit と spend alert、Jev の月の上限は 5 ドル)。Vercel の rate limit は、デプロイのあと。**未確認:** 本番の Redis での往復の時間、Redis を再起動したあとの再接続、Capture 1 件あたりの AI の費用。[47](./47-guide-rate-limit.md)) |
| 4c | 聞き返しへの返信(thread)。2 つの PR(DB、api、worker と、web の画面) | 完了(#35、#36、2026-12-29。返信は、記録にぶら下がるメッセージとして保存する(新しい表 `capture_messages`。RLS 付き)。元の本文と返信を合わせて記録し直す。聞き返しは複数回で、上限 3 回。返信は 500 文字まで。`clarification_text` の列は残した。画面は、記録の詳細に、やり取りと返信欄を出す。409 と 429 の文は、web の全ての操作で共通。ローカルで、fake の AI で、返信、409、3 回の上限を、api と画面の両方で確かめた。返信しても、ほぼ同じ聞き返しが返る問題は、聞き返しの指示に目的(種類を決める)を書いて直した(48 の 9-3)。返信に書いた日時や金額がピックアップに入らない問題も直した(#38、#39、2026-12-30。予定の日時と支出の金額を、AI が本文と返信から読み取り、必要なのに無いときは聞き返す。モデルは `gpt-6-luna`。[49](./49-guide-scenario-dates-and-amounts.md))。「歯医者」のように日の無い予定も、分類の基準を `capture-classify-v2` にして、日付を聞くようにした(#40。[記録](../ai/jev-questions.md))。200 文字を超える本文が、予定、支出、買い物に分類されると、保存に失敗する問題も直した(題を 200 文字で切る。#41、2026-12-30)。記録、詳細、今日、ダイジェストの操作は、通信が切れても画面全体のエラーにせず、文を出して入力を残す(`callAction`。#42、#43、2026-12-30)。**残り:** 詳細の view の、残りの分割(本文、ピックアップ)。**未確認:** 再分類の費用と時間、429 の文の画面での表示、返信で route が決まったあとの、やり取りとピックアップが並ぶ画面。[48](./48-guide-capture-replies.md)) |
| 4d | 検索の AI の呼び出し(検索語の embedding)を、transaction の外に出す。worker の job(2b2)と、同じ決まりにそろえる | 完了(#44、2026-12-30。検索語の embedding を作ってから、session を開く。順番は、新しい `CaptureSearcher` が決める。`CaptureService` は AI を呼ばない。ローカルの DB で、embedding の間に持つ接続が 0 本なことを確かめた(AI は fake)。本物の AI と、画面からの検索も、2026-12-31 に確かめた。[51](./51-guide-search-transaction.md)) |
| 4b | AI 使用量の記録と、profile の表示、上限での停止(3 つの PR) | 1 つ目(記録)は完了(#45、2026-12-31。AI の API を 1 回呼ぶごとに、`app.ai_usage_events` に 1 行残す(RLS 付き)。処理が失敗しても残り、使用量の保存に失敗しても、処理は続ける。本物の AI で、記録 1 件と検索 1 回の 4 行を確かめた。**未確認:** 聞き返しと振り返りの要約の、本物の応答。[50](./50-guide-ai-usage.md))。2 つ目(表示)も完了(#46、2026-12-31)。月の上限は 3,000 回。[52](./52-guide-usage-display.md)。3 つ目(上限での停止)も完了(#50、2027-01-01)。記録の整理だけを止め、翌月 1 日に自動で行う。ローカルの画面と DB で、AI を呼ばずに `on_hold` になることを確かめた。**未確認:** 実際に月が変わったときの再開、上限での週の振り返り(本物の worker)。[55](./55-guide-usage-limit.md) |
| 5 | Sentry(web、api、worker)と、release の識別子。2 つの PR(api と worker、web) | 1 つ目(api と worker)は完了(#48、2026-12-31。[53](./53-guide-sentry-api-worker.md))。本物の Sentry に届くことも確かめた。送るのは、想定外の 500 と、job の最後の失敗だけ。記録の本文は送らない。trace と replay は入れない。2 つ目(web)も完了(#49、2027-01-01。[54](./54-sentry-web.md))。本物の Sentry に届くことも確かめた。source map と commit SHA は、デプロイのときに入れる |
| 5c | `/health/pipeline` と、worker の定期実行からの連絡(Sentry の cron monitor) | 完了(#51、2027-01-01)。全利用者の滞りを、集計だけを返す DB の関数で読む。Sentry の 2 つの監視の設定は、デプロイのとき。**未確認:** Sentry への実際の連絡、worker を止めたときの 503(実機)。[56](./56-guide-pipeline-health.md) |
| 5d | 配送した後に job が失われた Capture を、`recover_stalled_work` が拾う(5c の設計で見つかった漏れ) | 完了(#52、2027-01-01)。10 分より前から `pending` で、配送待ちの outbox が無いものも、次の世代でやり直す。**未確認:** 本物の Redis を空にしての復旧(本番の前に、ステージングで試す)。[57](./57-guide-recover-lost-captures.md) |

**進行中:**

| 順 | 作業 | 状態 |
| --- | --- | --- |
| 5b | LangSmith(AI の呼び出しの trace) | 進行中(`feat/langsmith`)。本文は、手元で設定したときだけ送り、本番では送らない(2027-01-01 に決定)。[58](./58-guide-langsmith.md) |

**これから(ローカルで進める。デプロイを前提にしない):**

| 順 | 作業 | ブランチの案 | 先に要るもの |
| --- | --- | --- | --- |
| C1 | **「Misura に聞く」チャット(LangGraph)。** 自分の記録について答えるエージェントを、LangGraph のグラフで作る。道具は、既存の検索(hybrid)、Today、ダイジェスト。データを変える操作は、確認を挟む(「Phase 14 の後」の 1) | `feat/chat-langgraph`(ガイドは、着手の前に書く) | 2c、4、4b、5b |

進める順番は、**2、3、3b、4、4c、4d、4b、5、5c、5d、5b、C1**(5d までと、2c は完了。5b が進行中。4c に残る画面の分割は、急がない)。5c は、2 と 5 のあと。C1 は、新しい表を RLS 付きで作る(2c)、利用者ごとの rate limit と AI 使用量の記録(4、4b)、AI の呼び出しの trace(5b)のあとに着手する。チャットは AI の呼び出しが増えるので、費用の上限と記録が、先に要る。見積もりの時間は、各作業のガイドを書くときに出す(未確認)。

**後ろにずらす(デプロイの時期。提出の時期に合わせる):**

| 順 | 作業 |
| --- | --- |
| 6 | `render.yaml` に、worker、Redis、環境変数、health check の経路を足す |
| 7、7b | Supabase production に migration とロールを適用する。バックアップ(`pg_dump` を暗号化して R2 へ)と、復旧の演習。**招待の前に要る** |
| 8、9、9b、10 | api と worker を Render へ deploy する。デプロイ先で測る。Redis を空にして、復旧を試す。サイズと数を決める |
| 11 | web を Vercel へ deploy する。OAuth の redirect と CORS の origin を、本番のドメインに合わせる |
| (5、5c の残り) | Sentry の 2 つの監視(uptime と cron)を設定し、通知が届くことを確かめる([56](./56-guide-pipeline-health.md) の 4)。web の source map と、release の commit SHA を入れる([54](./54-sentry-web.md)) |
| (Week 10.6 の残り) | SSO。デプロイの前に要る |

**未確認(デプロイのときに確かめる):** 本番の Supabase で、BYPASSRLS のロールを作れるか([43](./43-guide-row-level-security.md) の 3-2。作れないときの代案も、そこにある)。あわせて、worker を `misura_worker_user` で動かし、Capture が `completed` まで進む確認も、残っている(api は確認済み)。

**LangGraph の扱い(2026-12-24、本人が決定):** 別の題材で先に学ぶのではなく、**チャット(C1)の中で使う**。設計と学習を一緒にして、本体への取り込みでの作り直しを避ける。そのぶん、始まりは、4、4b、5b のあとになる。LLM、AI エージェントの学習そのもの(論文、公式文書、小さな試し書き)は、デプロイを待たず、並行して進めてよい。ただし、リポジトリには、C1 の着手まで入れない。

**LangGraph について、確かめたこと(2026-12-24、使い捨ての環境で):**

- Python 3.14 で、`langgraph` 1.3.6 の最小のグラフ(1 ノード)が動いた
- `langgraph-checkpoint-postgres` 3.3.0 は、**psycopg 3 を使う**(このプロジェクトは `asyncpg`)。`psycopg[binary]` を足さないと、`libpq` が無く、import に失敗する。`psycopg[binary]` を足せば、`AsyncPostgresSaver` を import できた
- つまり、C1 のガイドで決めることがある。(a) 会話の状態の保存に、LangGraph の checkpointer(psycopg が増える。session モードのプーラーと、RLS の `set_config` との相性を、確かめる)を使うか、(b) 自前の表に、会話を保存して、グラフの状態は、そこから作るか。(c) 依存の増え方(`langchain-core` など)と、`requires-python` の制約を満たすかを、`uv lock` で確かめる(未確認。上の確認は、使い捨ての環境で、このリポジトリの lock ではない)
- チェックポイントの読み込みは、安全のため、`LANGGRAPH_STRICT_MSGPACK=true` を勧める記述がある(公式の記述。このプロジェクトでの扱いは、未確認)


Week 11 の、元の項目は、次のとおり。上の表は、これらを、作業の単位に分けて、順序と状態をつけたもの。

- JSON構造化ログを実装する
- request IDとtrace IDを伝播する
- SentryをWeb、API、Workerへ導入する
- `/health/live`と`/health/ready`を実装する
- rate limitとAIコスト上限を設定する
- WebをVercelへデプロイする
- APIとWorkerをRenderへデプロイする
- Supabase productionを構築する
- 本番の資源(Vercel、Render、Supabase、Sentry)を、Misura の名前と、取ったドメインで作る。Google と GitHub の OAuth の、本番の redirect URL と、Supabase の許可する URL、CORS の許可する origin を、本番のドメインに合わせる
- migration、deploy、rollback手順を検証する
- 配備の順番は、**DB の migration を先に適用してから、API と Worker のコードを出す**。embedding を 8 次元から 256 次元に変える migration(`supabase/migrations/20261209120000_capture_embeddings_256.sql`)が、いちばん影響が大きい
  - この migration は、既存の embedding の行を、すべて削除してから、列を `vector(256)` に変え、check 制約を「次元は 256」「版は `capture-embed-v2`」にする。8 次元のベクトルは、256 次元に変換できないため
  - 順番を逆にして、新しいコードを古い DB に出すと、256 次元のベクトルが、`vector(8)` の列と check 制約に合わず、embedding の保存が失敗する。古いコードを、migration 後の DB で動かしても、8 次元のベクトルが合わず、同じく失敗する。どちらの組み合わせでも、保存に失敗する期間を、短くする(Worker を止めて、migration、コードの順に出し、すぐに Worker を再開する)
  - migration の直後は、embedding が空になる。意味検索は、embedding を作り直すまで、既存の記録を見つけられない。キーワード検索は、そのまま使える。最初の本番は、DB を新規に作るので、記録がなく、この影響はない
  - この migration は、元に戻せない(削除した embedding は、戻らない)。rollback は、backup からの復元か、embedding の作り直しになる。手順に、その旨を書く

完了条件:

- productionで主要フローが動作する
- Preview環境がproduction DBへ接続しない
- release SHAからログとエラーを追跡できる
- 256 次元の migration を、コードより先に適用した記録が残っている

## Week 12: 卒業判定・計測・文書化

- Playwrightで主要E2Eを実行する
- 認証・認可・API契約・migration・AI評価を全実行する
- Jev導入前後のp50を比較する
- LLM呼び出し回数、fallback率、コストを比較する
- `docs/ai/metrics.md`を作成する
- ER図、OpenAPI、runbook、脅威モデル、READMEを最終化する

完了条件:

- 14-A〜14-Gを証拠付きで判定できる
- 3つ以上の日常生活シナリオがproductionで動作する
- JevとLLMの責務分担を説明できる
- CIとE2EがGREENになる

## Week 13–14: バッファ

次の遅延・品質問題だけに使用します。

- Jev分類精度
- Supabase接続・権限
- Python 3.14依存関係
- Vercel/Render連携
- UIの重大な操作性問題
- 性能・セキュリティ・回帰不具合

新機能は追加しません。

## マイルストーン

- M1（Week 2）: 本番品質の土台と認証済みAPI契約
- M2（Week 4）: AIなしの非同期Capture MVP
- M3（Week 7）: Jev×LLMと3シナリオのE2E
- M4（Week 10）: 検索・優先度・ダイジェスト完成
- M4.5（Week 10.5）: 評価の baseline、hybrid 検索、画面の構成
- M4.6（Week 10.6）: 新しい名前と見た目、SSO のログイン
- M5（Week 12）: 本番公開・計測・卒業判定

## Phase 14 の後

Phase 14 の完了後は、次の順で拡張する。各段階の前に、週の文書(spec)と plan を作る。

| 順 | 内容 | 主な技術 |
| --- | --- | --- |
| 1 | 「Misura に聞く」チャット(上の C1)。自分の記録について答える。根拠の記録へのリンクを付け、データを変える操作は確認を挟む | **LangGraph(グラフ、tool calling、checkpointer、human-in-the-loop)**、SSE streaming、会話の保存、AI コスト上限、prompt injection 対策、task success rate の評価 |
| 2 | Memory Engine の最小構成。記録から事実・予定・好みを抽出し、重複を統合して、チャットの道具にする | 抽出、統合の job、reranking、検索の評価 |
| 3 | 推論の serving の比較。open-weight モデルを OpenAI 互換サーバーで動かし、商用モデルと比べて、処理ごとにモデルを選ぶ | 品質・latency・費用の計測、model routing |
| 4 | レシートの写真から支出を記録する | VLM、構造化抽出、Storage の署名付き URL |
| 5 | 興味のカテゴリと、ニュースのダイジェスト | 推薦、要約の正確さの評価、好みの学習、外部の文章の扱い |

## 週次の進め方

毎週、次の順番で進めます。

1. 週の完了条件を確認する
2. feature branchを作成する
3. failing testを先に作成する
4. 最小実装でテストを通す
5. lint、型検査、test、buildを実行する
6. Pull Requestをセルフレビューする
7. Previewまたはローカル環境で動作確認する
8. squash mergeする
9. 成果物、テスト結果、残リスク、次週スコープを記録する

## 遅延時に削る順序

2週間連続で遅延した場合は、次の順でスコープを削ります。

1. 任意の通知機能
2. 週次レビューの高度化
3. UI装飾と追加animation
4. 検索UIの高度なfilter

次は削りません。

- 認証・認可
- ユーザー分離
- 自動テストとCI
- クラウド公開
- Jev/LLM比較計測
- データ保護とエラーハンドリング
