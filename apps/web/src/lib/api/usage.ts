import "server-only";

import { getMonthlyUsage, type MonthlyUsageResponse } from "@misura/api-client";
import { ApiResult, normalizeGeneratedResult } from "./request-api";
import { getServerApiContext } from "./server-context";

/**
 * 今月 AI を使った回数を、内訳と上限を付けて取得する。
 *
 * 1 回も使っていないときも成功になり、回数がすべて 0 で返る。
 *
 * @returns 今月の回数、内訳、上限。
 */
export async function getMonthlyUsageFromApi(): Promise<
  ApiResult<MonthlyUsageResponse>
> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await getMonthlyUsage({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
  });
  return normalizeGeneratedResult(result);
}
