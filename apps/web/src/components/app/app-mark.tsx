import type { ReactNode } from "react";

type AppMarkProps = {
  size?: number;
  /** true のとき、濃い 1 本の目盛りが時計回りに渡る、読み込み中の動きにする。 */
  loading?: boolean;
};

// 11 本の目盛りの座標。左下から時計回りに 270 度。下の 90 度は開ける。
// 値は、`docs/architecture/33-week10-5-ui-design.md` の「アプリのアイコン」と同じ。
const TICKS: readonly (readonly [number, number, number, number])[] = [
  [28.8, 71.2, 18.2, 81.8],
  [21.5, 59.3, 12.9, 62.1],
  [20.4, 45.3, 11.5, 43.9],
  [25.7, 32.4, 18.4, 27.1],
  [36.4, 23.3, 32.3, 15.3],
  [50.0, 20.0, 50.0, 5.0],
  [63.6, 23.3, 67.7, 15.3],
  [74.3, 32.4, 81.6, 27.1],
  [79.6, 45.3, 88.5, 43.9],
  [78.5, 59.3, 87.1, 62.1],
  [71.2, 71.2, 81.8, 81.8],
];

// 読み込み中の動きで、目盛りごとに開始をずらす値(`--i`)を、Tailwind のクラスで付ける。
// クラス名は、Tailwind が、ソースの文字列から拾うので、組み立てずに、全部書いておく
const TICK_INDEX_CLASSES: readonly string[] = [
  "[--i:0]",
  "[--i:1]",
  "[--i:2]",
  "[--i:3]",
  "[--i:4]",
  "[--i:5]",
  "[--i:6]",
  "[--i:7]",
  "[--i:8]",
  "[--i:9]",
  "[--i:10]",
];

// 読み込み中の目盛り。動き(`animate-loading-tick`、globals.css のテーマ)は、薄い状態(0.2)から
// 始まり、目盛りごとの開始のずれ(`--i` x 0.13 秒)をつける。動きを減らす設定のときは、
// 止めて、濃い状態(1)にする。クラスは、Tailwind がソースの文字列から拾うので、全部書いておく
const LOADING_TICK_CLASSES =
  "animate-loading-tick [stroke-opacity:0.2] [animation-delay:calc(var(--i)*0.13s)] motion-reduce:animate-none motion-reduce:[stroke-opacity:1]";

// 上の 1 本(6 番目)だけ、太く、不透明にする
const TOP_TICK_INDEX = 5;

/**
 * アプリのマーク。円の目盛り(11 本と中心の点)を、外枠なしで、Primary の色で描く。
 *
 * アプリのアイコンと同じ図にして、ヘッダーの地に直接置く。装飾なので、
 * スクリーンリーダーには読ませない(名前は、隣の文字が伝える)。
 *
 * `loading` のときは、全部の目盛りに、読み込み中の動きのクラスを付ける。動きは、globals.css の
 * テーマ(`--animate-loading-tick`)が決める(目盛りごとに、`--i` で開始をずらす)。
 *
 * @param props.size - 辺の長さ(px)。既定は 28。
 * @param props.loading - 読み込み中の動きにするか。既定は止めたまま。
 */
export function AppMark({
  size = 28,
  loading = false,
}: AppMarkProps): ReactNode {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 100 100"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
    >
      <g stroke="var(--color-primary)" strokeLinecap="round" fill="none">
        {TICKS.map(([x1, y1, x2, y2], index) => {
          const isTop = index === TOP_TICK_INDEX;
          return (
            <line
              key={index}
              x1={x1}
              y1={y1}
              x2={x2}
              y2={y2}
              strokeWidth={isTop ? 6 : 4.5}
              strokeOpacity={isTop ? undefined : 0.8}
              className={
                loading
                  ? `${LOADING_TICK_CLASSES} ${TICK_INDEX_CLASSES[index]}`
                  : undefined
              }
            />
          );
        })}
      </g>
      <circle cx="50" cy="50" r="11" fill="var(--color-primary)" />
    </svg>
  );
}
