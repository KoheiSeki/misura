import type { ReactNode } from "react";
import { redirect } from "next/navigation";

import { BackLink } from "@/components/app/back-link";
import { ApiErrorMessage } from "@/components/ui/api-error-message";
import { UsageView } from "@/features/usage/usage-view";
import { getMonthlyUsageFromApi } from "@/lib/api/usage";
import { requireUser } from "@/lib/auth/require-user";
import { ROUTES } from "@/lib/routes";

/**
 * 使用量の画面。今月 AI を使った回数と、上限、内訳を出す。
 *
 * 回数は、開くたびに API から読む。読めないときは、戻るリンクと見出しを残し、本文の
 * 場所にエラーを出す。
 */
export default async function UsagePage(): Promise<ReactNode> {
  await requireUser();
  const result = await getMonthlyUsageFromApi();
  if (!result.ok && result.error.kind === "unauthenticated") {
    redirect(ROUTES.login);
  }

  return (
    <section className="mx-auto w-full max-w-2xl px-5 pb-32 pt-4 sm:px-8">
      <BackLink href={ROUTES.settings} label="設定" />
      <h1 className="mt-6 font-heading text-lg leading-none tracking-[0.04em]">
        使用量
      </h1>
      <div className="mt-6">
        {result.ok ? (
          <UsageView usage={result.data} />
        ) : (
          <ApiErrorMessage error={result.error} />
        )}
      </div>
    </section>
  );
}
