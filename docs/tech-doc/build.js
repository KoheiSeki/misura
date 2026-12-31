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
const DATE = process.env.DOC_DATE || "2027-01-01";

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
function card(x, y, w, h, head, lines, color, fs = 12) {
  box(SH.rect, { x, y, w, h, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
  box(SH.rect, { x, y, w: 0.08, h, fill: { color }, line: { color, width: 0 } });
  txt(head, { x: x + 0.25, y: y + 0.12, w: w - 0.4, h: 0.35, fontSize: 14, bold: true, color, valign: "middle" });
  txt(lines.map((l, i) => ({ text: l, options: { bullet: { indent: 14 }, breakLine: i < lines.length - 1, paraSpaceAfter: 5 } })),
    { x: x + 0.25, y: y + 0.55, w: w - 0.45, h: h - 0.65, fontSize: fs, color: NAVY, valign: "top" });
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

// アイコン: react-icons を SVG にして、sharp で PNG にし、pptx に埋め込む。使うスライドの前に、準備しておく
const ICONS = {};
async function loadIcons() {
  const React = require("react"), RDS = require("react-dom/server"), sharp = require("sharp"), fa = require("react-icons/fa6");
  const want = { file: fa.FaFileLines, brain: fa.FaBrain, branch: fa.FaCodeBranch, chat: fa.FaCommentDots, calendar: fa.FaCalendarCheck,
    cubes: fa.FaCubes, box: fa.FaBoxOpen, lock: fa.FaLock };
  for (const [k, Comp] of Object.entries(want)) {
    const svg = RDS.renderToStaticMarkup(React.createElement(Comp, { color: "#FFFFFF", size: 256 }));
    ICONS[k] = "image/png;base64," + (await sharp(Buffer.from(svg), { density: 300 }).resize(256, 256).png().toBuffer()).toString("base64");
  }
}
// 色つきの丸に、白いアイコンを置く
function badge(x, y, d, color, key) {
  box(SH.ellipse, { x, y, w: d, h: d, fill: { color }, line: { color, width: 0 } });
  cur.addImage({ data: ICONS[key], x: x + d * 0.22, y: y + d * 0.22, w: d * 0.56, h: d * 0.56 });
}
// 部品 1 つ分のカード。丸のアイコン、題、本文、種類の札(外部 API か、ルールか)
function part(x, y, w, h, color, key, title, body, tag, wide) {
  box(SH.rect, { x, y, w, h, fill: { color: "FFFFFF" }, line: { color, width: 1.5 } });
  badge(x + 0.12, y + 0.12, 0.5, color, key);
  txt(title, { x: x + 0.72, y: y + 0.1, w: wide ? 3.2 : w - 0.82, h: 0.54, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
  txt(body, { x: x + 0.14, y: y + 0.68, w: w - 0.28, h: h - (wide ? 0.72 : 1.0), fontSize: 10, color: NAVY, valign: "top" });
  const tw = wide ? 2.6 : w - 0.28, tx = wide ? x + w - tw - 0.14 : x + 0.14, ty = wide ? y + 0.2 : y + h - 0.32;
  box(SH.roundRect, { x: tx, y: ty, w: tw, h: 0.24, fill: { color }, line: { color, width: 0 }, rectRadius: 0.12 });
  txt(tag, { x: tx, y: ty, w: tw, h: 0.24, fontSize: 9.5, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
}
const arrow = (x1, y1, x2, y2, end = true) => box(SH.line, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
  flipH: x2 < x1, flipV: y2 < y1, line: Object.assign({ color: SLATE, width: 1.75 }, end ? { endArrowType: "triangle" } : {}) });

// 各スライドは、{ part, agenda, sub, fn } で登録する。part は、部の名前。agenda は、アジェンダに出す題。
// 表紙は 1 ページ目、アジェンダは 2 ページ目。内容のスライドは、3 ページ目から、登録した順に並ぶ
const entries = [];
const add = (part, agenda, sub, fn) => entries.push({ part, agenda, sub, fn });
const P1 = "第 1 部: DB 接続(Supabase のプーラー)";
const P2 = "第 2 部: 非同期処理(job のトランザクション)";
const P0 = "全体像";
const P3 = "第 3 部: rate limit(Redis)";
const P4 = "第 4 部: 聞き返しへの返信(設計)";
const P5 = "第 5 部: RLS(行レベルセキュリティ)";
const P6 = "第 6 部: AI 使用量の上限";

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

// 2 アジェンダ(登録した内容から、自動で作る)。2 段に組み、部の途中では段を変えない
const agenda = () => {
  body("AGENDA", "アジェンダ");
  const parts = [];
  entries.forEach((e, i) => {
    let p = parts.find((x) => x.name === e.part);
    if (!p) { p = { name: e.part, items: [] }; parts.push(p); }
    p.items.push({ n: p.items.length + 1, title: e.agenda, sub: e.sub, page: i + 3 });
  });
  const HEAD = 0.4, GAP = 0.16, PITCH = 0.5, TOP = 1.3, W = 5.95;
  const height = (p) => HEAD + p.items.length * PITCH + GAP;
  const half = parts.reduce((a, p) => a + height(p), 0) / 2;
  let used = 0, right = false, y = TOP;
  parts.forEach((p) => {
    // 部の真ん中が半分を過ぎたら、右の段に移る
    if (!right && used + height(p) / 2 > half) { right = true; y = TOP; }
    used += height(p);
    const x = right ? 0.5 + W + 0.43 : 0.5;
    txt(p.name, { x, y, w: W, h: 0.3, fontSize: 13, bold: true, color: TEAL, valign: "middle" });
    box(SH.line, { x, y: y + 0.32, w: W, h: 0, line: { color: LINE, width: 0.75 } });
    y += HEAD;
    p.items.forEach((it) => {
      box(SH.ellipse, { x: x + 0.05, y: y + 0.1, w: 0.3, h: 0.3, fill: { color: NAVY }, line: { color: NAVY, width: 0 } });
      txt(String(it.n), { x: x + 0.05, y: y + 0.1, w: 0.3, h: 0.3, fontSize: 10, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
      txt(it.title, { x: x + 0.5, y: y + 0.03, w: W - 1.1, h: 0.24, fontSize: 12.5, bold: true, color: NAVY, valign: "middle" });
      txt(it.sub, { x: x + 0.5, y: y + 0.27, w: W - 0.5, h: 0.2, fontSize: 10, color: SLATE, valign: "middle" });
      txt("p." + it.page, { x: x + W - 0.6, y: y + 0.03, w: 0.6, h: 0.24, fontSize: 11, color: SLATE, align: "right", valign: "middle" });
      y += PITCH;
    });
    y += GAP;
  });
};

// 0 全体アーキテクチャ: 3 つの実行単位と、データ、外部サービス
add(P0, "0. 全体アーキテクチャ", "3 つの実行単位と、データ、AI の繋がり", () => {
  body("0. 全体像", "全体アーキテクチャ: web、api、worker の 3 つで動く", "モジュラーモノリス。api と worker は、同じ Python パッケージを、別のコマンドで起動する。いまは、すべてローカルで動かしている");
  const node = (x, y, w, h, color, head, lines) => {
    box(SH.rect, { x, y, w, h, fill: { color: "FFFFFF" }, line: { color, width: 1.5 } });
    box(SH.rect, { x, y, w, h: 0.38, fill: { color }, line: { color, width: 0 } });
    txt(head, { x: x + 0.12, y, w: w - 0.24, h: 0.38, fontSize: 12.5, bold: true, color: "FFFFFF", valign: "middle" });
    txt(lines.map((l, i) => ({ text: l, options: { bullet: { indent: 12 }, breakLine: i < lines.length - 1, paraSpaceAfter: 3 } })),
      { x: x + 0.12, y: y + 0.46, w: w - 0.24, h: h - 0.52, fontSize: 11, color: NAVY, valign: "top" });
  };
  const lbl = (t, x, y, w, color = SLATE) => txt(t, { x, y, w, h: 0.4, fontSize: 9.5, bold: true, color, align: "center", valign: "bottom" });
  // 左: ブラウザと、横断の仕組み
  node(0.5, 1.6, 2.4, 0.9, SLATE, "ブラウザ", ["Supabase Auth でログイン"]);
  card(0.5, 2.9, 2.4, 3.75, "横断の仕組み", [
    "構造化 JSON ログ。requestId と traceId を付け、outbox で job に渡す",
    "RLS で、利用者ごとの行だけを見せる",
    "rate limit で、利用者ごとの回数を抑える",
    "outbox で、DB の保存と job を繋ぐ",
  ], TEAL, 10.5);
  arrow(2.9, 2.05, 3.4, 2.05);
  // 中: 実行単位
  node(3.4, 1.6, 4.3, 1.25, NAVY, "web(Next.js 16。Vercel 予定)", ["App Router、Server Actions", "生成した client で api を呼ぶ", "処理中は 3 秒ごとに polling"]);
  node(3.4, 3.2, 4.3, 1.85, TEAL, "api(FastAPI。Render 予定)", ["JWT 検証 → rate limit → サービス", "RLS が効くロールで DB に接続", "記録と outbox を同じ tx で保存", "重い処理は、worker に任せる"]);
  node(3.4, 5.35, 4.3, 1.3, ORANGE, "worker(arq。Render 予定)", ["relay(5 秒毎): outbox → arq", "記録の処理、digest、回復", "RLS を迂回するロールで DB に接続"]);
  arrow(5.55, 2.85, 5.55, 3.2);
  lbl("HTTPS + Bearer(JWT)", 5.65, 2.8, 2.0);
  // 右: データと外部サービス
  box(SH.rect, { x: 8.7, y: 1.6, w: 4.13, h: 5.05, fill: { color: LIGHT }, line: { color: LINE, width: 0.75, dashType: "dash" } });
  txt("データと外部サービス", { x: 8.85, y: 1.65, w: 3.8, h: 0.3, fontSize: 11.5, bold: true, color: SLATE, valign: "middle" });
  [["Supabase PostgreSQL + pgvector", ["業務データ、outbox", "session mode のプーラー経由"], NAVY],
   ["Supabase Auth", ["ログインと JWT", "api は JWKS で検証"], NAVY],
   ["Redis", ["arq のキュー", "rate limit のカウンター"], SLATE],
   ["AI", ["Jev: 分類", "OpenAI: 聞き返し、要約、埋め込み"], RED]].forEach((n, i) => {
    node(8.85, 2.0 + i * 1.15, 3.83, 1.03, n[2], n[0], n[1]);
  });
  arrow(7.7, 2.2, 8.7, 2.2);
  lbl("ログイン", 7.72, 1.82, 0.96);
  arrow(7.7, 4.1, 8.7, 4.1);
  lbl("SQL、rate limit", 7.72, 3.62, 0.96);
  arrow(7.7, 6.0, 8.7, 6.0);
  lbl("SQL、arq、AI", 7.72, 5.55, 0.96);
});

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

// 6 Capture の処理フロー: 短いトランザクションに分けた流れと、失敗、回復
add(P2, "4. Capture の処理フロー", "claim、AI の解析、complete の 3 段と、失敗、回復の分岐", () => {
  body("4. 処理フロー", "Capture の処理フロー: AI を待つ間は、DB を持たない", "DB を使う区間(tx)を短く 2 つに分け、AI の呼び出しは、その外に出す。止まっても、processing が見えるので、回復できる");
  const cols = [
    ["1", "api: 受付", "Capture と outbox を保存して commit。状態は pending", "DB", NAVY, "pending", SLATE],
    ["2", "relay と arq", "outbox を 5 秒ごとに、世代つきで arq へ送る", "Redis", SLATE, "pending", SLATE],
    ["3", "tx1: claim", "pending から processing へ(CAS)。AI の入力を読み、commit", "DB", TEAL, "processing", ORANGE],
    ["4", "AI の解析", "分類、確認質問、シナリオ、embedding。session を持たない(接続 0)", "AI", ORANGE, "processing", ORANGE],
    ["5", "tx2: complete", "結果と語を保存し、processing から completed へ", "DB", TEAL, "completed", TEAL],
  ];
  const w = 2.2, gap = 0.3325, y0 = 1.75;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (w + gap);
    box(SH.roundRect, { x, y: y0, w, h: 0.5, fill: { color: c[4] }, line: { color: c[4], width: 0 }, rectRadius: 0.08 });
    txt(c[1], { x: x + 0.1, y: y0, w: w - 0.2, h: 0.5, fontSize: 13, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    box(SH.ellipse, { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fill: { color: ORANGE }, line: { color: "FFFFFF", width: 1.5 } });
    txt(c[0], { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(c[2], { x, y: y0 + 0.58, w, h: 0.85, fontSize: 11, color: NAVY, align: "center", valign: "top" });
    txt([B("使うもの: ", { color: SLATE }), { text: c[3], options: { color: SLATE } }], { x, y: y0 + 1.45, w, h: 0.25, fontSize: 10.5, align: "center" });
    box(SH.roundRect, { x: x + 0.35, y: y0 + 1.75, w: w - 0.7, h: 0.32, fill: { color: c[6] }, line: { color: c[6], width: 0 }, rectRadius: 0.16 });
    txt("状態: " + c[5], { x: x + 0.35, y: y0 + 1.75, w: w - 0.7, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    if (i < cols.length - 1) box(SH.line, { x: x + w + 0.03, y: y0 + 0.25, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  txt("tx1 は AI の前に commit する。processing が他から見えるので、worker が落ちても、回復が拾える", { x: 0.5, y: 3.95, w: 12.33, h: 0.3, fontSize: 11.5, bold: true, color: ORANGE });
  const cw = (12.33 - 0.6) / 3, cy = 4.4, ch = 2.45;
  card(0.5, cy, cw, ch, "4 か 5 で失敗した(AI か保存)", [
    "最終でない試行: tx3 で release(processing から pending、同じ世代)し、Retry で 3 へ戻る",
    "最終試行: tx3 で failed にして、例外を送出",
    "release が失敗しても、Retry は隠さない(記録だけ残す)",
  ], RED);
  card(0.5 + cw + 0.3, cy, cw, ch, "worker が落ちた", [
    "processing のまま残る。release も failed も、書かれない",
    "recover_stalled_work(5 分ごと)が、10 分以上止まった行を、世代 +1 の pending にして、再予約。2 へ戻る",
    "Redis が空でも拾えるが、最大で約 15 分かかる",
  ], SLATE);
  card(0.5 + 2 * (cw + 0.3), cy, cw, ch, "重複した job、古い job", [
    "claim で CAS に負ける(世代違い、完了済み、処理中)と、何もせず終了",
    "complete で世代が違う(AI の間に、回復が世代を進めた)と、結果を捨てる(False)",
    "tx2 と tx3 は、どちらか一方だけ(実質 2 トランザクション)",
  ], TEAL);
});

// 7 AI の解析: CaptureAnalyzer の構成
add(P2, "5. AI の解析", "CaptureAnalyzer。外部 API の呼び出しと、ルールの判断", () => {
  body("5. AI の解析", "AI の解析(CaptureAnalyzer): 外部 API の呼び出しと、ルールの判断", "入力は、claim が読んだ値だけ。解析の間は、DB に触れない");
  const EXT = ORANGE, RULE = TEAL;
  // 入力
  box(SH.rect, { x: 0.5, y: 2.0, w: 2.0, h: 2.3, fill: { color: LIGHT }, line: { color: NAVY, width: 1.5 } });
  badge(0.62, 2.12, 0.5, NAVY, "file");
  txt("入力", { x: 1.22, y: 2.1, w: 1.2, h: 0.54, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
  txt([B("CaptureProcessingInput", { color: SLATE, fontSize: 9.5, breakLine: true }), { text: "", options: { breakLine: true, fontSize: 5 } },
    { text: "raw_text(本文)", options: { breakLine: true, paraSpaceAfter: 3 } }, { text: "timezone", options: { breakLine: true, paraSpaceAfter: 3 } },
    { text: "has_same_content_embedding", options: { fontSize: 9 } }], { x: 0.62, y: 2.75, w: 1.82, h: 1.5, fontSize: 10, color: NAVY, valign: "top" });
  // 解析器の枠
  box(SH.rect, { x: 2.8, y: 1.5, w: 7.75, h: 5.0, fill: { color: "F7F9FB" }, line: { color: NAVY, width: 1.25, dashType: "dash" } });
  txt("CaptureAnalyzer(DB を持たない)", { x: 3.0, y: 1.55, w: 5, h: 0.35, fontSize: 12.5, bold: true, color: NAVY, valign: "middle" });
  const cx = [3.0, 5.55, 8.1], cw = 2.2;
  part(cx[0], 2.0, cw, 1.6, EXT, "brain", "1. 分類", "本文を、category、緊急度、確信度に分ける(キーが無ければ fake)", "外部 API: Jev");
  part(cx[1], 2.0, cw, 1.6, RULE, "branch", "2. 正規化と route", "確信度が 0.70 以上なら、category が route。未満は clarify", "ルール(ローカル)");
  part(cx[2], 2.0, cw, 1.6, EXT, "chat", "3a. 確認質問", "route が clarify のときだけ。聞き返す文を作る", "外部 API: OpenAI(LLM)");
  part(cx[2], 3.72, cw, 1.6, RULE, "calendar", "3b. シナリオ", "shopping、reminder、expense のとき。題や期限を作る", "ルール(LLM なし)");
  part(cx[0], 5.45, 7.3, 0.95, EXT, "cubes", "4. embedding", "検索用のベクトル。本文が空白だけのとき、同じ本文のものが保存済みのときは、作らない", "外部 API: OpenAI(embedding)", true);
  // 注意書き
  box(SH.rect, { x: cx[0], y: 3.72, w: 3.45, h: 1.6, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
  badge(cx[0] + 0.12, 3.84, 0.4, SLATE, "lock");
  txt("DB を持たない", { x: cx[0] + 0.62, y: 3.84, w: 2.7, h: 0.4, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
  txt([{ text: "リポジトリも session も受け取らない(部品と時計だけ)", options: { bullet: { indent: 10 }, breakLine: true, paraSpaceAfter: 3 } },
    { text: "失敗は、例外のまま送出。再試行と failed は、job が決める", options: { bullet: { indent: 10 } } }],
    { x: cx[0] + 0.14, y: 4.32, w: 3.2, h: 0.95, fontSize: 10, color: NAVY, valign: "top" });
  // 矢印
  arrow(2.5, 2.775, 3.0, 2.775);
  arrow(cx[0] + cw, 2.775, cx[1], 2.775);
  arrow(cx[1] + cw, 2.775, cx[2], 2.775);
  arrow(cx[1] + cw / 2, 3.6, cx[1] + cw / 2, 4.52, false);
  arrow(cx[1] + cw / 2, 4.52, cx[2], 4.52);
  arrow(cx[2] + cw / 2, 5.32, cx[2] + cw / 2, 5.45);
  arrow(cx[2] + cw, 2.775, 10.43, 2.775, false);
  arrow(10.43, 2.775, 10.43, 5.925, false);
  arrow(10.43, 5.925, cx[0] + 7.3, 5.925);
  // 出力
  arrow(10.55, 4.2, 10.85, 4.2);
  box(SH.rect, { x: 10.85, y: 2.0, w: 1.98, h: 4.4, fill: { color: LIGHT }, line: { color: NAVY, width: 1.5 } });
  badge(10.97, 2.12, 0.5, NAVY, "box");
  txt("出力", { x: 11.6, y: 2.1, w: 1.1, h: 0.54, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
  txt([B("CaptureAnalysis", { color: SLATE, fontSize: 9.5, breakLine: true }), { text: "", options: { breakLine: true, fontSize: 5 } }].concat(
    ["category", "route", "urgency_score", "confidence", "question_version", "clarification_text", "scenario", "embedding"].map((f, i, a) => ({ text: f, options: { breakLine: i < a.length - 1, paraSpaceAfter: 3 } }))),
    { x: 11.0, y: 2.75, w: 1.75, h: 3.1, fontSize: 10, color: NAVY, valign: "top" });
  // 凡例と、呼び出し回数
  [[EXT, "外部 API"], [RULE, "ルール(ローカルの計算)"]].forEach((l, i) => {
    box(SH.rect, { x: 0.5 + i * 1.5, y: 6.68, w: 0.18, h: 0.18, fill: { color: l[0] }, line: { color: l[0], width: 0 } });
    txt(l[1], { x: 0.76 + i * 1.5, y: 6.62, w: 1.9, h: 0.3, fontSize: 10.5, color: NAVY, valign: "middle" });
  });
  txt([B("外部 API の呼び出しは 1 から 3 回", { color: TEAL }), { text: "(分類は必ず、確認質問は clarify のとき、embedding は作るとき)", options: { color: NAVY } }],
    { x: 4.6, y: 6.62, w: 8.23, h: 0.3, fontSize: 10.5, valign: "middle", align: "right" });
});

// 8 digest の処理フロー: capture と同じ考え方で、状態を足さない形
add(P2, "6. digest の処理フロー", "prepare、compose、complete の 3 段。状態は足さない", () => {
  body("6. 処理フロー", "digest の処理フロー: LLM を待つ間は、DB を持たない", "capture と同じく、DB を使う区間(tx)を 2 つに分け、LLM の呼び出しを外に出す。ただし、processing の状態は足さない");
  const cols = [
    ["1", "tx1: prepare", "行を読み、pending でなければ終了。daily は内容まで作る。weekly は集計と完了の題を読む。行は変えず、commit", "DB", TEAL, "pending", SLATE],
    ["2", "compose", "daily は、そのまま返す。記録の無い週は定型文。それ以外は、LLM を 1 回呼ぶ。session を持たない(接続 0)", "AI(LLM)", ORANGE, "pending", SLATE],
    ["3", "tx2: complete", "pending の行だけを ready にする。先に別の job が終えていれば、何もせず False", "DB", TEAL, "ready", TEAL],
  ];
  const w = 3.6, gap = (12.33 - 3 * w) / 2, y0 = 1.75;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (w + gap);
    box(SH.roundRect, { x, y: y0, w, h: 0.5, fill: { color: c[4] }, line: { color: c[4], width: 0 }, rectRadius: 0.08 });
    txt(c[1], { x: x + 0.1, y: y0, w: w - 0.2, h: 0.5, fontSize: 14, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    box(SH.ellipse, { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fill: { color: ORANGE }, line: { color: "FFFFFF", width: 1.5 } });
    txt(c[0], { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(c[2], { x: x + 0.1, y: y0 + 0.58, w: w - 0.2, h: 0.85, fontSize: 11.5, color: NAVY, align: "center", valign: "top" });
    txt([B("使うもの: ", { color: SLATE }), { text: c[3], options: { color: SLATE } }], { x, y: y0 + 1.45, w, h: 0.25, fontSize: 10.5, align: "center" });
    box(SH.roundRect, { x: x + 0.9, y: y0 + 1.75, w: w - 1.8, h: 0.32, fill: { color: c[6] }, line: { color: c[6], width: 0 }, rectRadius: 0.16 });
    txt("状態: " + c[5], { x: x + 0.9, y: y0 + 1.75, w: w - 1.8, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    if (i < cols.length - 1) box(SH.line, { x: x + w + 0.03, y: y0 + 0.25, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  txt("tx1 は行を書かない。processing の状態が無いので、失敗しても戻す処理(release)は要らず、再試行が tx1 から、そのままやり直す", { x: 0.5, y: 3.95, w: 12.33, h: 0.3, fontSize: 11.5, bold: true, color: ORANGE });
  const cw = (12.33 - 0.6) / 3, cy = 4.4, ch = 2.45;
  card(0.5, cy, cw, ch, "2 か 3 で失敗した(LLM か保存)", [
    "最終でない試行: 何も戻さず、Retry で 1 へ戻る(行は pending のまま)",
    "最終試行: 別の session で failed にして、例外を送出",
    "error_code は、種類だけ(LLM の障害は、専用の識別子)",
  ], RED);
  card(0.5 + cw + 0.3, cy, cw, ch, "重複した job", [
    "1 で pending でなければ、何もせず終了",
    "同時に届くと、claim が無いので、LLM を 2 回呼ぶことがある(費用だけ。まれなので許容)",
    "3 は pending の行だけを更新するので、遅れた結果は捨てられ、結果は正しい",
  ], TEAL);
  card(0.5 + 2 * (cw + 0.3), cy, cw, ch, "worker が落ちた、Redis が空", [
    "行は pending のまま(processing が無いので、回復の対象も pending)",
    "requeue_stalled_reports が、止まった pending の行に、outbox を足して再予約(世代なし。状態は変えない)",
    "Redis が空でも、今のままで動く",
  ], SLATE);
});

// 9 digest での AI の使い方: weekly の要約だけが LLM
add(P2, "7. digest での AI の使い方", "LLM は weekly の要約だけ。送るものと、失敗の扱い", () => {
  body("7. AI の使い方", "digest での AI の使い方: LLM を使うのは、weekly の要約 1 回だけ", "daily は、ルールだけで作る。weekly も、集計はルールで、文章の要約だけを LLM に頼む");
  const EXT = ORANGE, RULE = TEAL, cw = 2.85, gap = (12.33 - 4 * cw) / 3, y0 = 1.65, h = 2.0;
  const px = (i) => 0.5 + i * (cw + gap);
  part(px(0), y0, cw, h, RULE, "file", "1. 材料を集める", "先週の集計(記録、完了、未完了、期限超過の 4 つの件数)と、完了にしたシナリオの題(最大 20 件)を、DB から読む", "ルール(prepare。tx1)");
  part(px(1), y0, cw, h, EXT, "brain", "2. LLM に要約させる", "OpenAI(設定のモデル)に 1 回だけ。JSON の summary で返させる。timeout は 30 秒。呼び出しの中では再試行しない", "外部 API: OpenAI(LLM)");
  part(px(2), y0, cw, h, RULE, "branch", "3. 出力を検査する", "空、空白だけ、500 文字を超える要約は、再試行せず、定型文にする。切り詰めない(文の途中で切れるため)", "ルール(normalize_summary)");
  part(px(3), y0, cw, h, RULE, "box", "4. 保存する", "要約を内容に組み込み、使ったモデル名を summary_model に記録。pending を ready にする", "ルール(complete。tx2)");
  [0, 1, 2].forEach((i) => arrow(px(i) + cw, y0 + h / 2, px(i + 1), y0 + h / 2));
  txt("2 の間、DB の session は無い(接続 0)。LLM が遅くても、他の処理の接続を塞がない", { x: 0.5, y: 3.8, w: 12.33, h: 0.3, fontSize: 11.5, bold: true, color: ORANGE });
  const cw3 = (12.33 - 0.6) / 3, cy = 4.25, ch = 2.6;
  card(0.5, cy, cw3, ch, "LLM に送るもの、送らないもの", [
    "送る: 4 つの件数と、完了の題(1 件を 40 文字で切る)",
    "送らない: 本文の項目。題は本文の先頭を含み得るので、短く切る",
    "題は、system の指示とは別のメッセージに置く(題の中の指示に、従わせないため)",
  ], ORANGE);
  card(0.5 + cw3 + 0.3, cy, cw3, ch, "LLM を呼ばないとき", [
    "daily: Today と同じ順位付けと件数の集計だけで作る",
    "先週の記録が 0 件の週: 材料が無いので、定型文",
    "キーが無い環境(ローカル、CI): fake の要約器",
  ], TEAL);
  card(0.5 + 2 * (cw3 + 0.3), cy, cw3, ch, "失敗したとき", [
    "timeout、接続失敗、429、5xx: 例外にして、job が再試行(最大 3 回)。最終でも失敗なら、failed(review_provider_error)",
    "応答が JSON として読めない: 再試行せず、定型文で ready",
    "要約の呼び出しは、1 試行に 1 回(呼び出しの中では再試行しない)",
  ], RED);
});

// 10 rate limit のアーキテクチャ: 認証のあとで数え、Redis に記録し、超えたら 429
add(P3, "8. rate limit のアーキテクチャ", "認証のあとで数える流れ、4 つの規則、Redis が使えないときの扱い", () => {
  body("8. rate limit", "利用者ごとの回数の上限: 認証のあとで数え、Redis に記録する", "13 の経路に、規則を 1 つずつ付ける。上限を超えたら 429 と Retry-After。Redis が使えないときは、通す(fail-open)");
  const cols = [
    ["1", "リクエスト", "web から api へ。Authorization に JWT を付けて送る", "api", NAVY],
    ["2", "認証", "get_principal が JWT を検証して、利用者を決める。失敗は 401(数えない)", "api", NAVY],
    ["3", "RateLimited(規則)", "経路ごとに 1 つ。利用者と規則の組で、limiter.check を呼ぶ", "api", TEAL],
    ["4", "Redis", "窓ごとに直近の件数を読み(test)、すべて通れば、すべてに記録(hit)", "Redis", SLATE],
    ["5", "結果", "通れば本体へ。超えたら 429 と Retry-After。本文の検証(422)より前", "api", ORANGE],
  ];
  const w = 2.2, gap = 0.3325, y0 = 1.75;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (w + gap);
    box(SH.roundRect, { x, y: y0, w, h: 0.5, fill: { color: c[4] }, line: { color: c[4], width: 0 }, rectRadius: 0.08 });
    txt(c[1], { x: x + 0.1, y: y0, w: w - 0.2, h: 0.5, fontSize: 13, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    box(SH.ellipse, { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fill: { color: ORANGE }, line: { color: "FFFFFF", width: 1.5 } });
    txt(c[0], { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(c[2], { x, y: y0 + 0.58, w, h: 0.85, fontSize: 11, color: NAVY, align: "center", valign: "top" });
    txt([B("使うもの: ", { color: SLATE }), { text: c[3], options: { color: SLATE } }], { x, y: y0 + 1.42, w, h: 0.25, fontSize: 10.5, align: "center" });
    if (i < cols.length - 1) box(SH.line, { x: x + w + 0.03, y: y0 + 0.25, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  txt("規則は、コードの定数(同じ値を全員に)。利用者ごとの上限の表は、まだ持たない", { x: 0.5, y: 3.5, w: 12.33, h: 0.3, fontSize: 11.5, bold: true, color: ORANGE });
  table([
    [H("規則"), H("毎分"), H("毎時"), H("付ける経路")],
    [L("capture_create"), T("10"), T("200"), T("createCapture")],
    [L("ai_retry"), T("5"), T("60"), T("retryCapture、retryDigestReport")],
    [L("search"), T("30"), T("600"), T("searchCaptures(api が埋め込みを同期で呼ぶ)")],
    [L("default"), T("120"), T("なし"), T("残りの 9 経路")],
  ], { x: 0.5, y: 3.95, w: 6.9, colW: [1.6, 0.7, 0.7, 3.9], rowH: 0.3 });
  box(SH.rect, { x: 0.5, y: 5.9, w: 6.9, h: 0.95, fill: { color: "FFFFFF" }, line: { color: TEAL, width: 1.5 } });
  txt([B("1 日の最大 = min(毎分 x 1,440、毎時 x 24)", { color: TEAL, breakLine: true }),
    { text: "capture_create は、毎時 200 x 24 = 4,800 件。AI の費用の外側の歯止めは、OpenAI の hard limit と、Jev の月の上限(5 ドル)", options: { color: NAVY } }],
    { x: 0.7, y: 5.9, w: 6.5, h: 0.95, fontSize: 11.5, valign: "middle" });
  card(7.7, 3.95, 5.13, 1.55, "1 回の check", [
    "すべての窓を、数えずに調べる。通ったときだけ、すべてに記録",
    "複数の窓が拒否したら、いちばん長い待ち秒数を返す",
  ], TEAL);
  card(7.7, 5.6, 5.13, 1.25, "Redis が使えないとき", [
    "失敗と、0.3 秒を超える遅れは、要求を通す。rate_limit_unavailable を記録",
  ], RED);
});

// 11 Redis と limits の技術: moving window、Redis の中の形、timeout、依存の選択
add(P3, "9. Redis と limits の技術", "moving window、Redis の中の形、止まったときの待ち", () => {
  body("9. Redis の技術", "Redis と limits: moving window、キー、timeout", "数えるのは Python の limits。Redis は、時刻の記録を置く場所。数字は、ローカルの Redis 7.4 で測った");
  // 左: 窓の境目
  const x0 = 0.5, y0 = 1.65, W = 6.0, Hh = 2.95;
  box(SH.rect, { x: x0, y: y0, w: W, h: Hh, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
  txt("固定の窓だと、境目で、倍の回数が通る", { x: x0 + 0.15, y: y0 + 0.08, w: W - 0.3, h: 0.3, fontSize: 12.5, bold: true, color: NAVY });
  const by = y0 + 1.75, mid = x0 + W / 2;
  box(SH.line, { x: x0 + 0.3, y: by, w: W - 0.6, h: 0, line: { color: SLATE, width: 1.5 } });
  box(SH.line, { x: mid, y: y0 + 1.15, w: 0, h: 0.95, line: { color: RED, width: 1.5, dashType: "dash" } });
  txt("窓の境目", { x: mid - 0.7, y: y0 + 2.12, w: 1.4, h: 0.25, fontSize: 10.5, color: RED, align: "center" });
  for (let i = 0; i < 10; i++) {
    box(SH.rect, { x: mid - 0.12 - 0.17 * (i + 1) + 0.17, y: by - 0.32, w: 0.12, h: 0.28, fill: { color: ORANGE }, line: { color: ORANGE, width: 0 } });
    box(SH.rect, { x: mid + 0.12 + 0.17 * i, y: by - 0.32, w: 0.12, h: 0.28, fill: { color: ORANGE }, line: { color: ORANGE, width: 0 } });
  }
  txt("直前の 10 回", { x: mid - 2.2, y: y0 + 1.83, w: 2.0, h: 0.25, fontSize: 10.5, color: SLATE, align: "right" });
  txt("直後の 10 回", { x: mid + 0.2, y: y0 + 1.83, w: 2.0, h: 0.25, fontSize: 10.5, color: SLATE });
  txt("2 秒で、20 回が通る(上限は 10 回/分)", { x: x0 + 0.15, y: y0 + 0.6, w: W - 0.3, h: 0.3, fontSize: 11.5, bold: true, color: RED, align: "center" });
  txt([B("moving window: ", { color: TEAL }), { text: "リクエストごとの時刻を記録し、直近 60 秒の件数で数える。境目が無いので、通るのは 10 回。代わりに、1 回ごとに 1 件を Redis に置く", options: { color: NAVY } }],
    { x: x0 + 0.15, y: y0 + 2.4, w: W - 0.3, h: 0.55, fontSize: 11, valign: "top" });
  // 右: Redis の中の形
  table([
    [H("Redis の中(実測)"), H("値")],
    [L("キー"), T("misura:ratelimit:LIMITER/capture_create/<利用者>/10/1/minute", { fontSize: 10 })],
    [L("型と期限"), T("list(1 回の要求 = 1 要素。中身は時刻)。有効期限は、窓の長さ(毎分なら 60 秒)")],
  ], { x: 6.83, y: 1.65, w: 6.0, colW: [1.5, 4.5], rowH: 0.3 });
  table([
    [H("止まったときの待ち(実測)"), H("結果")],
    [L("timeout なし。応答しない Redis"), T("60 秒でも終わらない", BAD)],
    [L("接続と読み取りの timeout 0.3 秒(coredis)"), T("1.74 秒(内部で再試行する)", BAD)],
    [L("asyncio.timeout(0.3)で包む"), T("0.41 秒", GOOD)],
    [L("通常の 1 回の check(窓 1 つ / 2 つ)"), T("中央値 0.58 ms / 1.09 ms", GOOD)],
  ], { x: 6.83, y: 3.0, w: 6.0, colW: [3.9, 2.1], rowH: 0.3 });
  const cw = (12.33 - 0.6) / 3, cy = 5.0, ch = 1.85;
  card(0.5, cy, cw, ch, "redis-py を使う", [
    "limits[redis]。arq と同じクライアントで、coredis は入らない",
    "同期版と非同期版は別のクラス。limits.aio を使う",
  ], TEAL);
  card(0.5 + cw + 0.3, cy, cw, ch, "arq と同じ Redis を共有", [
    "キーは misura:ratelimit で始め、arq と混ぜない",
    "短い窓なので、空になっても数分で戻る。本番の往復は未確認",
  ], SLATE);
  card(0.5 + 2 * (cw + 0.3), cy, cw, ch, "止まっても、止めない", [
    "失敗と 0.3 秒の遅れは、通して記録(URL は記録しない)",
    "上限が効かない間は、OpenAI と Jev の月の上限が持つ",
  ], RED);
});

// 12 聞き返しのアーキテクチャ(設計): 返信を保存し、世代を進めて、もう一度分類する
add(P4, "10. 聞き返しのアーキテクチャ", "返信の保存、世代つきの再処理、3 回までの聞き返し", () => {
  body("10. 聞き返し", "聞き返しのアーキテクチャ: 返信を保存し、もう一度分類する", "設計(2026-12-28)。実装はこれから(api の PR、web の PR の順)。retry と同じ、世代つきの再処理に乗せる");
  const cols = [
    ["1", "詳細(web)", "聞き返しの下の欄に、返信を書く。空白だけは送らない", "web", NAVY],
    ["2", "api: 返信", "1 回の transaction で、状態を戻し、メッセージと outbox を足す。202", "DB", TEAL],
    ["3", "worker: claim", "relay が job に渡す。claim が、本文と、これまでの会話を読む", "DB、Redis", SLATE],
    ["4", "解析", "本文と会話で、もう一度分類。足りなければ、次の聞き返し(最大 3 回)", "AI", ORANGE],
    ["5", "complete", "分類と、新しい聞き返し(メッセージ)を保存。thread に出る", "DB", TEAL],
  ];
  const w = 2.2, gap = 0.3325, y0 = 1.75;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (w + gap);
    box(SH.roundRect, { x, y: y0, w, h: 0.5, fill: { color: c[4] }, line: { color: c[4], width: 0 }, rectRadius: 0.08 });
    txt(c[1], { x: x + 0.1, y: y0, w: w - 0.2, h: 0.5, fontSize: 13, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    box(SH.ellipse, { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fill: { color: ORANGE }, line: { color: "FFFFFF", width: 1.5 } });
    txt(c[0], { x: x - 0.1, y: y0 - 0.13, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(c[2], { x, y: y0 + 0.58, w, h: 0.95, fontSize: 11, color: NAVY, align: "center", valign: "top" });
    txt([B("使うもの: ", { color: SLATE }), { text: c[3], options: { color: SLATE } }], { x, y: y0 + 1.5, w, h: 0.25, fontSize: 10.5, align: "center" });
    if (i < cols.length - 1) box(SH.line, { x: x + w + 0.03, y: y0 + 0.25, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  // 状態の動き
  txt("記録の状態の動き", { x: 0.5, y: 3.65, w: 3, h: 0.3, fontSize: 11.5, bold: true, color: TEAL });
  const st = [["completed", "route = clarify", TEAL], ["pending", "世代 + 1", SLATE], ["processing", "claim", ORANGE], ["completed", "次の聞き返し か route 確定", TEAL]];
  const sw = 2.75, sg = (12.33 - 4 * sw) / 3;
  st.forEach((a, i) => {
    const x = 0.5 + i * (sw + sg);
    box(SH.roundRect, { x, y: 4.0, w: sw, h: 0.6, fill: { color: a[2] }, line: { color: a[2], width: 0 }, rectRadius: 0.1 });
    txt([B(a[0], { breakLine: true, fontSize: 12 }), { text: a[1], options: { fontSize: 10.5 } }], { x, y: 4.0, w: sw, h: 0.6, color: "FFFFFF", align: "center", valign: "middle" });
    if (i < st.length - 1) box(SH.line, { x: x + sw + 0.03, y: 4.3, w: sg - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  // 下: 表と、守っていること
  table([
    [H("位置"), H("話し手"), H("本文")],
    [L("1"), T("assistant"), T("牛乳を、買い物のリストに入れますか。")],
    [L("2"), T("user"), T("買い物のリストに入れて")],
    [L("3"), T("assistant"), T("どの店で買いますか。")],
  ], { x: 0.5, y: 5.2, w: 5.6, colW: [0.8, 1.3, 3.5], rowH: 0.3 });
  txt("capture_messages(主キーは capture_id と position。RLS 付き)", { x: 0.5, y: 4.85, w: 5.6, h: 0.3, fontSize: 11.5, bold: true, color: TEAL, valign: "middle" });
  card(6.4, 4.85, 3.0, 2.0, "返信を受ける条件", [
    "完了済みで、route が clarify で、聞き返しが残っている記録だけ",
    "それ以外と、同時の 2 回目は 409",
  ], RED, 11);
  card(9.6, 4.85, 3.23, 2.0, "守っていること", [
    "聞き返しは 3 回まで。返信は 500 文字まで",
    "本文は変えず、embedding は作り直さない",
    "返信の API は、毎分 5 回(AI_RETRY)",
  ], TEAL, 11);
});

// 11 RLS のアーキテクチャ: api は利用者を DB に伝え、policy が行を絞る。worker は迂回する
add(P5, "11. RLS のアーキテクチャ", "利用者を tx の先頭で DB に伝え、policy で行を絞る。worker だけが迂回する", () => {
  body("11. RLS", "RLS のアーキテクチャ: 利用者の行だけを、DB が見せる", "アプリの条件が消えても、他人の行を返さないための 2 つ目の防御。すべての表を、最初から RLS 付きで作る(docs 43)");
  const lane = (y, color, name, role) => {
    box(SH.rect, { x: 0.5, y, w: 12.33, h: 0.4, fill: { color }, line: { color, width: 0 } });
    txt(name, { x: 0.65, y, w: 4, h: 0.4, fontSize: 13, bold: true, color: "FFFFFF", valign: "middle" });
    txt(role, { x: 4.8, y, w: 7.9, h: 0.4, fontSize: 12, bold: true, color: "FFFFFF", align: "right", valign: "middle" });
  };
  const step = (x, y, w, h, color, n, head, text) => {
    box(SH.rect, { x, y, w, h, fill: { color: "FFFFFF" }, line: { color, width: 1.5 } });
    box(SH.ellipse, { x: x + 0.1, y: y + 0.1, w: 0.32, h: 0.32, fill: { color }, line: { color, width: 0 } });
    txt(n, { x: x + 0.1, y: y + 0.1, w: 0.32, h: 0.32, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(head, { x: x + 0.5, y: y + 0.08, w: w - 0.6, h: 0.36, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
    txt(text, { x: x + 0.12, y: y + 0.52, w: w - 0.24, h: h - 0.58, fontSize: 10.5, color: NAVY, valign: "top" });
  };
  lane(1.65, TEAL, "api", "ロール misura_runtime_user(RLS が効く)");
  const w = 2.85, gap = (12.33 - 4 * w) / 3, y1 = 2.15, h1 = 1.35;
  [["JWT を検証する", "get_principal が、JWT の sub を user_id にする"],
   ["tx の先頭で、利用者を伝える", "set_config('request.jwt.claims', {sub}, true)。tx の間だけ有効"],
   ["SQL を実行する", "アプリの user_id の条件は、残す。RLS は 2 つ目の防御"],
   ["policy が行を絞る", "user_id = auth.uid() の行だけが、見える、書ける"]].forEach((a, i) => {
    const x = 0.5 + i * (w + gap);
    step(x, y1, w, h1, TEAL, String(i + 1), a[0], a[1]);
    if (i < 3) box(SH.line, { x: x + w + 0.03, y: y1 + h1 / 2, w: gap - 0.06, h: 0, line: { color: SLATE, width: 1.75, endArrowType: "triangle" } });
  });
  lane(3.7, ORANGE, "worker", "ロール misura_worker_user(bypassrls で、RLS を迂回)");
  const y2 = 4.2, h2 = 0.95;
  step(0.5, y2, 6.05, h2, ORANGE, "A", "利用者を設定しない", "relay、recover、定期バッチは、利用者をまたいで、全行を扱う。job は、行から user_id を読んで動く");
  step(6.78, y2, 6.05, h2, ORANGE, "B", "bypassrls は、ログインのロールに付ける", "属性は、所属(グループ)で継承されない。グループに付けると、worker が 0 行しか見えない(実際に踏んだ)");
  card(0.5, 5.35, 3.95, 1.5, "閉じる向きに失敗する", ["設定が無い、空のとき、auth.uid() は NULL", "user_id = NULL は、どの行にも当たらず、0 行"], RED, 11);
  card(4.69, 5.35, 3.95, 1.5, "利用者の設定が、漏れない", ["第 3 引数は true。false だと、プールの接続に残る", "接続は、次の別の利用者に使い回される"], TEAL, 11);
  card(8.88, 5.35, 3.95, 1.5, "新しい表の作り方", ["最初から、enable row level security", "policy を付け、rls.verify.sql が、付け忘れを見つける"], SLATE, 11);
});

// 12 policy の書き方: using と with check の違い
add(P5, "12. using と with check", "読む条件と、書く条件。他人の行は 0 行になるか、エラーになるか", () => {
  body("12. RLS", "policy の書き方: using は「見える行」、with check は「書ける行」", "同じ条件を、両方に書く。違うのは、いつ判定されるか。表は、他人の行に当たったときの振る舞い");
  // 左: policy の SQL
  box(SH.rect, { x: 0.5, y: 1.7, w: 6.2, h: 2.3, fill: { color: NAVY }, line: { color: NAVY, width: 0 } });
  const code = ["create policy capture_messages_owner", "  on app.capture_messages", "  for all to misura_runtime", "  using      (user_id = (select auth.uid()))", "  with check (user_id = (select auth.uid()));"];
  txt(code.map((l, i) => ({ text: l, options: { breakLine: i < code.length - 1 } })),
    { x: 0.75, y: 1.8, w: 5.8, h: 2.1, fontSize: 12.5, fontFace: "Courier New", color: "FFFFFF", valign: "middle", paraSpaceAfter: 3 });
  // 右: 2 つの条件
  card(6.95, 1.7, 5.88, 1.1, "using: 既存の行に、かける条件", ["select で見える行。update と delete の対象になる行", "当たらない行は、無かったことになる"], TEAL, 11);
  card(6.95, 2.9, 5.88, 1.1, "with check: 書いたあとの行に、かける条件", ["insert する行、update で書き換えたあとの行", "当たらなければ、エラーにして、書かせない"], ORANGE, 11);
  // 表
  table([
    [H("操作"), H("判定するもの"), H("他人の行のとき(他人の user_id で書くとき)")],
    [L("select"), T("using"), T("見えない。0 行。エラーにはならない")],
    [L("update、delete"), T("using で対象を決める"), T("対象にならない。0 行。エラーにはならない", BAD)],
    [L("insert"), T("with check"), T("エラー: new row violates row-level security policy", BAD)],
    [L("update の新しい値"), T("with check"), T("自分の行を、他人の user_id に書き換えると、エラー", BAD)],
  ], { x: 0.5, y: 4.2, w: 12.33, colW: [2.2, 3.0, 7.13], rowH: 0.36 });
  card(0.5, 6.1, 12.33, 0.8, "書き方の決まり", ["(select auth.uid()) と包むと、行ごとに呼ばず、1 回だけ評価される。to public にはせず、misura_runtime だけに効かせる"], SLATE, 11);
});

// 13 AI 使用量の上限: job が始めに数え、達していたら、翌月の予約に付け替える
add(P6, "13. 上限で止める仕組み", "job が始めに回数を数え、達していたら、翌月の予約に付け替える", () => {
  body("13. AI 使用量の上限", "AI の月の上限: 記録の整理だけを止め、翌月 1 日に自動で再開する", "上限は 1 人あたり月 3,000 回。job が、AI を呼ぶ前に数える。再開は outbox の配送時刻で行うので、専用の定期処理は無い");
  const step = (x, y, w, h, color, head, text) => {
    box(SH.rect, { x, y, w, h, fill: { color: "FFFFFF" }, line: { color, width: 1.5 } });
    txt(head, { x: x + 0.1, y: y + 0.08, w: w - 0.2, h: 0.3, fontSize: 12, bold: true, color, valign: "middle" });
    txt(text, { x: x + 0.1, y: y + 0.42, w: w - 0.2, h: h - 0.48, fontSize: 11, color: NAVY, valign: "top" });
  };
  const lbl = (t, x, y, w, color, align = "center") => txt(t, { x, y, w, h: 0.25, fontSize: 11, bold: true, color, align, valign: "middle" });
  // 上段: いつもの流れ
  step(0.5, 2.0, 2.0, 1.25, NAVY, "outbox_events", "配送待ちの行。available_at を過ぎた行だけが対象");
  arrow(2.5, 2.62, 2.9, 2.62);
  step(2.9, 2.0, 1.65, 1.25, SLATE, "relay", "5 秒ごとに読み、arq に入れる");
  arrow(4.55, 2.62, 5.15, 2.62);
  box(SH.rect, { x: 4.95, y: 1.6, w: 5.45, h: 3.4, fill: { type: "none" }, line: { color: TEAL, width: 1.25, dashType: "dash" } });
  txt("process_capture_job の、最初の transaction", { x: 5.1, y: 1.63, w: 5.1, h: 0.32, fontSize: 11, bold: true, color: TEAL, valign: "middle" });
  step(5.15, 2.0, 1.6, 1.25, TEAL, "1. claim", "pending か on_hold を processing に");
  arrow(6.75, 2.62, 7.05, 2.62);
  step(7.05, 2.0, 1.6, 1.25, TEAL, "2. 数える", "ai_usage_events の、今月の行");
  arrow(8.65, 2.62, 8.95, 2.62);
  box(SH.diamond, { x: 8.95, y: 2.0, w: 1.25, h: 1.25, fill: { color: LIGHT }, line: { color: NAVY, width: 1.5 } });
  txt("上限?", { x: 8.95, y: 2.0, w: 1.25, h: 1.25, fontSize: 11, bold: true, color: NAVY, align: "center", valign: "middle" });
  arrow(10.2, 2.62, 10.95, 2.62);
  lbl("未満", 10.42, 2.32, 0.5, TEAL);
  step(10.95, 2.0, 1.88, 1.25, TEAL, "3. AI で整理", "tx の外で呼ぶ。終われば completed");
  // AI を呼ぶたびに残る記録。2 が数えるもの
  arrow(11.89, 3.25, 11.89, 3.65);
  step(10.95, 3.65, 1.88, 1.2, NAVY, "ai_usage_events", "AI を 1 回呼ぶごとに 1 行。2 が数える");
  // 下段: 上限に達したとき
  arrow(9.575, 3.25, 9.575, 3.65);
  lbl("達した", 9.65, 3.32, 0.7, ORANGE, "left");
  step(6.35, 3.65, 3.85, 1.2, ORANGE, "3'. 止める(hold_capture)", "記録: on_hold にし、世代を 1 つ進める\noutbox: 新しい世代の行を足す\n　available_at = 翌月 1 日 0 時");
  arrow(6.35, 4.25, 1.5, 4.25, false);
  arrow(1.5, 4.25, 1.5, 3.25);
  lbl("翌月 1 日 0 時(利用者の timezone)まで、", 1.65, 3.68, 3.2, ORANGE, "left");
  lbl("relay はこの行を拾わない", 1.65, 3.93, 3.2, ORANGE, "left");
  // 処理ごとの扱い
  txt("上限に達したとき、止まるのは 1 つだけ", { x: 0.5, y: 5.12, w: 12.33, h: 0.32, fontSize: 13, bold: true, color: NAVY, valign: "middle" });
  [["記録の保存", "続ける", "本文は、いつでも保存できる", TEAL],
   ["記録の整理", "止める", "返信と、やり直しの後の整理も。翌月 1 日に自動で行う", ORANGE],
   ["週の振り返り", "続ける", "集計は、いつもどおり。要約の文だけ、定型文にする", TEAL],
   ["検索", "続ける", "検索語の embedding も、回数には数える", TEAL]].forEach(([name, state, text, color], i) => {
    const w = 2.94, x = 0.5 + i * (w + 0.19), y = 5.5;
    box(SH.rect, { x, y, w, h: 1.3, fill: { color: LIGHT }, line: { color: LINE, width: 0.75 } });
    txt(name, { x: x + 0.15, y: y + 0.12, w: 1.6, h: 0.32, fontSize: 13, bold: true, color: NAVY, valign: "middle" });
    box(SH.roundRect, { x: x + w - 1.0, y: y + 0.14, w: 0.85, h: 0.28, fill: { color }, line: { color, width: 0 }, rectRadius: 0.14 });
    txt(state, { x: x + w - 1.0, y: y + 0.14, w: 0.85, h: 0.28, fontSize: 11, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    txt(text, { x: x + 0.15, y: y + 0.55, w: w - 0.3, h: 0.65, fontSize: 11.5, color: NAVY, valign: "top" });
  });
});

// 14 時間の流れ: 記録の行と、outbox の 2 行が、上限から翌月までにどう変わるか
add(P6, "14. 止まってから再開するまで", "記録と outbox の値の移り変わり。2 つの status の違い", () => {
  body("14. AI 使用量の上限", "止まってから再開するまで: 記録と outbox の行の移り変わり", "例: 日本の利用者が、12 月 20 日に上限に達していたとき。記録の状態と、outbox の状態は、別の列");
  const x0 = 3.3, xs = 4.75, xr = 9.9, x1 = 12.83; // 図の左端、止めた時、再開した時、右端
  const row = (y, name, sub) => {
    txt(name, { x: 0.5, y, w: 2.7, h: 0.27, fontSize: 12, bold: true, color: NAVY, valign: "middle" });
    txt(sub, { x: 0.5, y: y + 0.27, w: 2.7, h: 0.23, fontSize: 10.5, color: SLATE, valign: "middle" });
  };
  const bar = (a, b, y, color, text, light) => {
    box(SH.rect, { x: a + 0.03, y, w: b - a - 0.06, h: 0.5, fill: { color: light ? "FFFFFF" : color }, line: { color, width: 1.5, dashType: light ? "dash" : "solid" } });
    txt(text, { x: a + 0.05, y, w: b - a - 0.1, h: 0.5, fontSize: 11, bold: true, color: light ? color : "FFFFFF", align: "center", valign: "middle" });
  };
  // 時刻の目盛り
  [[xs, "12/20", "job が数えて、止める", ORANGE], [xr, "1/1 0:00", "relay が配送し、job が動く", TEAL]].forEach(([x, t, s, color]) => {
    txt([B(t, { fontSize: 14, color, breakLine: true }), { text: s, options: { fontSize: 11, color: SLATE } }], { x: x - 1.4, y: 1.6, w: 2.8, h: 0.5, align: "center", valign: "middle" });
    box(SH.line, { x, y: 2.15, w: 0, h: 2.62, line: { color, width: 1.5, dashType: "dash" } });
  });
  row(2.25, "captures.status", "記録の状態");
  bar(x0, xs, 2.25, SLATE, "pending");
  bar(xs, xr, 2.25, ORANGE, "on_hold(画面は、確認し続けない)");
  bar(xr, 11.4, 2.25, TEAL, "processing");
  bar(11.4, x1, 2.25, NAVY, "completed");
  row(2.9, "processing_generation", "記録の世代");
  bar(x0, xs, 2.9, SLATE, "1");
  bar(xs, x1, 2.9, NAVY, "2");
  row(3.55, "outbox: 世代 1 の行", "保存したときの予約");
  bar(x0, xs, 3.55, SLATE, "published");
  txt("この行の job が重複して届いても、世代が違うので、何もしない", { x: xs + 0.15, y: 3.55, w: 4.9, h: 0.5, fontSize: 11, color: SLATE, valign: "middle" });
  row(4.2, "outbox: 世代 2 の行", "止めたときに足す、翌月の予約");
  bar(xs, xr, 4.2, ORANGE, "pending(available_at = 1/1 0:00)", true);
  bar(xr, x1, 4.2, SLATE, "published");
  const w = 3.98, y = 5.0, h = 1.8;
  card(0.5, y, w, h, "なぜ on_hold を足すのか", ["pending のままだと、画面が処理中と見なして、確認し続ける", "回復の job は processing だけを戻すので、on_hold に触れない"], ORANGE, 11.5);
  card(0.5 + w + 0.195, y, w, h, "数えるのは、始めの 1 回だけ", ["1 件の途中では止めない。上限を数回超えることがある", "動くたびに数え直すので、早く届いても、また止まる"], TEAL, 11.5);
  card(0.5 + (w + 0.195) * 2, y, w, h, "待っている間にできること", ["本文の編集。翌月、新しい本文で整理する", "削除。翌月の予約も、一緒に消える", "上限の設定を上げても、翌月まで動かない"], NAVY, 11.5);
});

const only = process.env.ONLY ? Number(process.env.ONLY) : 0; // 確認用: ページ番号を指定すると、そのスライドだけ作る
if (!only || only === 1) cover();
if (!only || only === 2) agenda();
const out = process.env.OUT || "tech-doc.pptx";
(async () => {
  await loadIcons();
  entries.forEach((e, i) => { if (!only || only === i + 3) e.fn(); });
  await pres.writeFile({ fileName: out });
  if (applyTheme) await applyTheme(out, THEME);
})();
