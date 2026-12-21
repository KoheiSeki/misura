const pptxgen = require("pptxgenjs");
// テーマの色を、pptx のテーマに書き込む補助。pptx スキルの scripts/apply_theme.js が使える環境でだけ、適用する
// (環境変数 APPLY_THEME_JS にパスを渡す)。無くても、スライドの色は、直接指定してあるので、見た目は変わらない
let applyTheme = null;
if (process.env.APPLY_THEME_JS) ({ applyTheme } = require(process.env.APPLY_THEME_JS));
const THEME = { name: "Misura Tech", headFontFace: "Arial", bodyFontFace: "Arial", colors: {
  dk1: "17233A", lt1: "FFFFFF", dk2: "0E7C86", lt2: "EEF2F6", accent1: "0E7C86", accent2: "17233A",
  accent3: "E08A1E", accent4: "5B6B82", accent5: "9FB3C8", accent6: "B23A48", hlink: "0E7C86", folHlink: "5B6B82" } };
const NAVY = "17233A", TEAL = "0E7C86", SLATE = "5B6B82", LIGHT = "EEF2F6", LINE = "9FB3C8", RED = "B23A48", ORANGE = "E08A1E";
const DOC = "Misura 技術資料";
const DATE = process.env.DOC_DATE || "2026-12-22";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.theme = { headFontFace: "Arial", bodyFontFace: "Arial" };
pres.title = "Misura 技術資料";
const SH = pres.ShapeType;
pres.defineSlideMaster({ title: "BODY", background: { color: "FFFFFF" }, objects: [
  { line: { x: 0.5, y: 7.0, w: 12.33, h: 0, line: { color: LINE, width: 0.5 } } },
  { text: { text: DOC + "  |  " + DATE, options: { x: 0.5, y: 7.07, w: 9, h: 0.25, fontSize: 9, color: SLATE, margin: 0 } } },
], slideNumber: { x: 12.0, y: 7.07, w: 0.83, h: 0.25, fontSize: 9, color: SLATE, align: "right" } });
pres.defineSlideMaster({ title: "DARK", background: { color: NAVY } });

let cur;
const box = (type, o) => cur.addShape(type, o);
const txt = (t, o) => cur.addText(t, Object.assign({ margin: 0, isTextBox: true }, o));
const B = (t, o = {}) => ({ text: t, options: Object.assign({ bold: true }, o) });

