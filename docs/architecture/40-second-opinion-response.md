# セカンドオピニオンへの回答

2026-12-21。本番構成([38](./38-production-infrastructure.md))に受けた、2 回のレビューへの回答。検討の過程は [39](./39-second-opinion-review.md)。この文書は、**何を受け入れ、何を決め、何を変えず、何が未決か**を、レビューの項目の順にまとめる。

確かめていないことは、「未確認」と書く。確かめたことは、コード、migration、公式の文書で、確認した。

## 1. 回答の要約

- **構成は変えない。** Modular Monolith と、api と worker の分離を維持する。マイクロサービス化と Kubernetes は、導入しない。レビューの結論と同じ。
- **運用の信頼性を足す。** 受け入れたのは、DB の側の分離(RLS)、バックアップと復旧の目標(RPO と RTO)、滞留の検知、利用者ごとの AI 使用量の記録、Correlation ID を job まで通すこと。
- **すでにあったもの。** worker の自動復旧、ジョブの状態、冪等性の守り、リトライと最大試行回数、Redis を正にしない設計。
- **変えない点(意図して、レビューの提案と違うもの)** は、6 節にまとめた。
- **利用の規模は、自分と少人数の知人(数人から数十人、招待制)。** 無料から最小のプランで始め、規模が増えたら見直す。

## 2. 優先的に確認したい設計課題への回答

| 優先度 | 対象 | 回答 | 状態 |
| --- | --- | --- | --- |
| 高 | 認証・認可 | api が JWT を JWKS で検証し、`user_id` は token から取る。**RLS を入れる**(3-1)。分離のテストを、全リポジトリのメソッドに足す | 決定。実装はこれから |
| 高 | Redis | outbox(DB)を正にし、Redis は配送。`recover_stalled_work` が復旧する。Render の Key Value の Free で始め、空にする試験をする(3-2) | 決定。試験はこれから |
| 高 | Outbox | 世代の守り、状態の条件付き更新、リトライ、上限が、すでにある。残る穴(AI の呼び出しの二重)は、上限までに収まるので許容(3-3) | 設計はある。テストの有無は未確認 |
| 高 | Rate limit | 層ごとに分ける。利用者ごとの制限は、アプリの中に、`limits`(非同期の Redis)で作る(3-4) | 決定。実装はこれから |
| 高 | コスト | AI の提供元の上限、利用者ごとの月の回数の上限、1 分あたりの rate limit、使用量の記録(3-5) | 一部は未決(6 節) |
| 中 | DB | Transaction Pooler を採用。`statement_cache_size=0` などで対応する(3-6) | 決定。**2026-12-22 に、セッションモードへ変更**(38 の 4-2)。prepared statement を切ると、往復が約 2 回増えるため |
| 中 | 監視 | Sentry、LangSmith、`/health/pipeline`(3-7) | 決定。実装はこれから |
| 中 | リージョン | Render と Supabase は Singapore。デプロイ先で測る(3-8) | 決定。未測定 |
| 中 | セキュリティ | CSRF、CORS、Cookie、秘密情報(3-9) | 確認した。Cookie の変更は検討中 |

## 3. 項目ごとの回答

### 3-1. 認証・認可

- **今の設計:** ブラウザは api を直接呼ばない。Next.js の Server Action が、Supabase のセッションの access token を取り出し、Bearer で api に渡す。api が、JWT を JWKS で検証し、`user_id` を、必ず検索条件に入れる。
- **レビューの推奨との対応:** Server Action の側でも token が無ければ api を呼ばない(確認した)。**認可は api が持つ**(Next.js の側の検査を、認可の代わりにしていない)。`user_id` を、リクエストのパラメータから信用しない設計(分離のテストで確かめる。未実施)。
- **DB の側の分離がなかった(新しい指摘として受け入れた)。** `app.*` の表に、RLS は無かった。`anon` と `authenticated` の権限は取り上げ、`misura_runtime` にだけ付与していたが、api のクエリが `user_id` を 1 つ忘れると、他の利用者の行が見える状態だった。
- **決定: RLS を入れる。**
  - **ロールを 2 つに分ける。** api 用(`misura_runtime`)は RLS が効く。worker 用(新しく `misura_worker`)は RLS を迂回する(`BYPASSRLS`)。worker は、全利用者を横断して読む処理(`relay_outbox_events`、`recover_stalled_work`、`run_daily_digest`)を持つため。
  - **api は、トランザクションの先頭で `set_config('app.user_id', …, true)`。** トランザクションの中だけ有効なので、Transaction Pooler と相性が良い。設定が無ければ、行は 1 件も見えない(失敗の側に倒れる)。
  - **ポリシー:** `using (user_id = current_setting('app.user_id', true)::uuid)`。8 つの表(`profiles`、`captures`、`outbox_events`、`capture_scenarios`、`capture_embeddings`、`digest_reports`、`capture_term_sets`、`capture_terms`)は、すべて `user_id` を持つ(migration で確認した)。新しい表は、最初から RLS 付きで作る。
  - **多重の防御:** アプリの `user_id` の条件と、分離のテストも残す。
