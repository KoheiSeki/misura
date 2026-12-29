import type { ReactNode } from "react";
import { notFound, redirect } from "next/navigation";

import { ApiErrorMessage } from "@/components/ui/api-error-message";
import { CaptureDetailEditor } from "@/features/capture/capture-detail-editor";
import {
  getCaptureFromApi,
  listCaptureMessagesFromApi,
} from "@/lib/api/capture";
import { requireUser } from "@/lib/auth/require-user";
import { formatJstDateTime } from "@/lib/date-time";

type CaptureDetailPageProps = {
  params: Promise<{ captureId: string }>;
};

/**
 * 記録の詳細のページ。記録と、そのやり取りを読み、`CaptureDetailEditor` に渡す。
 *
 * 記録とやり取りは、並べて読む。やり取りは記録の id だけで読めるので、待ち合わせる
 * 理由が無いため。やり取りが読めなくても、ページは出す。副次の情報で、詳細の全体を
 * 壊さないため。そのときは、今までどおり、聞き返し文だけを出す。
 *
 * @param params - URL の `captureId`。
 * @returns 記録の詳細。記録が無ければ not found、未認証ならログインへ移る。
 */
export default async function CaptureDetailPage({
  params,
}: CaptureDetailPageProps): Promise<ReactNode> {
  await requireUser();

  const { captureId } = await params;
  const [result, messagesResult] = await Promise.all([
    getCaptureFromApi(captureId),
    listCaptureMessagesFromApi(captureId),
  ]);
  if (!result.ok) {
    if (result.error.kind === "unauthenticated") {
      redirect("/login");
    }

    if (
      result.error.kind === "problem" &&
      result.error.problem.status === 404
    ) {
      notFound();
    }

    return <ApiErrorMessage error={result.error} />;
  }

  return (
    <main className="mx-auto w-full max-w-2xl">
      <CaptureDetailEditor
        captureId={result.data.id}
        defaultValue={result.data.rawText}
        initialStatus={result.data.status}
        timeLabel={formatJstDateTime(result.data.createdAt)}
        initialClarificationText={result.data.clarificationText}
        initialScenario={result.data.scenario}
        initialMessages={messagesResult.ok ? messagesResult.data : []}
      />
    </main>
  );
}
