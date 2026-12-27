# ガイド: 利用者ごとの rate limit(着手順序 4)

2026-12-26。ブランチは `feat/rate-limit-and-ai-cost-cap`。[38](./38-production-infrastructure.md) の着手順序の 4 にあたる。このガイドは、**背景、技術の説明、設計、作業の手順、確認すること**をまとめる。`src/` は、これまでどおり、あなたが書く。私は、RED のテストと、計画、レビューを出す。ガイドの形は、[テンプレート](../templates/guide-template.md)に従う。

## 0. このガイドの読み方

- **1 と 2 は、背景と技術の説明。** 2-1(`limits` の使い方)と 2-2(Redis が止まったとき)を、先に読む。ここに、実験で確かめた事実がある(9)。
- **3 が、設計。** 3-1 の図と表(どの経路に、どの上限をかけるか)が中心。3-2 は、検討した案。**3-4 に、決めたこと(2026-12-26)をまとめた。**
- **4 が、作業の手順とテスト。** 4-4 は、画面でやること(コードではない)。5 は、完了のチェックリスト。6 は、つまずいたときの症状。9 は、実験の記録。
- **範囲:** この作業は、**api に、利用者ごとの、1 分あたりと 1 時間あたりの回数の上限を入れること**と、**画面での、費用の上限の設定**まで。AI 使用量の記録(4b)、日ごとの上限、web 側の 429 の画面(後の作業)、Vercel の rate limit の細かい設定の値は、しない。
- 確かめていないことは、「未確認」と書く。確かめたことは、いつ、何で確かめたかを書く(9)。

## 1. 背景

### 1-1. なぜ、この作業をするのか

- Misura は、AI の費用がかかる経路を持つ。Capture を作ると、worker が、分類、聞き返しの生成、embedding で、AI を呼ぶ。検索(hybrid と semantic)は、**api の中で、クエリを embedding にするために、AI を同期で呼ぶ**。
- 今、利用者ごとの回数の制限は、**何もない**。バグや暴走(ポーリングの無限ループ、再試行の連打、ボタンの連打)で、1 人の利用者が、AI を、続けて呼べる。
- 全員の月の合計は、AI の提供元の上限(OpenAI の hard limit、Jev の月の上限)が止める。**だが、合計の上限では、1 人が使い切ると、全員が使えなくなる。** 利用者ごとの制限は、アプリで数えるしかない(38 の 4-9)。
- 決定の根拠は、[38](./38-production-infrastructure.md) の 4-9 と、[39](./39-second-opinion-review.md) の 5-11。**公開(招待)の前に要る。**
- 後の作業が、これを前提にする。4b(AI 使用量の記録)、C1(チャット。AI の呼び出しが増える)。

### 1-2. 今の実装(コードで確認した)

| 場所                                                       | 役割                                                                                                                                                                                                                             |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `api/dependencies.py` の `get_principal`                  | JWT を検証して、`Principal(user_id, permissions)` を返す。失敗は `AuthenticationError`(401)。認証が必要な全てのルーターが、`Depends(get_principal)` を使う                                                                                                     |
| `core/errors.py` の `ApplicationError`                    | `problem_type`、`title`、`status`、`detail` を持つ、想定内のエラーの基底。`api/exception_handlers.py` の `handle_application_error` が、`application/problem+json`(`ProblemDetails`)に変える。**応答のヘッダーは、**`X-Request-ID` **だけ**(`Retry-After` を付ける口が無い) |
| `api/openapi.py` の `problem_responses`                   | ルーターの `responses` に、エラーの応答の型を足す。`_DESCRIPTIONS` に、429 は**無い**(未確認。足りなければ、足す)                                                                                                                                                   |
| `api/main.py` の CORS                                     | `allow_headers` は `Authorization`、`Content-Type`、`X-Request-ID`、`Idempotency-Key`。`expose_headers` **は、無い**(ブラウザの JavaScript は、`Retry-After` を読めない)                                                                            |
| `core/config.py` の `redis_url`                           | 既定は `redis://localhost:6379/0`。**今、api は、Redis を使っていない**(使うのは、worker の arq だけ)                                                                                                                                                 |
| `modules/captures/router.py`、`modules/digests/router.py` | 全部で 13 の経路(captures 11、digest-reports 2)。下の 1-3 の表のとおり                                                                                                                                                                         |

**AI の費用がかかる経路(コードで確認した)。**

| 経路(`operationId`) | 何が起きるか | AI を呼ぶ場所 |
| --- | --- | --- |
| `createCapture`(POST `/captures`) | 記録と outbox の行を作る。202 | worker(分類、聞き返し、embedding) |
| `retryCapture`(POST `/captures/{id}/retry`) | `processing_generation` を 1 増やし、outbox の行を足す | worker |
| `retryDigestReport`(POST `/digest-reports/{id}/retry`) | failed の行を pending に戻し、outbox の行を足す | worker(要約) |
| `searchCaptures`(GET `/captures/search`) | `mode` を省くと hybrid。**クエリを embedder でベクトル化する**(`keyword` モードは呼ばない) | **api(同期)** |

ほかの 9 つの経路(一覧、取得、更新、削除、シナリオの操作など)は、AI を呼ばない(`updateCapture` は、本文を直すだけで、outbox を足さないことを確認した)。

### 1-3. 問題の整理

1. **1 人の暴走が、費用を積み上げる。** 上限が無いので、`createCapture` を、続けて呼べる。止めるのは、月の合計の上限だけ。
2. **合計の上限は、全員を巻き込む。** 1 人が使い切ると、OpenAI の hard limit に当たり、全員の AI が 429 で止まる。
3. **検索は、api が同期で AI を呼ぶ。** web で、入力のたびに検索すると、短い間に、多くの embedding の呼び出しが起きる(38 の 4-9 の「AI を呼ぶその他」に、検索が入っていなかった)。
4. **Redis は、揮発する。** Render の Key Value の Free は、空になりうる(38 の 4-3)。上限の仕組みが、Redis の障害で、api 全体を止めてはならない。

## 2. 技術の説明

### 2-1. `limits`(非同期の Redis)

`limits` は、回数の制限を数える Python のライブラリ。`slowapi` の中身でもある。38 の 4-9 で、`slowapi` ではなく、`limits` を直接使うと決めた(`slowapi` は、Redis との通信が同期のため)。