- **確認した(2026-12-21):** ローカルの Supavisor(transaction モード)で、custom ロールの接続が動く(ユーザー名は `[ROLE].[tenant の id]`。[41](./41-guide-db-connection-for-pooler.md) の 8 節の E2)。本番のプーラーは、デプロイの時期に確かめる。**未確認:** RLS の下での検索の性能(実装後に再測定する)。

### 3-2. Redis と永続化

- **Redis をジョブの唯一の保存先にしない(レビューの推奨のとおり)。** outbox は DB にあり、正。enqueue に失敗した行は `pending` のまま、5 秒ごとの cron で再送される。enqueue 済みの job が Redis から失われても、`recover_stalled_work` が、**10 分動かない `pending` と `processing` を、5 分ごとの実行で拾い直す**(世代を上げて、outbox に積み直す)。
- **最悪の遅れ:** Redis が空になっても、10 分から 15 分の遅れで、Capture の処理が再開する。
- **訂正(2026-12-21)と、その解消(2026-12-24):** 以前は、`processing` が他から見えず、Redis が空になると Capture が `pending` のまま残った。トランザクションを、claim、AI の呼び出し、complete に分けて、解消した([42](./42-guide-short-capture-transactions.md))。ローカルの統合テストで確かめた。実際の worker での試験は、まだ。
- **残っている漏れ(2027-01-01):** 上の解消は、`processing` になった後だけに効く。配送した後、始まる前の job と、再試行を待つ job は、Capture が `pending` なので、Redis から失われると、`recover_stalled_work` が拾わない。気づく仕組みは 5c で入れた([56](./56-guide-pipeline-health.md))。直すのは 5d([57](./57-guide-recover-lost-captures.md))
- **決定: Render の Key Value の Free で始める。** 利用者がごく少数で、無料の範囲で始める方針のため。
  - Free は、データがメモリだけ。25 MB、接続 50、workspace に 1 つ。再起動と停止で消える。Render が、いつでも再起動しうる。
  - 有料(月 10 ドルほど。二次情報)は、ディスクへの永続化が既定で有効(1 秒ごと)。
  - **有料に切り替える条件:** 再起動が頻繁で遅れが目立つ。25 MB か 50 接続の上限に当たる。遅れを数秒にしたい。
- **本番の前の試験(未実施):** ステージングで Redis を空にし、`pending` と `processing` の Capture が、すべて `completed` になることを確かめる。`/health/pipeline` が滞留を検知することも、あわせて確かめる。
- **Upstash の無料の枠は使わない。** arq は、キューを 0.5 秒ごとに確認する(既定値)。1 か月で約 500 万回のコマンドになり、月 50 万の枠を大きく超える(既定値からの計算。実測は未実施)。

### 3-3. Outbox の重複実行、再試行、冪等性

レビューのとおり、Outbox を使っても Exactly Once にはならない。次の対応が、すでにある(コードで確認した)。