function body(section, title, lead) {
  cur = pres.addSlide({ masterName: "BODY" });
  txt(section, { x: 0.5, y: 0.25, w: 9, h: 0.25, fontSize: 11, bold: true, color: TEAL });
  txt(title, { x: 0.5, y: 0.5, w: 12.33, h: 0.6, fontSize: 26, bold: true, color: NAVY, valign: "middle" });
  if (lead) txt(lead, { x: 0.5, y: 1.12, w: 12.33, h: 0.35, fontSize: 13, color: SLATE, valign: "middle" });
  return cur;
}
function card(x, y, w, h, head, lines, color) {
  box(SH.rect, { x, y, w, h, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
  box(SH.rect, { x, y, w: 0.08, h, fill: { color }, line: { color, width: 0 } });
  txt(head, { x: x + 0.25, y: y + 0.12, w: w - 0.4, h: 0.35, fontSize: 14, bold: true, color, valign: "middle" });
  txt(lines.map((l, i) => ({ text: l, options: { bullet: { indent: 14 }, breakLine: i < lines.length - 1, paraSpaceAfter: 5 } })),
    { x: x + 0.25, y: y + 0.55, w: w - 0.45, h: h - 0.65, fontSize: 12, color: NAVY, valign: "top" });
}
const H = (t) => ({ text: t, options: { bold: true, color: "FFFFFF", fill: { color: NAVY }, fontSize: 12, valign: "middle" } });
const L = (t) => ({ text: t, options: { bold: true, color: NAVY, fill: { color: LIGHT }, fontSize: 11, valign: "middle" } });
const T = (t, o = {}) => ({ text: t, options: Object.assign({ color: NAVY, fontSize: 11, valign: "middle" }, o) });
const GOOD = { color: TEAL, bold: true }, BAD = { color: RED, bold: true };
const table = (rows, o) => cur.addTable(rows, Object.assign({ x: 0.5, w: 12.33, border: { type: "solid", color: LINE, pt: 0.5 }, margin: [0.03, 0.1, 0.03, 0.1], fontFace: "Arial" }, o));

// 2 つのモードの図。n 本のクライアントが、プーラーを通って、m 本のサーバー側の接続に対応する様子を描く。
// x, y0: 左上。hA: 図の本体の高さ。n と m が同じなら、1 対 1 に並べる。違えば、サーバー側を中央に寄せる
function diagram(x, y0, color, title, tag, n, m, caption, hA) {
  const W = 6.0, top = y0 + 0.4;
  box(SH.rect, { x, y: y0, w: W, h: 0.4, fill: { color }, line: { color, width: 0 } });
  txt(title, { x: x + 0.15, y: y0, w: 3, h: 0.4, fontSize: 15, bold: true, color: "FFFFFF", valign: "middle" });
  if (tag) txt(tag, { x: x + 3.2, y: y0, w: 2.65, h: 0.4, fontSize: 13, bold: true, color: "FFFFFF", align: "right", valign: "middle" });
  box(SH.rect, { x, y: top, w: W, h: hA, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
  const cx = x + 0.25, px = x + 2.4, sx = x + 4.8;
  const zt = top + 0.32, zb = top + hA - 0.4, cy = (zt + zb) / 2;
  txt("クライアント(アプリの接続)", { x: cx, y: top + 0.05, w: 2.2, h: 0.22, fontSize: 10, color: SLATE });
  txt("サーバー側の接続", { x: sx - 0.1, y: top + 0.05, w: 1.3, h: 0.22, fontSize: 10, color: SLATE, align: "right" });
  box(SH.roundRect, { x: px, y: zt, w: 1.5, h: zb - zt, fill: { color: "FFFFFF" }, line: { color, width: 1.75 }, rectRadius: 0.08 });
  txt("Supavisor\n(プーラー)", { x: px, y: zt, w: 1.5, h: zb - zt, fontSize: 12, bold: true, color: NAVY, align: "center", valign: "middle" });
  const ch = n > 4 ? 0.08 : 0.14, step = n > 1 ? (zb - zt - ch - 0.06) / (n - 1) : 0;
  const cys = Array.from({ length: n }, (_, i) => zt + 0.03 + i * step + ch / 2);
  const sys = n === m ? cys : Array.from({ length: m }, (_, i) => cy + (i - (m - 1) / 2) * 0.42);
  cys.forEach((yy) => {
    box(SH.roundRect, { x: cx, y: yy - ch / 2, w: 1.5, h: ch, fill: { color: NAVY }, line: { color: NAVY, width: 0 }, rectRadius: 0.04 });
    box(SH.line, { x: cx + 1.5, y: yy, w: px - cx - 1.5, h: 0, line: { color: SLATE, width: 1 } });
  });
  sys.forEach((yy) => {
    box(SH.line, { x: px + 1.5, y: yy, w: sx - px - 1.5, h: 0, line: { color: SLATE, width: 1 } });
    const sh = n === m ? Math.min(0.2, step - 0.04) : 0.2; // 1 対 1 のときは、間隔に収める
    box(SH.roundRect, { x: sx, y: yy - sh / 2, w: 1.0, h: sh, fill: { color }, line: { color, width: 0 }, rectRadius: 0.04 });
  });
  txt(caption, { x: x + 0.1, y: top + hA - 0.36, w: W - 0.2, h: 0.32, fontSize: 12, bold: true, color, align: "center", valign: "middle" });
}

// 各スライドは、{ part, agenda, sub, fn } で登録する。part は、部の名前。agenda は、アジェンダに出す題。
// 表紙は 1 ページ目、アジェンダは 2 ページ目。内容のスライドは、3 ページ目から、登録した順に並ぶ
const entries = [];
const add = (part, agenda, sub, fn) => entries.push({ part, agenda, sub, fn });
const P1 = "第 1 部: DB 接続(Supabase のプーラー)";

// 1 表紙(登録しない。最初に作る)
const cover = () => {
  cur = pres.addSlide({ masterName: "DARK" });
  box(SH.rect, { x: 0.8, y: 2.2, w: 0.12, h: 2.2, fill: { color: TEAL }, line: { color: TEAL, width: 0 } });
  txt("MISURA", { x: 1.2, y: 1.7, w: 11, h: 0.4, fontSize: 16, bold: true, color: "9FB3C8" });
  txt("技術資料", { x: 1.2, y: 2.2, w: 11, h: 0.9, fontSize: 44, bold: true, color: "FFFFFF", valign: "middle" });
  txt("設計、実装、検証の技術メモ", { x: 1.2, y: 3.1, w: 11, h: 0.7, fontSize: 24, color: "FFFFFF", valign: "middle" });
  txt("図を中心に、1 つの話題を 1 枚から数枚で説明する。話題が増えるたびに、部を足していく", { x: 1.2, y: 3.85, w: 11, h: 0.4, fontSize: 14, color: "9FB3C8" });
  txt(DATE, { x: 1.2, y: 6.6, w: 11.5, h: 0.3, fontSize: 11, color: "9FB3C8" });
};

// 2 アジェンダ(登録した内容から、自動で作る)
const agenda = () => {
  body("AGENDA", "アジェンダ");
  const parts = [];
  entries.forEach((e, i) => {
    let p = parts.find((x) => x.name === e.part);
    if (!p) { p = { name: e.part, items: [] }; parts.push(p); }
    p.items.push({ n: p.items.length + 1, title: e.agenda, sub: e.sub, page: i + 3 });
  });
  const total = parts.reduce((a, p) => a + p.items.length, 0);
  const pitch = Math.min(0.5, (6.85 - 1.3 - parts.length * 0.6) / total); // 項目が増えたら、間隔を詰める
  let y = 1.3;
  parts.forEach((p) => {
    txt(p.name, { x: 0.5, y, w: 12.33, h: 0.35, fontSize: 14, bold: true, color: TEAL, valign: "middle" });
    box(SH.line, { x: 0.5, y: y + 0.37, w: 12.33, h: 0, line: { color: LINE, width: 0.75 } });
    y += 0.45;
    p.items.forEach((it) => {
      box(SH.ellipse, { x: 0.6, y: y + 0.04, w: 0.38, h: 0.38, fill: { color: NAVY }, line: { color: NAVY, width: 0 } });
      txt(String(it.n), { x: 0.6, y: y + 0.04, w: 0.38, h: 0.38, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
      txt(it.title, { x: 1.2, y, w: 5.6, h: 0.46, fontSize: 14, bold: true, color: NAVY, valign: "middle" });
      txt(it.sub, { x: 6.9, y, w: 5.2, h: 0.46, fontSize: 11.5, color: SLATE, valign: "middle" });
      txt("p." + it.page, { x: 12.1, y, w: 0.73, h: 0.46, fontSize: 11.5, color: SLATE, align: "right", valign: "middle" });
      y += pitch;
    });
    y += 0.15;
  });
};

// 3 仕組み: 接続の階層と、4 つの「セッション」
add(P1, "1. 接続の仕組み", "リクエストから Postgres までの階層と、4 つの「セッション」", () => {
  body("1. 仕組み", "接続の階層と、4 つの「セッション」", "session mode の「クライアント」は、アプリのプールが持つ DB 接続 1 本。HTTP セッションでも、job でもない");
  const cols = [
    ["1", "リクエスト / job", "HTTP リクエスト(api)\narq の job(worker)", "短い(ms から数秒)", NAVY],
    ["2", "AsyncSession", "作業の単位。最初の SQL で\n接続を借り、commit か\nclose で返す", "短い(リクエスト、job)", NAVY],
    ["3", "アプリ側のプール", "SQLAlchemy のプール\n最大 5 本 / プロセス\n= プーラーのクライアント", "長い(プロセスが生きている間)", TEAL],
    ["", "Supavisor(プーラー)", "クライアント 1 本に\nサーバー側の接続 1 本を\n割り当てる(session mode)", "クライアントの接続の間", TEAL],
    ["4", "Postgres", "サーバー側の接続\n(Postgres のセッション。\nプロセス 1 つ)", "クライアントの接続の間", SLATE],
  ];
  const w = 2.2, gap = 0.333;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (w + gap);
    box(SH.roundRect, { x, y: 1.75, w, h: 0.65, fill: { color: c[4] }, line: { color: c[4], width: 0 }, rectRadius: 0.08 });
    txt(c[1], { x, y: 1.75, w, h: 0.65, fontSize: 13, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    if (c[0]) {
      box(SH.ellipse, { x: x - 0.1, y: 1.62, w: 0.32, h: 0.32, fill: { color: ORANGE }, line: { color: "FFFFFF", width: 1.5 } });
      txt(c[0], { x: x - 0.1, y: 1.62, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    }
    txt(c[2], { x, y: 2.5, w, h: 0.9, fontSize: 11, color: NAVY, align: "center", valign: "top" });
    txt([B("寿命: ", { color: SLATE }), { text: c[3], options: { color: SLATE } }], { x, y: 3.42, w, h: 0.5, fontSize: 10.5, align: "center", valign: "top" });
    if (i < cols.length - 1) box(SH.line, { x: x + w + 0.03, y: 2.075, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  txt([B("(1) ", { color: ORANGE }), { text: "HTTP セッション(ログイン状態。Cookie と JWT)は、DB の接続とは無関係。ここでの「セッション」は、(2) から (4) の 3 つ", options: { color: SLATE } }], { x: 0.5, y: 3.98, w: 12.33, h: 0.3, fontSize: 11 });
  box(SH.rect, { x: 0.5, y: 4.35, w: 12.33, h: 0.03, fill: { color: LINE }, line: { color: LINE, width: 0 } });
  txt("実測(ローカルの Supavisor、session mode。同時 60 個 x 3 回)", { x: 0.5, y: 4.45, w: 7, h: 0.3, fontSize: 12.5, bold: true, color: TEAL });
  [["AsyncSession", "180 個", NAVY, 4.3], ["アプリ側のプール", "5 本(pool_size 2 + max_overflow 3)", TEAL, 1.6], ["Postgres の接続", "5 本(pg_backend_pid が 5 種類)", SLATE, 1.6]].forEach((r, i) => {
    const y = 4.85 + i * 0.48;
    txt(r[0], { x: 0.5, y, w: 1.9, h: 0.4, fontSize: 11.5, bold: true, color: NAVY, valign: "middle" });
    box(SH.rect, { x: 2.45, y: y + 0.05, w: r[3], h: 0.3, fill: { color: r[2] }, line: { color: r[2], width: 0 } });
    txt(r[1], { x: 2.45 + r[3] + 0.12, y, w: 4, h: 0.4, fontSize: 11.5, color: NAVY, valign: "middle" });
  });
  box(SH.rect, { x: 8.3, y: 4.5, w: 4.53, h: 2.3, fill: { color: "FFFFFF" }, line: { color: TEAL, width: 1.5 } });
  txt([B("結論", { color: TEAL, breakLine: true }), { text: "多数のリクエストと job が、少数の接続を順番に使い回す。接続は、リクエストが終わっても閉じず、プロセスが生きている間、サーバー側の接続を専有し続ける。", options: { color: NAVY } }],
    { x: 8.5, y: 4.5, w: 4.13, h: 2.3, fontSize: 12, valign: "middle" });
});

// 4 session mode と transaction mode を、1 枚で比べる
add(P1, "2. session mode と transaction mode", "図と表で、1 枚で比べる", () => {
  body("2. 比較", "session mode と transaction mode", "違いは、「サーバー側の接続を、いつ、誰に割り当てるか」");
  diagram(0.5, 1.6, TEAL, "session mode", "Misura の選択", 4, 4, "クライアント 4 本 = サーバー側の接続 4 本(1 対 1)", 1.45);
  diagram(6.83, 1.6, SLATE, "transaction mode", "", 6, 2, "クライアント 6 本 → サーバー側の接続 2 本(束ねる)", 1.45);
  table([
    [H("観点"), H("session mode(port 5432)"), H("transaction mode(port 6543)")],
    [L("接続の持ち方"), T("接続している間、サーバー側の接続を専有する"), T("トランザクションの間だけ借りて、終わると返す")],
    [L("多重化"), T("なし。DB への接続数は、アプリ側のプールで決まる"), T("あり。少数の接続に、多数のクライアントを束ねる", GOOD)],
    [L("prepared statement"), T("使える(直接の接続と同じ)", GOOD), T("使えない。切ると、1 問い合わせの往復が約 2 回増える", BAD)],
    [L("SET、advisory lock"), T("使える。プールでは、状態が次の利用者に漏れうる"), T("使えない。set_config(…, true) は使える")],
    [L("速度(往復 10 ms、3 問い合わせ)"), T("67 ms(直接の接続は 66 ms)", GOOD), T("147 ms(キャッシュ無効)", BAD)],
    [L("向く用途"), T("常駐プロセス。migration、pg_dump"), T("短命なインスタンスが多数。接続数が足りないとき")],
  ], { y: 3.55, colW: [2.9, 4.7, 4.73], rowH: 0.3 });
  box(SH.rect, { x: 0.5, y: 6.25, w: 12.33, h: 0.6, fill: { color: "FFFFFF" }, line: { color: TEAL, width: 1.5 } });
  txt([B("Misura は session mode。", { color: TEAL }), { text: "DB に接続するのは、常駐する api と worker だけ。接続数は 2 x (2 + 3) = 10 本。足りなくなったら、transaction mode に戻す。", options: { color: NAVY } }],
    { x: 0.7, y: 6.25, w: 11.93, h: 0.6, fontSize: 11.5, valign: "middle" });
});

// 5 測定と選択
add(P1, "3. 測定と、Misura の選択", "prepared statement の影響、接続数の式、運用", () => {
  body("3. 測定と選択", "測定結果と、Misura の設定", "3 種類の問い合わせ 1 組(一覧、件数、ID 検索)を、1 本の接続で 200 回流した中央値");
  cur.addChart(pres.charts.BAR, [
    { name: "直接(キャッシュ有効)", labels: ["往復 10 ms", "往復 30 ms"], values: [65.6, 169.6] },
    { name: "session mode(キャッシュ有効)", labels: ["往復 10 ms", "往復 30 ms"], values: [66.9, 172.6] },
    { name: "transaction mode(キャッシュ無効)", labels: ["往復 10 ms", "往復 30 ms"], values: [147.9, 377.7] },
  ], { x: 0.5, y: 1.55, w: 6.3, h: 3.6, barDir: "col", barGrouping: "clustered", chartColors: [SLATE, TEAL, RED],
    showLegend: true, legendPos: "b", legendFontSize: 10, legendColor: NAVY, showValue: true, dataLabelFontSize: 10, dataLabelColor: NAVY, dataLabelFormatCode: "0",
    catAxisLabelColor: NAVY, catAxisLabelFontSize: 11, valAxisLabelColor: SLATE, valAxisLabelFontSize: 10, valGridLine: { color: "D5DDE6", size: 0.5 }, catGridLine: { style: "none" },
    showValAxisTitle: true, valAxisTitle: "ms(1 組 = 3 問い合わせ)", valAxisTitleFontSize: 10, valAxisTitleColor: SLATE, showTitle: false });
  box(SH.rect, { x: 7.1, y: 1.55, w: 5.73, h: 1.6, fill: { color: NAVY }, line: { color: NAVY, width: 0 } });
  txt("DB への接続数 = プロセス数 x (pool_size + max_overflow)", { x: 7.2, y: 1.65, w: 5.53, h: 0.4, fontSize: 12, bold: true, color: "9FB3C8", align: "center", valign: "middle" });
  txt("2 x (2 + 3) = 10 本", { x: 7.2, y: 2.05, w: 5.53, h: 0.7, fontSize: 32, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
  txt("api と worker。プロセスを増やす前に、この式を確かめる", { x: 7.2, y: 2.75, w: 5.53, h: 0.3, fontSize: 11, color: "9FB3C8", align: "center" });
  table([
    [H("設定"), H("値"), H("なぜ")],
    [L("pool_size / max_overflow"), T("2 / 3"), T("接続数は、プールの大きさで決まる")],
    [L("pool_pre_ping"), T("True"), T("死んだ接続を、使う前に検出する")],
    [L("statement のキャッシュ"), T("既定"), T("session mode は使える。切ると往復が増える")],
  ], { x: 7.1, y: 3.3, w: 5.73, colW: [2.2, 0.75, 2.78], rowH: 0.3 });
  card(0.5, 5.3, 12.33, 1.55, "運用と、戻す条件", [
    "migration と pg_dump は、直接の接続か、session mode のプーラー(transaction mode では流さない。直接の接続は IPv6 のみ)",
    "プロセスが増え、接続数の式がプーラーの上限を超えたら、transaction mode に戻す(キャッシュ無効、NullPool)",
    "未確認: 本番のプーラーの接続数の上限(既定 15 の見込み)、データが増えたときのサーバー側の計画時間",
  ], ORANGE);
});

const only = process.env.ONLY ? Number(process.env.ONLY) : 0; // 確認用: ページ番号を指定すると、そのスライドだけ作る
if (!only || only === 1) cover();
if (!only || only === 2) agenda();
entries.forEach((e, i) => { if (!only || only === i + 3) e.fn(); });
const out = process.env.OUT || "tech-doc.pptx";
(async () => {
  await pres.writeFile({ fileName: out });
  if (applyTheme) await applyTheme(out, THEME);
})();