**3 つの方式。** どれも、`limits.aio.strategies` にある。

| 方式 | 数え方 | 特徴 |
| --- | --- | --- |
| `FixedWindowRateLimiter` | 時間を、固定の窓(例: 毎分 0 秒から)に区切って数える | 軽い。**窓の境目で、倍の回数が通る**(59 秒に 10 回、次の窓の 0 秒に 10 回) |
| `MovingWindowRateLimiter` | 直近の 60 秒を、1 回ずつの時刻で数える | 正確。境目の問題が無い。**Redis に、1 回ごとの記録を持つ**(上限の件数に比例) |
| `SlidingWindowCounterRateLimiter` | 前の窓と今の窓の、回数から見積もる | 軽く、境目の問題も小さい。見積もりなので、少しずれる |

**基本の使い方(実験で確かめた。9 の実験 1)。**

```python
from limits import parse
from limits.aio.storage import RedisStorage
from limits.aio.strategies import MovingWindowRateLimiter

storage = RedisStorage("redis://localhost:6379/5")   # `limits.aio.storage` の方(非同期版)
limiter = MovingWindowRateLimiter(storage)

rule = parse("3/minute")                       # "10/minute"、"200/hour" など
allowed = await limiter.hit(rule, "capture:USER_ID")   # True なら通す。数えもする
stats = await limiter.get_window_stats(rule, "capture:USER_ID")
# stats.remaining(残り)、stats.reset_time(窓が空く時刻。epoch 秒)
```

- `hit()` は、「数えて、通すかを返す」。上限に達していれば `False` で、**数えない**。
- 2 つの窓(毎分と毎時)を同時にかけるときは、先に、`test()`(数えずに調べる)を両方に使い、両方通るときだけ `hit()` を呼ぶ。そうしないと、分の窓だけが数えられて、時間の窓で拒否されたときに、分の窓の回数が減ってしまう(実験 1 で確認)。
- キーは、文字列。`"<上限の名前>:<user_id>"` にする。

**重要な前提(実験で見つけた)。** `limits` の非同期の Redis は、既定では `redis-py` **ではなく、**`coredis` **を使う**。`limits` だけを入れて `RedisStorage` を作ると、`ConfigurationError: 'coredis' prerequisite not available` になる。**決定(2026-12-27、本人): `implementation="redispy"` を指定し、依存は `limits[redis]` にする。** arq と同じ `redis-py` を使うので、Redis のクライアントは 1 つで、`coredis` は入らない(実験 5)。

### 2-2. Redis が止まったとき、止まらないようにする

- **接続できないとき(ポートが閉じている)。** `hit()` は、すぐに `coredis.exceptions.ConnectionError` を投げる(実験 1)。
- **応答が無いとき(ネットワークが落ちている)。** 何も指定しないと、**待ち続ける**(60 秒でも終わらなかった。実験 2)。api のリクエストが、全部止まる。
- **タイムアウトの指定。** `RedisStorage` の `connect_timeout` と `stream_timeout` で、接続と読み取りの待ち時間を決められる。ただし、**内部で再試行するので、0.3 秒にしても、1.74 秒かかった**。`socket_timeout` などの、`redis-py` の名前は、受け付けない(`TypeError`)。
- **確実なのは、呼び出しを** `asyncio.timeout`**(または** `wait_for`**)で包むこと。** 0.3 秒の指定で、0.41 秒で `TimeoutError`(実験 2)。
- **方針(3-1 で決める): 上限は、安全のための仕組みで、機能の本体ではない。Redis が使えないときは、通す(fail-open)。** 通すと、その間は、利用者ごとの制限が無い。最後の歯止めは、OpenAI の hard limit が残る。止める(fail-closed)と、Redis の障害で、全ての書き込みが止まる。

### 2-3. 429 と `Retry-After`

- 429 は、「回数が多すぎる」。エラーの形は、既存の `ProblemDetails`(`application/problem+json`、[04](./04-error-handling.md))。`Retry-After` ヘッダーに、**何秒後に、また送ってよいか**を入れる(04 に、「429 は `Retry-After` を付与」と決めてある)。
- **ブラウザの制約。** 別のオリジン(web と api は、別のオリジン)への `fetch` は、CORS の規則で、**限られたヘッダーしか読めない**(`Content-Type` など)。`Retry-After` は、その一覧に無い。api が、`Access-Control-Expose-Headers: Retry-After` を返さないと、web の JavaScript は、値を読めない。

### 2-4. FastAPI の dependency で、認証のあとに数える

- ルーターの引数の `Depends(...)` は、**宣言の順に**実行される。同じ dependency(`get_principal`)は、1 つのリクエストの中で、**1 回だけ**実行される(キャッシュされる)。
- 認証を先に済ませ、`principal.user_id` を、数えるキーにする。**認証に失敗した要求は、数えない**(401 が先に返る)。認証できない要求を数えると、誰のものか分からない。それを防ぐのは、入口の WAF の仕事(38 の 4-9)。
- dependency が例外(`ApplicationError`)を投げると、リクエストの本文の検証(422)は、**実行されない**(dependency の失敗が先)。上限の超過(429)は、本文の形の誤り(422)より先に返る。これは、望ましい(形の誤りの要求も、数に入る)。

## 3. 設計

### 3-1. 方針

**限度の種類(クラス)を決め、経路ごとに付ける。** 数字は、[39](./39-second-opinion-review.md) の 5-11 で、同意済みの案に、検索を足した(検索の数字は、私の提案で、2026-12-26 に了承された)。

| クラス(`name`) | 対象の経路 | 上限 | 理由 |
| --- | --- | --- | --- |
| `capture_create` | `createCapture` | 毎分 10、毎時 200 | 通常の使い方で、毎分 10 件は、超えない。毎時 200 は、暴走の止め |
| `ai_retry` | `retryCapture`、`retryDigestReport` | 毎分 5、毎時 60 | 失敗の再実行は、普通は少ない。連打は、費用に直結する |
| `search` | `searchCaptures` | 毎分 30、毎時 600 | 入力のたびの検索で、毎分 5 では足りない。embedding 1 回の費用は小さいが、外部の呼び出しなので、無制限にはしない |
| `default` | 上記以外の 9 つの経路 | 毎分 120 | AI を呼ばない。バグの連打を止める程度 |