| 推奨 | 現状 |
| --- | --- |
| 重複実行: worker 側で冪等性 | `claim_capture`(以前は `process_capture`)が、世代の違い、完了済み、失敗済みなら `None` を返し、job は何もせず終える。`pending` から `processing` への更新(条件付きの 1 文)に成功した 1 回だけが進む。完了の書き込みは、世代を条件に持ち、復旧のあとに遅れて終わった古い worker の結果は捨てられる。embedding は、同じ本文なら作り直さない |
| リトライ: 指数バックオフ | arq の `max_tries` と、retry の間隔(`jobs/retry.py`) |
| 最大試行回数 | `max_tries` で上限がある |
| 失敗ジョブ: Dead Letter 相当 | `captures.status = 'failed'` が、その役割。最終の試行で失敗したものは、Sentry に送る(予定) |
| ジョブ状態 | `pending`、`processing`、`completed`、`failed` が DB の列にある |
| worker 停止: processing の回収 | `recover_stalled_work`(3-2) |

- **残る穴:** worker が AI(Jev、LLM)を呼んだあと、complete の前に止まると、同じ AI の呼び出しが繰り返される。`process_capture_job` は、claim(commit)、AI の呼び出し、complete の順で、transaction を分けている(2026-12-24)。止まると、行は `processing` のまま残り、`recover_stalled_work` が `pending`(世代 +1)に戻して拾い直す。結果は同じだが、AI の費用が二重にかかる。(2026-12-21 の訂正: 当時は、AI の呼び出しが、DB のトランザクションの中にあった。[42](./42-guide-short-capture-transactions.md))
- **判断: 許容する。** 試行回数に上限があるので、二重の費用は、その上限までに収まる。AI 使用量の記録(3-5)で、二重の呼び出しも見える(`processing_generation` を記録する)。
- **未確認:** 重複した job が来ても結果が変わらないことを、テストで確かめているか。無ければ足す。

### 3-4. Rate limit

層に分けて、無料の機能を使えるところは使う。

| 守るもの | 使うもの | 費用 |
| --- | --- | --- |
| ネットワークの攻撃(L3、L4) | Render の組み込みの DDoS 対策 | 無料 |
| web の入口の、大量のリクエスト | Vercel Firewall の rate limit(Hobby は 1 つまで。方式は fixed window。閾値の上限は未確認) | 無料 |
| 利用者ごとの回数 | api に、`limits`(非同期)と自分の Redis。認証のあとの `user_id` を key にする | 追加の費用なし |
| WAF | Cloudflare。ただし、**独自のドメインを取るまで使えない**(`vercel.app` と `onrender.com` の前には置けない) | 保留 |

- **ライブラリ: `limits` を直接使う。** `slowapi` は、エンドポイントの非同期には対応するが、保存先(Redis)との通信が同期で動くため、外した。
- **窓と数字(使い始めの値。使用量を見て調整する):** fixed window で、1 つの経路に、1 分と 1 時間の 2 つ。
  - Capture の作成: 毎分 10、毎時 200
  - AI を呼ぶその他(再試行、要約の生成など): 毎分 5、毎時 60
  - 読み取り: 毎分 120(web が、処理中の Capture を 3 秒ごとにポーリングするため、緩める)
- **カウンターの揮発:** 短い窓のカウンターは、Redis が空になっても、数分で元に戻るので、実害がほぼ無い。

### 3-5. コスト

- **AI の提供元の上限:**
  - **Jev:** 管理画面に、組織の月の上限がある(超えると、組織全体の API を止める。超過は最大 10 分)。workspace と rate limit の項目もある。**本番用の workspace を作り、そこに上限を設定する。** 開発と評価は、別の workspace にして、本番の予算を食わない。
  - **OpenAI(使う場合):** project の月の上限に「Enforce a hard limit」を ON にする。超えると 429 で止まる。spend alert も設定する。
