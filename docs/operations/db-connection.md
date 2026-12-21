# DB の接続の運用

2026-12-22。設計の理由と実験は、[41](../architecture/41-guide-db-connection-for-pooler.md) と [38](../architecture/38-production-infrastructure.md) の 4-2。

## 接続の使い分け

| 用途 | 接続先 | 理由 |
| --- | --- | --- |
| アプリ(api と worker) | Supabase のプーラー、**session モード** | IPv4 で届く。prepared statement が使える。アプリ側に小さなプール(1 プロセス 5 本まで) |
| migration、`pg_dump` | 直接の接続、または session モードのプーラー | DDL とセッション状態を使うため。transaction モードは使わない |
| transaction モードのプーラー | 使わない | prepared statement を使えず、キャッシュを切ると、問い合わせごとの往復が約 2 回増える |

## 接続の数

DB への接続の数は、プロセス数 x(`pool_size` + `max_overflow`)。今は、api と worker で最大 10 本。Supabase のプーラーの接続の数(既定 15 の見込み。未確認)に収める。**プロセスを増やす前に、この式を確かめる。** 足りなくなったときの対処は、41 の 2-6(transaction モードに戻す設定は 2-5)。

## ユーザー名

プーラーを通すときは、`[ロール].[プロジェクトの ref]`(ローカルは `misura_runtime_user.pooler-dev`)。ロール名だけでは、`Tenant or user not found` になる。

## ローカルで確かめる

```bash
MISURA_TEST_POOLER_DATABASE_URL="postgresql+asyncpg://postgres.pooler-dev:postgres@127.0.0.1:54329/postgres" \
  uv run pytest -m integration tests/integration/test_db_pooler.py
```