**流れ。**

```
リクエスト
  → get_principal(JWT の検証。失敗は 401。ここまでは、数えない)
  → RateLimited(rule)   ← 追加する dependency(クラス)
       user_id と rule.name から、キーを作る
       各窓を test() → 全部通れば hit() を呼ぶ
       通らなければ RateLimitExceededError(retry_after) → 429 + Retry-After
         (拒否した窓が複数なら、いちばん長い秒数)
       Redis が使えない(例外、または 0.3 秒の timeout)→ 通す。ログに error を 1 行
  → 経路の本体
```

**部品。**

| 部品                                             | 場所                                    | 役割                                                                                                                                                        |
| ---------------------------------------------- | ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `RateLimit`(凍結した dataclass)                    | `core/rate_limit.py`(新)CAPTURE_CREATE | `name: str` と、窓の並び(`("10/minute", "200/hour")`)。**作るときに、窓を検証する**(下の「窓の検証」)。業務の名前は、持たない                                                                    |
| `CAPTURE_CREATE`、`AI_RETRY`、`SEARCH`、`DEFAULT` | `api/rate_limits.py`(新)               | 4 つの `RateLimit` の定数。**上限の表は、このファイル 1 か所**。方針(どの業務に、いくつか)は、api の層に置き、`core` には、業務の名前を入れない                                                                 |
| `RateLimiter`                                  | `core/rate_limit.py`                  | `limits` の strategy と storage を持つ。`check(rule, user_id)` が、通せば `None`、超過なら `RateLimitExceededError` を投げ、Redis の失敗は、通す。`limits` **への依存は、この module に閉じ込める** |
| `RateLimitExceededError(ApplicationError)`     | `core/errors.py`                      | `status = 429`、`problem_type = "rate-limited"`、`retry_after_seconds: int` を持つ                                                                             |
| `get_rate_limiter()`(`lru_cache`)              | `api/dependencies.py`                 | `RateLimiter` を 1 つ作る(`RateLimiter.from_redis_url(settings.redis_url)`。`redis_url` は、arq と同じ `redis://` の形のまま使う)。`dependency_overrides` で、差し替えられる                                                 |
| `RateLimited(rule)` | `api/dependencies.py` | `__call__` を持つクラス。`__init__` で規則を受け、`Depends(RateLimited(rule))` で使う。`get_principal` と `get_rate_limiter` に依存する |
| `handle_application_error` の変更                 | `api/exception_handlers.py`           | `retry_after_seconds` を持つエラーに、`Retry-After` ヘッダーを付ける(`pointer` と同じ、`getattr` の形)                                                                          |
| CORS の変更                                       | `api/main.py`                         | `expose_headers=["Retry-After"]` を足す                                                                                                                      |
| `problem_responses` の変更                        | `api/openapi.py`                      | `_DESCRIPTIONS` に 429 を足す                                                                                                                                 |

**ルーターへの付け方。** 13 の経路すべてに、経路ごとに、`dependencies=[Depends(RateLimited(<規則>))]` を付ける(AI の 4 経路は、それぞれのクラス。残りの 9 つは `DEFAULT`)。**同じ経路に、2 つのクラスを重ねない。** ルーター全体に `default` を付けると、AI の経路にも二重にかかるので、そうしない(3-4 の 4)。

**仕組みと方針を分ける。** `core/rate_limit.py` は、仕組み(`RateLimit`、`RateLimiter`、timeout、fail-open)だけを持つ。「capture の作成は毎分 10」のような方針は、`api/rate_limits.py` に置く。`core` は、api にも modules にも依存しない下の層で、`capture` のような業務の名前を持たないため(`core/errors.py` に、Capture 固有のエラーを置かないのと同じ)。`RateLimiter.check(rule, user_id)` は、受け取った `RateLimit` だけで動き、表を引かない。

**窓の検証(**`RateLimit.__post_init__`**)。** 作るとき(import のとき)に、次を検証し、誤りは `ValueError`。

- `name` が空でない。`windows` が空でない。
- 窓の文字列が、`limits` で解析できる(`"10/minut"` は、単位の綴りの誤りで、`ValueError`)。
- **1 つの窓に、上限が 1 つ**(`"10/minute;5/hour"` は、`parse` が 2 つ目を、黙って捨てる。実験 4)。
- **上限が 1 以上**(`"0/minute"` は、`parse` が通すが、1 回も通さない設定になる)。

解析した結果は、`RateLimit` が持ち、リクエストごとの解析は、しない。**これが要る理由:** `check` は、Redis の障害で、利用者の要求を止めないよう、中の例外を広く受けて通す(fail-open)。窓の文字列の誤りを、リクエストのときに解析すると、その例外も「Redis が使えない」として通され、**上限が、気づかれずに、効かなくなる**。起動時に失敗させれば、誤りを、デプロイの前に見つけられる。

**数え方の決まり。**

- **全ての要求を数える**(4xx の失敗も、冪等キーの再送(200)も)。数えない条件を作ると、仕組みが複雑になる。再送で消える回数は、限度に比べて小さい。
- 窓は、**moving window**(`MovingWindowRateLimiter`)。1 人の上限が小さく(最大 600 件)、Redis に持つ記録が小さいので、境目の問題が無い、正確な方式を選ぶ。
- Redis のキーの接頭辞は、`misura:ratelimit`。arq のキー(`arq:`)と分ける。

**ログ。** 拒否のとき、`warning` で `rate_limit_exceeded`(`rule`、`user_id`、`retry_after_seconds`)。[09](./09-operations.md) の「必要な場合だけ `userId` を足す」に従い、`user_id` は、調べるのに要るので出す。Redis が使えないとき、`error` で `rate_limit_unavailable`(`error_type`)。リクエストごとに出るので、**障害の間は、行が増える**(許容。5 分に 1 回に間引くことは、しない)。

### 3-2. 検討した案