- **最大の費用の見積り:** 1 日の最大の費用 = 1 分あたりの上限 × 1,440 分 × Capture 1 件あたりの費用。上限の数字は、この式で、許せる範囲に収まるように決める。
- **429 の扱い:** 提供元の上限(429)は、「低 confidence」と同一視しない。
- **利用者ごとの月の上限(回数):** 既存の UI の設計(設定の「使用量」)に、今月の割合、回数と上限、80% での通知がある。上限は、**月ごとの回数**で、サーバーの設定による(全員同じ値。例の 3,000 回は仮)。
- **利用者ごとの AI 使用量の記録(レビューの B を受け入れた):** `app.ai_usage_events` に、呼び出しごとに 1 行。`provider`(jev、llm、embedding)、`operation`、`model`、`outcome`、`call_count`、入力と出力のトークン数、`processing_generation`、`request_id`。Jev は、課金の単位が入力トークン数なので、入力トークン数を保存する。profile の画面に、usage として表示する。
- **書き込みのタイミング:** AI を呼んだ直後に、短い別のトランザクションで書く。完了の更新と同じにすると、途中で止まったときに記録が消える。
- **必要な変更:** `CallUsage`(トークン数)を返すのは、分類の 2 つ(Jev、LLM)だけ。確認質問、振り返りの要約、embedding の 3 つの port は、トークン数を返さない。戻り値に、使用量を足す。
- **単価と費用:** レビューの B にある「日次、月次の推定費用」は、今は作らない(6 節)。

### 3-6. Transaction Pooler

レビューの確認項目に、次のとおり回答する。

| 確認項目 | 回答 |
| --- | --- |
| Prepared Statements の制限 | `statement_cache_size=0`(asyncpg)。SQLAlchemy の dialect の cache も確認する |
| セッション状態への依存 | 今のコードは、トランザクションをまたぐ状態を使っていない(advisory lock、`SET`、`LISTEN`/`NOTIFY` が無いことを確認した)。`FOR UPDATE SKIP LOCKED` は、トランザクションの中で完結するので問題ない |
| 接続単位で保持する設定 | RLS の `app.user_id` は、`set_config(…, true)` で、トランザクションの中だけ有効にする |
| トランザクション外の DB 操作 | api と worker の両方で、接続方式とトランザクション境界を確認する。AI の呼び出しは、トランザクションの外に出した(2026-12-24。`process_capture_job` と `generate_digest_report_job`。[42](./42-guide-short-capture-transactions.md))。api の検索で、SQL のあとに検索語の embedding を作る点は、残っている(42 の 3-8) |
| migration | Pooler を通さず、直接の接続かセッションモードで流す |
| プール | 小さいプール(1 プロセス最大 5 接続、`pool_pre_ping`)。2026-12-22 の変更で、セッションモード |

- **確認した(2026-12-21):** ローカルの Supavisor(transaction モード)で、既定の設定は失敗し(180 件中 130 件)、`statement_cache_size=0` などの設定で成功することを確かめた([41](./41-guide-db-connection-for-pooler.md) の 8 節)。本番のプーラーは、デプロイの時期に確かめる。

### 3-7. 監視とログ

**道具と役割(レビューの推奨のとおり、分ける):**

- **Sentry:** アプリケーションのエラー(web、api、worker)、uptime monitor(無料で 1 つ)、cron monitor(無料で 1 つ)。アラートは、メールで受ける。4xx は送らない。
- **LangSmith:** AI の呼び出しの trace。**本番は、入力と出力を隠し**(`hide_inputs`、`hide_outputs`)、遅さ、失敗、モデル、使用量だけを送る。利用者の本文を、外部(米国)に出さないため。無料の枠(月 5,000 trace、保存 14 日)は、導入の前に、公式の価格表で確かめる。

**滞留の検知(レビューの「Worker、Redis の障害検知」への回答):**

- **問題:** Sentry は、プロセスが静かに止まると、何も送ってこない。Redis か worker が止まっても、api は動くので、Capture が `pending` のまま溜まる。
- **`/health/pipeline`(新設。Render の health check には使わない):** outbox の最古の `pending` の経過時間と、長く `pending` か `processing` のままの Capture の数を返す(`pending` は 2027-01-01 に追加。[56](./56-guide-pipeline-health.md))。閾値を超えたら 5xx。worker、Redis、arq のどれが止まっても、outbox が溜まるので、**原因を問わず、DB だけで検知できる**。api が落ちていても、失敗になる。
- **Render の health check に使わない理由:** 異常のたびに api が再起動されても、直らないため。
- **Sentry の uptime monitor** を `/health/pipeline` に向ける。**cron monitor** には、worker の定期実行(`recover_stalled_work`)が check-in する(2027-01-01 に変更。`relay_outbox_events` は 5 秒ごとで、Sentry の最短の 1 分より細かい)。どちらも、無料の枠(各 1 つ)に収まる。uptime の間隔は、1 分から 1 時間で選べる。

