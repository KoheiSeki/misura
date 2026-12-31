/**
 * 使った割合を、棒の長さに使う 0 から 100 の整数にする。
 *
 * 小数は切り捨てる。四捨五入すると、上限の前に 100 になるため。上限を超えたら 100 で
 * 止め、棒が枠からはみ出さないようにする。
 *
 * @param count - 使った回数。
 * @param limit - 満杯にする回数。0 なら、割合は 0 とする。
 * @returns 0 から 100 の整数。
 */
export function usagePercent(count: number, limit: number): number {
  if (limit <= 0) {
    return 0;
  }
  return Math.min(100, Math.floor((count / limit) * 100));
}

/**
 * 使った割合を、画面に出す文字にする。
 *
 * 使っているのに「0%」と出ると、数えていないように見えるので、「1% 未満」と出す。
 *
 * @param count - 使った回数。
 * @param limit - 上限の回数。
 * @returns `41%` の形の文字列。1% に届かないときは `1% 未満`。
 */
export function formatUsagePercent(count: number, limit: number): string {
  const percent = usagePercent(count, limit);
  return percent === 0 && count > 0 ? "1% 未満" : `${percent}%`;
}