| 案   | 内容                                                           | 採用しない理由                                                                                                                                                                  |
| --- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| A   | `slowapi`(デコレーター)                                            | Redis との通信が同期で、非同期の api を、止める。38 の 4-9 で、外すと決めた                                                                                                                          |
| B   | `limits` **を直接使い、dependency にする(採用)**                        | —                                                                                                                                                                        |
| C   | 中継(LiteLLM などの gateway)                                      | 利用者ごとの予算を持てるが、サーバーが 1 台増える。Jev の SDK は、中継を通せない(38 の 4-9)                                                                                                                 |
| D   | Redis ではなく、DB の表で数える                                         | 毎回の書き込みが、DB の負荷になる。上限は、揮発してよい(短い窓)。Redis で足りる                                                                                                                            |
| E   | プロセスのメモリで数える(`MemoryStorage`)                                | api を複数にすると、数がばらける。再起動で消える。今は 1 台だが、worker のように、数を増やせる形にしておく                                                                                                             |
| F   | `FixedWindowRateLimiter`                                     | 軽いが、窓の境目で、倍の回数が通る。上限が小さいので、境目の影響が目立つ                                                                                                                                     |
| G   | Redis が使えないとき、止める(fail-closed)                               | Redis の障害で、全ての書き込みが止まる。上限は、安全のための仕組みで、本体ではない。最後の歯止めは、OpenAI の hard limit                                                                                                 |
| H   | 1 日の回数の上限                                                    | 38 の 4-9 で、今は設けないと決めた。Redis に、日をまたぐ数を置くと、揮発で 0 に戻る。必要になったら、DB で数える                                                                                                       |
| J   | 上限を、`StrEnum` と dict の表にする(`check(RateLimitClass, user_id)`) | 名前の重複が、書けなくなる利点はある。だが、`check` が、表を引くことになり、仕組みが、方針の表に依存する(表を、仕組み側に置くと、業務の名前が `core` に入る。注入すると、型が複雑になる)。名前の重複は、4 行の定数と、テストで足りる。`RateLimit` の値を、仕組みに渡す形のほうが、仕組みを、任意の規則で動かせる |
| I   | 429 の秒数を、`Retry-After` ではなく、本文だけに入れる                         | 04 が、`Retry-After` ヘッダーを決めている(標準)。CORS の `expose_headers` を足せば、web も読める。本文には足さない(3-4 の 3)                                                                                |

### 3-3. 振る舞いの変化

- **利用者に見える変化:** 上限を超えると、429 が返り、`Retry-After` に待ち秒数が入る。通常の使い方では、起きない(上限は、通常の数倍)。web は、429 の画面を、まだ持たない(後の作業。それまで、エラーとして扱われる)。
- **api の依存:** api が、Redis に依存する。ただし、**使えなくても、動く**(fail-open)。`/health/ready` は、Redis を見ない(見ると、Redis の障害で、api が「準備できていない」になる)。
- **性能:** リクエストごとに、Redis を、窓の数だけ呼ぶ(`test` と `hit` で、2 倍)。ローカルの Redis で、数ミリ秒の見込み(**未確認。実装後に測る**)。本番の Redis は、別のサーバーなので、往復の時間が足される。
- **複数の窓の、競合。** `test()` と `hit()` の間で、同じ利用者の別の要求が割り込むと、上限を、少し超えうる。1 人の利用者の同時の要求は、少ないので、許容する(厳密な上限は、要らない)。
- **Redis のクライアント:** `limits` も arq も `redis-py`(`implementation="redispy"`)。接続は、`limits` 用と arq 用で別だが、クライアントの種類は 1 つ。
- **費用の最大の見積もり(式の修正)。** 38 の 4-9 の式は、「1 分あたりの上限 × 1,440 分」。**毎時の窓を足すと、1 日の最大は、**`min(毎分 × 1,440, 毎時 × 24)` **になる。** `capture_create` は、毎時 200 × 24 = **4,800 件**(毎分 10 × 1,440 = 14,400 より小さい)。Capture 1 件あたりの費用は、**未確認**(Jev と OpenAI の単価と、1 件のトークン数を調べる)。許せる範囲に収まらなければ、上限を下げる。

### 3-4. 決めたこと(2026-12-26、本人)

私の推奨を、すべて採用した。

1. **検索の上限(**`search`**):** 毎分 30、毎時 600。
2. `rate_limit_enabled` **の設定は、作らない。** 機能の要件ではなく、運用の道具。Redis が無いときは、fail-open が、同じ役目を果たす(CLAUDE.md の「機能が主体で、テストは道具」)。
3. **429 の本文に、待ち秒数は入れない。** `Retry-After` ヘッダーと、CORS の `expose_headers` で足りる。`ProblemDetails` の型は、変えない。
4. `default` **は、経路ごとに明示する。** 9 つの経路に、同じ 1 行を付ける。ルーターを分けて、URL の構成を変えることは、しない。

## 4. 作業

### 4-1. 手順

1. **ブランチ:** `feat/rate-limit-and-ai-cost-cap`(作成済み)。
2. **依存:** `apps/api/pyproject.toml` に `limits[redis]>=5.8,<6` を足す(`uv.lock` が変わる)。確かめ: `uv run --project apps/api python -c "import limits, redis"`。`coredis` は入らない。
3. **エラーと handler(あなた):** `core/errors.py` に `RateLimitExceededError`(`status = 429`、`retry_after_seconds`)。`api/exception_handlers.py` で、`Retry-After` を付ける。`api/openapi.py` の `_DESCRIPTIONS` に 429。確かめ: `tests/test_rate_limit_errors.py`(OpenAPI の 429 は、手順 6 のあとで通る)。
4. `core/rate_limit.py` **と** `api/rate_limits.py`**(あなた):** `core/rate_limit.py` に、`RateLimit`(窓の検証つき)、`RateLimiter`(`from_redis_url` を含む)、`_RATE_LIMIT_TIMEOUT_SECONDS`。`api/rate_limits.py` に、4 つの定数。Redis の失敗と timeout は、通す。確かめ: `tests/test_rate_limit.py`(`MemoryStorage` で動く)と `tests/test_rate_limit_policies.py`。
5. **dependency(あなた):** `api/dependencies.py` に `get_rate_limiter` と `RateLimited` クラス。確かめ: `tests/test_rate_limit_dependency.py`。
6. **経路に付ける(あなた):** `createCapture`、`retryCapture`、`retryDigestReport`、`searchCaptures` に、それぞれのクラス。残りの 9 つの経路に、`default`。各ルーターの `responses` に、429 を足す。確かめ: `tests/test_rate_limit_routes.py`。
7. **CORS(あなた):** `expose_headers=["Retry-After"]`。確かめ: `tests/test_rate_limit_routes.py` の 1 件。
8. **OpenAPI と client:** `just openapi`。`packages/api-client/src/generated/` に、429 の型が出る。差分を commit する。
9. **ローカルで確かめる(あなたと私):** api と Redis を起動し、`curl` で、`createCapture` を、毎分の上限を超えて送る。11 回目が 429 で、`Retry-After` が付く。Redis を止めて、通ることと、`rate_limit_unavailable` が出ることを確かめる。
10. **画面でやること(4-4)。**
11. **テストの fixture(私。足した。2026-12-27):** 4-3 の autouse の fixture を、`tests/conftest.py` に足した。
12. **文書:** 38 の 4-9 の式の修正と、検索の上限。11 の表。04 に、429 の実装の印。