**レビューの監視項目への対応:**

| 対象 | 方法 |
| --- | --- |
| API(リクエスト数、エラー率、p95) | Sentry。p95 は、必要になったら、ログの `durationMs` から調べる |
| Worker(処理時間、失敗数、Queue 滞留) | `/health/pipeline`、Sentry(最終の失敗) |
| Redis(メモリ、接続数、Queue 長) | Render の管理画面。滞留は `/health/pipeline` |
| PostgreSQL(接続数、CPU、クエリ時間) | Supabase の管理画面 |
| LLM(トークン数、費用、遅さ) | `ai_usage_events`、LangSmith |
| Jev(回数、費用、遅さ) | `ai_usage_events`(入力トークン数)、Jev の管理画面 |

**ログ:** 集約サービスは、今は入れない。Render は、Hobby で 7 日間保持する。Vercel の Hobby は、1 時間という情報がある(公式の記述は未確認)ので、web のエラーは Sentry に頼る。Prometheus などは作らない。

**Correlation ID(レビューの推奨を受け入れた。定期バッチも含む):**

- 今は、`request_id` が api の middleware で付くだけで、**job には渡っていない**(コードで確認した)。
- REST から作る job は、outbox の行に `request_id` を持たせ、enqueue の引数と、job のログの文脈に渡す。
- **REST を経由しない定期バッチ**(`relay_outbox_events`、`run_daily_digest`、`recover_stalled_work`)は、**実行ごとに `runId` を作る**。復旧で積み直した job は、元の `request_id` を引き継ぎ、復旧した実行の `runId` も残す。
- 業務のキー(`captureId`、`digestReportId`)を、すべてのログに付ける。ID が途切れても、Capture ID で追える。
- `x-request-id` を、クライアントの値のまま受けているので、長さと文字種を制限する(ログの汚染を防ぐ)。

### 3-8. リージョンと体感の遅れ

- **決定: Render も Supabase も Singapore。** Render には東京が無い(リージョンは、Oregon、Ohio、Virginia、Frankfurt、Singapore で、作成時に決まる)。api と DB を同じリージョンに置き、往復を数 ms の見込みにする。Vercel の関数は `sin1`(既定は米国東部)。
- 利用者(日本)から api までの距離は、約 70 ms の見積り。**未測定**。デプロイ先で測る。
- **インスタンス:** api と worker を、Render の Starter で 1 台ずつ(月 7 ドルずつ、計 14 ドル)。worker には Free が無い。Free の web service は、15 分操作が無いと止まる(cold start)ので、api には使わない。サイズは、デプロイしてメモリを測って決める(辞書で約 74 MB 増える。macOS での測定)。
- **ほかの案も比べた:** Fly.io(東京あり。月 9〜11 ドルほど)、Railway、Cloud Run、Oracle の Always Free、AWS(EC2、Lightsail)。月 14 ドルとの差は、数ドルで、移行(リージョンの見直し、deploy の作り直し)のコストが大きい。Lightsail と EC2 は、独自のドメインが要る(HTTPS の証明書のため)。**現時点では、Render のまま。** デプロイそのものを当面見送るので(8 節)、インスタンスの最終の判断も、デプロイの時期まで保留する。

### 3-9. セキュリティ

- **CSRF:** web の Next.js は 16.3.6。Server Action の Origin の検証を迂回する既知の脆弱性(CVE-2026-27978。16.0.1 から 16.1.7 の手前)は、この版では修正済み。`allowedOrigins` は設定せず、同じ origin だけを許す。Origin が無い要求は、警告付きで通る仕様だが、認可は api が持つので、Next.js の検査に頼っていない。追加の対応は、要らない。
- **Server Action は公開の HTTP エンドポイントとして扱う(レビューのとおり)。** token が無ければ api を呼ばない。token があれば Bearer で渡し、api が検証する。
- **Cookie:** Supabase の Cookie は `SameSite=Lax`(既定)。`httpOnly` は、既定で `false`(ブラウザ側のクライアントが読むため)。ブラウザ側のクライアントは、どこからも使われていないので、`true` にできる見込み。**変更は検討中**(`lib/auth/server.ts` と `lib/auth/proxy.ts` の `setAll`)。変更後、ログイン、ログアウト、セッションの更新を手で試す。
- **CORS:** web から api の呼び出しは、Vercel のサーバーからだけなので、効かない。api の設定は、ブラウザから直接呼ぶ場合のために残っている。
- **秘密情報:** Render の画面から設定する(`sync: false`)。リポジトリに値を入れない。api と worker で重なる値は、environment group で共有するか、2 か所に設定するか、未決。
- **api への直接のアクセス:** `onrender.com` の URL は、誰でも叩ける。JWT が無い要求は、検証で弾き、重い処理には届かない。

