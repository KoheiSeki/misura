# Misura 技術資料(pptx)

図を中心にした技術資料(`.pptx`)を作るスクリプト。Keynote と PowerPoint で開ける。**話題が増えるたびに、スライドを足して、作り直す。**

## 作り方

```bash
cd docs/tech-doc
npm install pptxgenjs react react-dom react-icons sharp   # 初回だけ(リポジトリの依存には、入れない)。後ろの 4 つは、アイコン用
node build.js                  # tech-doc.pptx ができる
OUT=~/Desktop/tech-doc.pptx node build.js   # 出力先を変える
```

任意: pptx のテーマの色を、pptx スキルの `scripts/apply_theme.js` で書き込める(`APPLY_THEME_JS=<そのパス>`)。無くても、見た目は変わらない。確認用に、`ONLY=<ページ番号>` で、そのスライドだけを作れる。

## スライドの足し方

`build.js` の `add(部, アジェンダの題, 補足, () => { ... })` で、スライドを登録する。登録した順に並び、**アジェンダとページ番号は、自動で作られる**(表紙が 1 ページ、アジェンダが 2 ページ、内容は 3 ページから)。

- 新しい話題は、新しい部(`const P2 = "第 2 部: ..."`)を作って、その `add` を並べる
- 図は、`diagram()`(プーラーの図)のように、関数にして使い回す。色は、先頭の定数(`NAVY`、`TEAL` など)を使う
- スライド内の「p.7」のような参照は、手で書いている。スライドを途中に足したら、参照を確かめる
- 1 枚は、1 つのメッセージに絞る。本文は 11 pt 以上

## 内容の出どころ

第 1 部は、[docs/architecture/41-guide-db-connection-for-pooler.md](../architecture/41-guide-db-connection-for-pooler.md) の内容(背景、実験の記録 E1 から E7)から作った。数字を変えるときは、先にそちらを直す。

第 2 部(Capture の処理フロー)は、[docs/architecture/42-guide-short-capture-transactions.md](../architecture/42-guide-short-capture-transactions.md) の設計(3-1 から 3-9)から作った。設計を変えるときは、先にそちらを直す。

第 3 部(rate limit と Redis)は、[docs/architecture/47-guide-rate-limit.md](../architecture/47-guide-rate-limit.md) の設計(3 と 10)と、実験の記録(9)から作った。数字(1.74 秒、0.41 秒、1 回の検査の時間)は、そこに出どころがある。設計を変えるときは、先にそちらを直す。

第 5 部(RLS)は、[docs/architecture/43-guide-row-level-security.md](../architecture/43-guide-row-level-security.md) の 2(技術の説明)と 3(設計)から作った。設計を変えるときは、先にそちらを直す。

第 6 部(AI 使用量の上限)は、[docs/architecture/55-guide-usage-limit.md](../architecture/55-guide-usage-limit.md) の 1 と 2 から作った。設計を変えるときは、先にそちらを直す。