### 4-2. テスト(書いた。2026-12-26)

新しい単体テスト 54 件(5 ファイル)と、統合テスト 4 件(1 ファイル)。`src/` **に、テストのためだけの仕組みは足さない。** 数える保存先は、`limits` の `MemoryStorage`(標準)。時間は、`time.time` を、止めた時計に替える(`MemoryStorage` が、これを読む)。Redis の障害は、失敗する保存先と、終わらない保存先を、テストの中で作る。上限の超過は、`dependency_overrides` で、差し替えた偽の limiter が起こす。

**テストが決めている、**`src/` **の形(これに合わせて書く)。**

| 名前 | 形 |
| --- | --- |
| `misura.core.errors.RateLimitExceededError` | `ApplicationError` の子。`RateLimitExceededError(retry_after_seconds=12)`。`status = 429`、`problem_type = "rate-limited"`、`title = "Too many requests"`、`retry_after_seconds` を持つ |
| `misura.core.rate_limit.RateLimit` | 凍結した dataclass。`RateLimit(name="x", windows=("3/minute", "10/hour"))`。作るときに窓を検証し、誤りは `ValueError`(3-1)。`rule.name`、`rule.windows`(文字列の並び)を読める |
| `misura.api.rate_limits` の `CAPTURE_CREATE`、`AI_RETRY`、`SEARCH`、`DEFAULT` | `RateLimit` の定数。名前は、互いに違う。`windows` は 3-1 の表のとおり |
| `RateLimiter(storage)` | `limits.aio.storage` の保存先を受ける。`await check(rule, user_id)` は、通せば `None`。上限の超過は `RateLimitExceededError` |
| `RateLimiter.from_redis_url(url)` | クラスメソッド。**作るだけで、接続しない** |
| `_RATE_LIMIT_TIMEOUT_SECONDS` | module の定数(0.3)。`check` が、呼ぶたびに読む(テストが、`monkeypatch` で小さくする) |
| `misura.api.dependencies.get_rate_limiter()` | `lru_cache`。`RateLimiter.from_redis_url(get_settings().redis_url)` を、1 回だけ作る |
| `misura.api.dependencies.RateLimited(rule)` | `Depends(...)` に渡すと、`get_principal` と `get_rate_limiter` を解決し、`limiter.check(rule, principal.user_id)` を呼ぶ |

**ログの形。**

| 出来事 | level | 項目 |
| --- | --- | --- |
| `rate_limit_exceeded` | warning | `rule`(名前)、`userId`、`retryAfterSeconds` |
| `rate_limit_unavailable` | error | `rule`、`errorType`(例外の型の名前。`ConnectionError`、`TimeoutError`)。**例外のメッセージは出さない**(接続 URL にパスワードが入りうる。テストで、メッセージの中の秘密が、ログに出ないことを確かめる) |

通した要求は、ログに出さない。

| ファイル | 件数 | 確かめること |
| --- | --- | --- |
| `tests/test_rate_limit.py` | 25 | `RateLimit` の検証(綴りの誤りの窓、解析できない文字列、空の文字列、`0/minute`、1 つの窓に 2 つの上限は、作るときに `ValueError`。窓が空、名前が空も `ValueError`。正しい窓は作れる)。上限の内は通り、超えると拒否。`retry_after_seconds` は、いちばん古い要求が窓を出るまでの秒数(止めた時計で、20 秒後に 40。20.4 秒後も 40 に切り上げ)。窓が過ぎれば、また通る。1 時間の窓が拒否するときは、60 秒より大きい。**複数の窓が拒否したときは、いちばん長い秒数を返す**(分が 40 秒後、時間が 3580 秒後なら 3580。窓の並びの順序によらない。短いほうを返すと、再送が、また 429 になる)。**分の窓が拒否した要求は、時間の窓の回数に入らない**。利用者ごと、規則ごとに、別々に数える。拒否のログ(warning)。通した要求は、ログに出ない。保存先が失敗しても、通す(10 回とも、`rate_limit_unavailable`)。保存先が応答しなくても、timeout で通る(1 秒以内)。失敗のログに、接続 URL の秘密が出ない。`from_redis_url` は、接続しない |
| `tests/test_rate_limit_policies.py` | 2 | 4 つの規則の数字(3-1 の表)と、名前が互いに違うこと(同じ名前は、カウンターを共有してしまう) |
| `tests/test_rate_limit_errors.py` | 5 | エラーの属性。429 の応答が `application/problem+json`、`Retry-After`、`requestId`。本文に、待ち秒数を入れない。ほかのエラー(401)に、`Retry-After` が付かない。captures と digest-reports の全ての操作が、OpenAPI に 429 を載せる |
| `tests/test_rate_limit_dependency.py` | 6 | 認証済みの要求は、その `user_id` と規則で数える。認証に失敗した要求は、数えない(401)。超過のとき、429 と `Retry-After`、経路の本体は動かない。**本文の検証(422)より先に、429**。本文が不正でも、数える。`get_rate_limiter` は、`redis_url` から、1 つだけ作る |
| `tests/test_rate_limit_routes.py` | 16 | 13 の経路が、それぞれの規則で数える(作成は `CAPTURE_CREATE`、2 つの retry は `AI_RETRY`、検索は `SEARCH`、残りは `DEFAULT`)。超過は 429 と `Retry-After: 30`。**DB の無い環境で 429 が返る = service(DB の session)より先に、上限を見ている**。OpenAPI の経路の数と、表の数が一致する(経路を足したのに、規則を付け忘れたら失敗)。`/health/live` は数えない。ブラウザが、`Retry-After` を読める(`Access-Control-Expose-Headers`) |
| `tests/integration/test_rate_limit_redis.py` | 4 | 本物の Redis(DB 15)で、数えて、拒否する。キーが `misura:ratelimit` で始まり、規則の名前と `user_id` を含む(`limits` の既定の `LIMITS` は、使わない)。ポートが閉じていても、通す。応答しない相手(`10.255.255.1`)でも、2 秒以内に通す |