## 4. 追加したい設計への回答

| 提案 | 回答 |
| --- | --- |
| A. worker の自動復旧 | `recover_stalled_work` がある(`processing` のまま 10 分動かないものを、5 分ごとに拾い直す)。**ただし、今の実装では、`processing` が他から見えないため、効かない場合がある**(3-2 の訂正)。トランザクションを分けて直す。滞留の監視(`/health/pipeline`)を足す |
| B. AI 使用量の管理 | **受け入れた**(3-5)。日次と月次の推定費用は、今は作らない(6 節) |
| C. バックアップと復旧(RPO と RTO) | **受け入れた。** 下の 4-1 |

### 4-1. バックアップと復旧

- **目標: RPO 24 時間、RTO 8 時間。** 一般的な目安で、数人から数十人の日常の記録のアプリに合わせた。最初は利用者がごく少数なので、**無料の範囲で対応する**。
- **Supabase の Free:** 自動のバックアップが無い。1 週間ほど DB の操作が少ないと、project が止まる(pause)。DB の上限は 500 MB(語の表が大きくなるので、サイズを測る)。Pro は日次のバックアップを 7 日分。PITR は有料の追加機能で、この規模には見合わない(見送り)。
- **案 A(採用):** GitHub Actions の定時実行で、毎日 `pg_dump` し、暗号化して、Cloudflare R2 に置く(無料の枠 10 GB、取り出し無料)。保持は、毎日分を 7 日、毎週分を 4 週。dump は個人の記録を含むので、`age` などで暗号化し、鍵はリポジトリの外に別に保管する。
- **復旧の演習:** 招待の前に 1 回。Free は active な project を 2 つまで持てるので、2 つ目に dump を戻して、アプリが動くか見る。手順と所要時間を、運用の文書に残す(RTO の根拠になる)。
- **未確認:** GitHub Actions の無料の分数(公式の記載は月 2,000 分。単位が金額に変わったという二次情報がある)。GitHub の runner から Supabase への接続: 直接の接続は IPv6 のみ(IPv4 には、有料の add-on)と、公式の文書で確認した。**session モードのプーラー(IPv4 で届く)を使う**。実際の接続は、未実施。
- **Redis の消失:** データの損失は無い(outbox が DB にある)。api と worker は、状態を持たず、git から作り直せる。RTO を決めるのは、DB の復旧。

## 5. 総合評価の項目への回答

| 評価項目 | レビューの評価 | 回答 |
| --- | --- | --- |
| 全体構成 | 良好 | 維持する |
| 認証・認可 | 良好、詳細確認が必要 | RLS を追加。分離のテストを足す |
| 非同期処理 | 良好、復旧設計を追加 | 復旧は、すでにある。滞留の監視を足す。空の Redis からの復旧を試す |
| DB 接続 | 良好、Pooler 制約に注意 | 3-6 のとおり。実装と、デプロイ先での確認 |
| 検索性能 | 実測結果から改善を確認 | stored_terms で、p95 が 5,000 件で 7.1 ms、20,000 件で 62.1 ms(基準は 100 ms と 500 ms)。scan は、基準を超えた。hybrid 全体の p95 は未測定。RLS を入れたあとに、再測定する |
| コスト管理 | 未完成 | 3-5 のとおり。提供元の上限、利用者ごとの回数、rate limit、使用量の記録。一部は未決 |
| 運用・監視 | 未完成 | 3-7 のとおり。滞留の検知、Sentry、LangSmith、バックアップ |

