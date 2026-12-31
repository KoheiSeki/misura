# 54. Sentry(web)

作成: 2026-12-31。ブランチ: `feat/sentry-web`。api と worker は [53](./53-guide-sentry-api-worker.md)

## 1. 送るもの

| 起きたこと | 送るか |
| --- | --- |
| 画面の想定外のエラー(ボタンの処理、Promise、描画) | 送る |
| web の server の想定外のエラー(描画、Server Action、proxy) | 送る |
| 404、redirect | 送らない |
| api の失敗、通信の失敗(画面に文を出すもの) | 送らない。api の想定外のエラーは、api が送る |

server で起きたエラーは、エラーの画面にも届く。`digest` があるので、画面からは送らず、二重にしない。

## 2. 記録の本文を送らない

例外の文、URL(検索語の `q`)、リクエスト、利用者の情報、直前の操作の記録を送らない。種類、場所、画面の経路(`/captures/[captureId]` の形)だけを送る。trace と画面の録画(replay)は入れない。

使う integration は、名前で並べたものだけにする。SDK を上げて増えたものは、入らない。

## 3. 設定

| 環境変数 | 用途 |
| --- | --- |
| `NEXT_PUBLIC_SENTRY_DSN` | 省略可。空なら送らない |
| `NEXT_PUBLIC_MISURA_ENVIRONMENT` | 省略可。既定は `local` |
| `NEXT_PUBLIC_MISURA_RELEASE` | 省略可。既定は `unknown`。デプロイのときに、api と同じ commit SHA を入れる |

どれも、ビルドのときに画面へ埋め込まれる。DSN は、送ることしかできない公開の値。

## 4. 読み込む JavaScript の量

ログインの画面で測った(gzip、2026-12-31)。

| 構成 | 量 |
| --- | --- |
| Sentry なし | 191 KB |
| SDK をそのまま | 279 KB |
| 使わない部品を除く(`bundleSizeOptimizations`)。**採用** | 238 KB |
| 画面だけ `@sentry/browser` にする | 235 KB |

最後の案は、3 KB しか変わらず、SDK が 2 つになるので、採らない。

## 5. 確認

本番ビルドに、わざと失敗する画面を一時的に足し、手元の受信サーバーに送った(`src/` には残していない)。

- 5 種類のエラー(ボタンの処理、Promise、描画、Server Action、server の描画)が、1 回ずつ届いた
- 例外の文と検索語に入れた本文は、届いた内容に入っていなかった
- 404 は届かず、外への通信に trace のヘッダーは付かなかった
- 本物の Sentry(project `misura-web`)にも、画面と server のエラーを 1 件ずつ送り、本文が入っていないことを確かめた
- **確かめていないこと:** 本番の、圧縮されたコードの場所の読みやすさ(source map は、デプロイのときに送る)