**流し方。**

- 単体(`apps/api` で): `uv run --project . pytest tests/test_rate_limit.py tests/test_rate_limit_policies.py tests/test_rate_limit_errors.py tests/test_rate_limit_dependency.py tests/test_rate_limit_routes.py`
- 統合(ローカルの Redis が要る): `set -a; source .env.local; set +a; uv run --project . pytest tests/integration/test_rate_limit_redis.py -m integration -rs`。Redis に届かないときは、skip する。DB 15 の `misura:ratelimit*` だけを消す(DB 0 の arq には、触れない)

**今の状態(RED)。** 新しい 5 つの単体のファイルのうち、`test_rate_limit_errors.py` を除く 4 つは、`misura.core.rate_limit` と `misura.api.rate_limits` が無いので、collect のときに error。既存の単体テストは、変えていないので、`--ignore` で、新しいファイルを除けば、すべて通る。統合テストも、`misura.core.rate_limit` が無いので、失敗する。ruff の check と format は、今の状態で通る(**実装が入ると、**`misura` **の import の並びで、**`I001` **が出る。**`ruff check --fix --select I` **で直す。私が、実装の確認のときに直す**)。

### 4-3. 影響を受ける既存のテスト

- **既存のルーターのテスト全体に、autouse の fixture を足す(実装が入ってから、私が足す)。** 試作で確かめた(9 の実験 3)。足さないと、**既存のテストが、本物の Redis(DB 0)に、**`ai_retry` **などの回数を溜める**。`test_digest_api.py` の `test_retry_rejects_a_malformed_report_id` は、同じ利用者の retry が、毎分 5 回を超えて、422 を期待して、429 になった。形は、次のとおり(`tests/conftest.py`)。
  - `RateLimiter.from_redis_url` を、`RateLimiter(MemoryStorage())` を返すものに、`monkeypatch` する。`get_rate_limiter.cache_clear()` を、前後に呼ぶ。
  - `integration` の印が付いたテストは、替えない(本物の Redis を使う)。
  - これは、テスト側の工夫で、`src/` は変えない。**実装が入るまでは、足さなかった**: `misura.core.rate_limit` が無いと、全てのテストが、fixture の中で失敗するため(RED の状態を、新しいテストだけの失敗に保つ)。
- `test_request_logging.py`: 変えない。
- 既存の統合テスト: 変えない。

### 4-4. 画面でやること(コードではない。あなたがやる)

38 の 4-9 の決定に従う。**金額や数字は、あなたが決める。**

- [x] **OpenAI(設定済み。2026-12-28):** project の、月の上限に「Enforce a hard limit」を ON にする。超えると 429(`project_spend_limit_exceeded`)で止まる。spend alert も設定する(止まる前に、メールで気づく)。toggle が OFF だと、通知だけで、止まらない(38 の 4-9)。
- [x] **Jev(設定済み。2026-12-28。月の上限は 5 ドル):** 本番用の workspace を作り、月の上限と rate limit を設定する。開発と評価(`evals`)は、別の workspace にする(39 の 5-11)。組織の上限も、外側の歯止めとして設定する。
- [ ] **Vercel Firewall:** custom rule の rate limit を 1 つ(web の入口の、大量のリクエスト)。**閾値と窓の長さは、画面で見て決める**(公式の表を確かめられていない。38 の 4-9)。Hobby の、rate limit は 1 つまで。**デプロイの後でないと、設定できない**ので、これは、デプロイの作業(11)に回してよい。
- [x] 設定した日付と、金額を、38 の 4-9 に書いた。

## 5. 完了の条件

- [x] 新しいテストが通る(4-2)。既存のテストも、すべて通る(`uv run --project . pytest --ignore=tests/integration`)
- [x] CI と同じコマンドが通る: `uv run --project apps/api ruff check --no-cache apps/api/src apps/api/tests scripts`、`ruff format --no-cache --check`、`uv run --project . ty check --project . src`(`apps/api` で)
- [x] 統合テスト(`-m integration`)が通る
- [ ] `just openapi` の結果を commit した(再生成は済み。commit は、これから)
- [x] ローカルで、毎分の上限を超えると 429 と `Retry-After`。Redis を止めても、通る(4-1 の 9)
- [x] 通常のリクエストの、遅くなった時間を測った(ローカル。数字は、10 に書いた)
- [x] 画面での設定(4-4)のうち、今できるもの(OpenAI、Jev)を済ませた。Vercel は、デプロイのときに回すことを、11 に書いた
- [x] 38 の 4-9、11、04 を直した
- [x] **未確認のまま、記録する:** 本番の Redis(Render の Key Value)での、往復の時間の影響。redis-py の、長期の接続の安定性(Redis を再起動したあとの、自動の再接続)

## 6. つまずいたときの症状

| 症状 | 考えられる原因 | 対処 |
| --- | --- | --- |
| `ConfigurationError: 'coredis' prerequisite not available` | `RedisStorage` に `implementation="redispy"` を渡していない(既定は coredis) | `RedisStorage(..., implementation="redispy")` にする。依存は `limits[redis]` |
| `RedisStorage` を `RateLimiter(...)` に渡すと、型の検査(ty、Pyright)が、`Storage` に渡せないと言う | `RedisStorage` を、同期版の `limits.storage` から import している | `from limits.aio.storage import RedisStorage, Storage`(`limits.aio.` の方。同期版と非同期版は、別のクラス) |
| Redis を止めると、api のリクエストが止まる(返らない) | `hit()` を、`asyncio.timeout` で包んでいない | 0.3 秒の timeout で包む。`connect_timeout` だけでは、内部の再試行で、1.7 秒かかる(2-2) |
| 429 なのに、web が `Retry-After` を読めない | CORS の `expose_headers` が無い | `expose_headers=["Retry-After"]`(2-3) |
| 既存のテストが、429 で失敗する。または、`rate_limit_unavailable` が出る | 既存のテストが、本物の Redis で数えている | `conftest.py` の autouse の fixture を足す(4-3)。DB 0 に溜まった `misura:ratelimit*` のキーは、消す |
| 毎分の上限の前に、429 になる | 毎時の窓に当たった。または、`test` と `hit` の組み合わせが、片方の窓だけ数えている | 2 つの窓の、`test` を先に両方呼ぶ(2-1) |
| 上限が、いつまでも効かない(超えても、通る)。ログに `rate_limit_unavailable` が出ない | 窓の文字列の誤りを、`check` の中で解析して、例外を受けている(fail-open が、誤りを隠す) | 窓は、`RateLimit` を作るときに検証する(3-1)。誤りは、起動時に `ValueError` になる |
| 利用者 A の操作で、利用者 B が 429 になる | キーに、`user_id` が入っていない | キーは、`"<name>:<user_id>"`(3-1) |