## 6. 意図して、レビューの提案と違うこと

1. **推定費用の管理(B の日次、月次の推定費用)は、今は作らない。** profile の画面は、回数と上限だけを出す(既存の UI の設計)。費用の見積りは、トークン数(保存する)に、手元の単価をかけた集計を、必要になってから作る。単価を機械が読める形で配る公式の仕組みは、確認できていない。ウェブの表の取り込みは、壊れやすい。
2. **専用の Dead Letter キューは作らない。** 失敗した job は、DB の `failed` 状態と、Sentry で扱う。SQS などのほうが、リトライと DLQ が最初から備わり、機能は優れるが、費用のために Redis(arq)を選んだ。
3. **Redis は、無料で永続化されない構成で始める。** データが消えても、outbox から再構築できる設計に頼る。最悪の遅れは、10 分から 15 分。
4. **ログの集約と、指標の基盤(Prometheus など)は、入れない。** Sentry、各サービスの管理画面、`/health/pipeline`、AI 使用量の表で足りる規模。
5. **WAF(Cloudflare)は、独自のドメインを取るまで使わない。** 当面は、`vercel.app` と `onrender.com`。

## 7. 未決と未確認

**未決(判断が要るもの):**

- Jev の本番 workspace の、月の上限の金額
- 利用者ごとの月の上限(回数)に達したときの、AI 処理の扱い(案: 記録の保存は止めず、分類、確認質問、要約は、上限の間行わず、記録を「未整理」のまま残し、翌月に処理する)
- インスタンスのプラットフォームと構成(デプロイの時期まで保留。案: Starter 1 台に api と worker を同居、または 2 台、または必要な期間だけ動かす)
- rate limit の具体的な数字の確定(使用量を見て)
- 秘密情報を、environment group で共有するか

**未確認(実施か確認が要るもの):**

- 本番の Supabase のプーラーで、api と worker が別のロールで接続できるか(ローカルでは確認済み)
- RLS の下での、検索の性能
- 重複した job の冪等性を確かめるテストの有無
- 空の Redis からの復旧(ステージングでの試験)
- Cookie の `httpOnly: true` への変更の動作
- Sentry の uptime monitor の間隔と、無料の枠(エラー数、trace の数)
- LangSmith の無料の枠(月 5,000 trace)の現在の条件
- GitHub Actions の無料の分数と、Supabase への接続の方法
- Vercel Firewall の rate limit の閾値の上限
- 往復の遅れ(Singapore)と、hybrid 全体の p95

## 8. 実装の順序(案)

**デプロイの時期(2026-12-21 に決定): 当面見送る。** 目的が学習で、費用を抑えるため。下の 2 から 4 は、ローカルで進める。5 の一部(バックアップ、復旧の演習)と、6、7 は、提出の時期に合わせて行う。決定した構成は、有効なまま。

1. 構成とツールの決定の仕上げ(上の未決)
2. コード: health check、DB 接続(プーラー対応)、RLS と分離のテスト
3. コード: Correlation ID、rate limit、Sentry、LangSmith、`/health/pipeline`
4. コード: AI 使用量の記録と、profile の表示
5. `render.yaml`、migration、バックアップ(`pg_dump` を R2 へ)と、復旧の演習
6. api と worker を deploy。メモリ、起動時間、p95 を測る。Redis を空にする試験
7. サイズを決め、web を deploy。OAuth の redirect を合わせる

公開の前に要るもの: 分離のテスト、rate limit、滞留の指標、バックアップと復旧の演習、冪等性のテストの確認。

## 9. 将来(AI エージェントへの拡張)への備え

- **今の利用者数に合わせる。** エージェントのために、今は作り込まない。
- **水平に増やせる設計を維持する。** worker を複数台にしても、cron は `unique=True` で二重に動かず、outbox の取得は `FOR UPDATE SKIP LOCKED` で重ならない。
- **AI の呼び出しと業務ロジックの分離を維持する。** 分類、確認質問、要約、embedding は、port(`CaptureClassifier`、`TextEmbedder` など)の裏に隔離されている。
- **使用量の記録は、チャットなどの新しい機能を、`operation` を足すだけで受けられる形にする。**