## 7. 用語集

- **rate limit:** 一定の時間に許す、回数の上限。
- **window(窓):** 回数を数える時間の幅(1 分、1 時間)。
- **fixed window / moving window:** 固定の区切りで数える方式と、直近の時間を、1 回ずつの時刻で数える方式(2-1)。
- **fail-open / fail-closed:** 安全のための仕組みが、使えないとき、通す(open)か、止める(closed)か。
- `Retry-After`**:** 429 や 503 の応答で、何秒後に再び送ってよいかを示すヘッダー。
- `coredis`**:** `limits` の非同期の Redis の、既定のクライアント。このプロジェクトでは使わない(`implementation="redispy"`)。
- **hard limit(OpenAI):** project の月の費用が、設定した額を超えると、API を止める設定。

## 8. 参考

- [38](./38-production-infrastructure.md) の 4-9、4-10。[39](./39-second-opinion-review.md) の 5-11。[04](./04-error-handling.md)(429 と `Retry-After`)。[09](./09-operations.md)。
- `limits` の文書: https://limits.readthedocs.io/(ストレージの対応版の項)。
- OpenAI の spend limits: https://developers.openai.com/api/docs/guides/spend-limits
- Vercel の WAF の rate limit: https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting

## 9. 実験の記録(2026-12-26)

環境: Python 3.14.6、`limits` 5.8.0、`coredis` 5.7.0、ローカルの Redis 7.4(Docker)。スクリプトは、リポジトリの外のスクラッチパッドに置き、`uv run --no-project --with "limits[async-redis]"` で動かした。Redis の DB 番号は 5 を使い、終わった後に `storage.reset()` で、片付けた。

**実験 1(**`limits` **の基本の動き)。**

| 確かめたこと | 結果 |
| --- | --- |
| `limits` だけを入れて、`limits.aio.storage.RedisStorage(...)` を作る | `ConfigurationError: 'coredis' prerequisite not available`。`limits[async-redis]` で解決 |
| `3/minute` を 5 回 `hit` | 3 つの方式のどれも `[True, True, True, False, False]`。`remaining` は 0、`reset_time` まで約 60 秒 |
| 2 つの窓(`2/minute` と `5/hour`)に、`test` を先に呼び、両方通るときだけ `hit` | 4 回の結果は `[True, True, False, False]`。3 回目から、分の窓が、拒否した |
| ポートが閉じた Redis に `hit` | すぐに `coredis.exceptions.ConnectionError` |

**実験 2(応答しない Redis。**`10.255.255.1` **へ、接続を試みた)。**

| 指定 | 結果 |
| --- | --- |
| 何も指定しない | 60 秒でも、終わらない(外側の `asyncio.wait_for(60)` が `TimeoutError`) |
| `connect_timeout=0.3, stream_timeout=0.3` | `ConnectionError`。**1.74 秒**かかった(内部で再試行する) |
| `socket_connect_timeout=0.3, socket_timeout=0.3`(`redis-py` の名前) | `TypeError`(受け付けない)。0.11 秒 |
| `asyncio.wait_for(..., 0.3)` で包む | `TimeoutError`。**0.41 秒** |

**読み方。** 応答しない Redis に対しては、`limits` の指定だけでは、短く切れない。呼び出しを `asyncio.timeout` で包むのが、確実。

**未確認:**

- 通常のリクエストの、遅くなった時間(実装後に測る)。
- 本番の Redis での、往復の時間の影響。
- Capture 1 件あたりの費用と、3-3 の式の結果。
- Vercel の rate limit の、閾値と窓の長さの上限。
- `coredis` が、長く動かしたとき、接続が切れた後に、自動で戻るか(戻らなければ、毎回 fail-open になる。実装後に、Redis を再起動して確かめる)。

**実験 3(使い捨ての試作の実装)。** 別の作業ツリーに、`RateLimitExceededError`、`core/rate_limit.py`、`api/dependencies.py` の 2 つの関数、`Retry-After` の handler、CORS の `expose_headers`、OpenAPI の 429、13 の経路への dependency を書いて、4-2 のテストを流した。**試作は、リポジトリに入れていない。作業ツリーと、ブランチは、消した。**

- 新しい単体テスト 46 件が、すべて通った。ty も通った。
- 4-3 の fixture が無いと、既存の `test_digest_api.py::test_retry_rejects_a_malformed_report_id` が、429 で失敗した(本物の Redis に、回数が溜まった。ローカルの Redis の DB 0 に、`misura:ratelimit:...` のキー 3 つが残ったので、消した)。fixture を足すと、既存の単体テストを含めて、すべて通った。
- 統合テスト 4 件は、ローカルの Redis で通った(DB 15 は、終わった後に空)。最初の版は、`log_lines` に、`coredis` の再接続のログ(「Retry attempt 1 due to error」)も入って、`["rate_limit_unavailable"]` の完全一致が、失敗した。`rate_limit_unavailable` だけを数える形に直した。
- 試作は、**テストが満たせることの確認**で、設計の良し悪しの確認ではない。実装は、あなたが書く。

**実験 4(**`limits.parse` **の窓の文字列の解析。2026-12-27)。**

| 入力 | 結果 |
| --- | --- |
| `"10/minute"`、`"10 per minute"` | 解析できる(`10 per 1 minute`、60 秒) |
| `"10/minut"` | `ValueError: no granularity matched for minut` |
| `"abc"`、`""`、`"-1/minute"` | `ValueError: couldn't parse rate limit string` |
| `"0/minute"` | **解析できる**(上限 0。1 回も通さない設定になる) |
| `"10/minute;5/hour"` | **解析できる。1 つ目だけ**(`10 per 1 minute`)。2 つ目は、黙って捨てられる。`parse_many` なら 2 つ返る |

**読み方。** `parse` は、解析の失敗を `ValueError` にするが、「0 回」と「2 つ目の上限が無視される」は、通してしまう。この 2 つは、`RateLimit` の検証で、`ValueError` にする(`parse_many` で個数を数え、`amount >= 1` を見る)。

**試作の結果(2026-12-27)。** 3-1 の形(仕組みは `core/rate_limit.py`、4 つの定数は `api/rate_limits.py`、窓の検証つき)で、使い捨ての試作を作り、4-2 のテストを流した。新しい単体テスト 54 件(5 ファイル)と、統合テスト 4 件が通った。ty、ruff も通った。試作は、消した。 その後に足した 2 件(複数の窓が拒否したときの最大の秒数)は、試作の全体ではなく、`limits` を直接使う小さい確認(`(2/minute, 2/hour)` と、順序を逆にしたもの。どちらも 40 と 3580 になり、最大は 3580)で、数字を確かめた。

**実験 5(`RedisStorage` の URL と、実装の選択。2026-12-27)。**

| 確かめたこと | 結果 |
| --- | --- |
| `limits.aio.storage.RedisStorage("redis://...")` と `("async+redis://...")` | どちらも、同じ非同期の保存先。3 回の `hit` が `[True, True, False]`。**`async+` は、要らない** |
| arq の `RedisSettings.from_dsn("async+redis://...")` | `RuntimeError: invalid DSN scheme`。設定の `redis_url` は、`redis://` のまま |
| `from limits.storage import RedisStorage`(同期版)を、`RateLimiter(storage: Storage)` に渡す | 型の検査が、「`Storage` に割り当てできない」。同期版と非同期版は、別のクラス。`limits.aio.storage` から import する |
| `RedisStorage(..., implementation="redispy")` | `coredis` の代わりに、`redis-py` の非同期版を使う。実機の Redis で、`[True, True, False]`。閉じたポートは、すぐ `redis.exceptions.ConnectionError`。応答しない相手は、`wait_for` が無いと、待ち続ける |

**訂正。** 前に、「`async+` を付けないと、スキームが合わずエラーになる」と書いたのは、誤りだった(`async+` は、URL から保存先を選ぶ関数が、同期と非同期を見分ける印)。`storage_uri` は、不要になり、消した。

**決定(2026-12-27、本人): `redispy` に決めた。** `RedisStorage(..., implementation="redispy")` で、依存は `limits[redis]`。`coredis` と、その依存(`beartype`、`pympler` など)は、`uv.lock` から消えた。再接続の試行のログ(`coredis.retry`)も出ない。

## 10. 実装の結果(2026-12-27)

**できたこと。** 設計どおりに、実装した。13 の経路に、利用者ごとの回数の上限が効く。

- **`core/errors.py`:** `RateLimitExceededError(retry_after_seconds)`。`problem_type` は `rate-limited`、`title` は `Too many requests`、`detail` は固定の英語。
- **`api/exception_handlers.py`:** `retry_after_seconds` があれば、`Retry-After` を付ける。`api/openapi.py` の `_DESCRIPTIONS` に 429。
- **`core/rate_limit.py`:** `RateLimit`(名前と窓を、作るときに検証。解析した結果は `parsed_windows`)、`RateLimiter`(`check`、`from_redis_url`)。すべての窓を `test` で調べ、すべて通ったときだけ `hit`。拒否は、いちばん長い待ち秒数。Redis の失敗と 0.3 秒を超える遅れは、通して `rate_limit_unavailable` を記録(fail-open)。
- **`api/rate_limits.py`:** `CAPTURE_CREATE`、`AI_RETRY`、`SEARCH`、`DEFAULT`。
- **`api/dependencies.py`:** `get_rate_limiter`(`lru_cache`)と、`RateLimited` クラス。
- **ルーター:** 13 の経路に `dependencies=[Depends(RateLimited(rule=...))]` と、`problem_responses` の 429。CORS に `expose_headers=["Retry-After"]`。
- **契約:** `just openapi` で再生成。差分は、13 の操作の 429 だけ。

**ガイドから変えた点。**

- dependency は、関数 `rate_limited(rule)` ではなく、`RateLimited` クラス(`__init__` で規則、`__call__` で利用者と limiter を解決)にした。入れ子の関数がなく、`Depends(...)` が呼び出し側に見える。
- 依存は `limits[redis]`、実装は `redispy`(実験 5)。`coredis` は入れない。

**確認したこと。**

| 確認 | 結果 |
| --- | --- |
| ruff の check と format、ty | 通る |
| 単体テスト(`--ignore=tests/integration`) | 868 件が通る(rate limit の新しいテストは、単体 54 件) |
| 統合テスト | 135 件が通る。5 件は、pooler の URL が無いので skip(前から) |
| 実機(api を起動、認証だけ差し替え) | `createCapture` に、422 になる入力を 12 回。1〜10 回目は 422、11 回目と 12 回目は 429 と `Retry-After: 60`。本文は、問題の形式。429 は 422 より先 |
| CORS | レスポンスに `access-control-expose-headers: Retry-After` |
| Redis に繋がらない(閉じたポート) | 12 回とも通る(422)。ログに `rate_limit_unavailable`(`rule`、`errorType`、`requestId`、`traceId`)が 12 回。接続 URL は出ない |
| 遅くなる時間(ローカルの Redis、1 呼び出し。300 回) | `default`(窓 1 つ): 中央値 0.58 ms、p95 1.02 ms。`capture_create`(窓 2 つ): 中央値 1.09 ms、p95 1.25 ms |

**未確認のまま。** 本番の Redis(Render の Key Value)での、往復の時間。Redis を再起動したあとの、redis-py の自動の再接続(戻らなければ、毎回 fail-open になる)。Capture 1 件あたりの AI の費用。Vercel の rate limit の値(デプロイのあと)。実機で、応答しない Redis に対する、0.3 秒の打ち切りの確認は、統合テスト(`10.255.255.1`)だけ。
