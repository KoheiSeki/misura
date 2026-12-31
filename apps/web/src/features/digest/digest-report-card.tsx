"use client";

import type { DigestReportResponse } from "@misura/api-client";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useActionRunner } from "@/lib/api/use-action-runner";

import { retryDigestReportAction } from "./actions";
import { DailyDigestBody } from "./daily-digest-body";
import {
  formatPeriodStart,
  parseDailyDigestContent,
  parseWeeklyReviewContent,
} from "./digest-content";
import { useDigestPolling } from "./use-digest-polling";
import { WeeklyReviewBody } from "./weekly-review-body";

const GENERATION_FAILED_MESSAGE = "作れませんでした。";

const FAILURE_MESSAGES: Readonly<Record<string, string>> = {
  generation_failed: GENERATION_FAILED_MESSAGE,
  review_provider_error: "要約のサービスにつながらず、作れませんでした。",
};

/**
 * `errorCode` を、利用者に見せる一言にする。
 *
 * API に新しい理由が足されても画面が壊れないよう、知らない値は
 * `generation_failed` と同じ文にする。
 */
function failureMessage(errorCode: string | null | undefined): string {
  return (
    (errorCode ? FAILURE_MESSAGES[errorCode] : undefined) ??
    GENERATION_FAILED_MESSAGE
  );
}

type DigestReportCardProps = {
  report: DigestReportResponse;
};

/**
 * 今日(朝のダイジェスト)か先週(週次レビュー)を 1 件、状態に合わせて出す。
 *
 * ready は中身を、pending は「作っています」を出し、3 秒おきに読み直す。failed は
 * 理由の一言と「もう一度作る」を出す。もう一度作るのに成功したら、返った pending の
 * 行に替えて読み直しを始める。失敗したときはボタンを残し、理由を alert に出す。
 * サーバー側のデータが変わったときは、呼び出し側が `key` を変えて、この state を作り直す。
 *
 * @param props.report - 表示するレポート
 */
export function DigestReportCard({
  report: initialReport,
}: DigestReportCardProps) {
  const [report, setReport] = useState(initialReport);
  const retry = useActionRunner(retryDigestReportAction, setReport);
  const { error: pollingError } = useDigestPolling({
    report,
    onReport: setReport,
  });
  const error = retry.error ?? pollingError;
  const isDaily = report.kind === "daily";
  const periodLabel = isDaily
    ? formatPeriodStart(report.periodStart)
    : `${formatPeriodStart(report.periodStart)}からの一週間`;

  return (
    <section aria-labelledby={`digest-${report.id}`}>
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-thread pb-2">
        <h2
          id={`digest-${report.id}`}
          className="font-heading text-lg leading-none tracking-[0.04em] text-ink"
        >
          {isDaily ? "今日" : "先週"}
        </h2>
        <time
          dateTime={report.periodStart}
          className="text-[13px] tabular-nums text-dusk"
        >
          {periodLabel}
        </time>
      </header>

      <div className="mt-3">
        {report.status === "ready" ? (
          isDaily ? (
            <DailyDigestBody
              content={parseDailyDigestContent(report.content)}
            />
          ) : (
            <WeeklyReviewBody
              content={parseWeeklyReviewContent(report.content)}
            />
          )
        ) : null}

        {report.status === "pending" ? (
          <div className="py-2">
            <p className="text-base text-ink">作っています</p>
            <p className="mt-1 text-sm leading-6 text-dusk">
              できあがると、ここに出ます。
            </p>
          </div>
        ) : null}

        {report.status === "failed" ? (
          <div className="flex flex-wrap items-center justify-between gap-3 py-2">
            <p className="text-base text-ink">
              {failureMessage(report.errorCode)}
            </p>
            <Button
              type="button"
              variant="ghost"
              onClick={() => retry.run(report.id)}
              disabled={retry.pending}
              className="h-8 rounded-full px-3 text-sm text-primary hover:bg-soft hover:text-primary"
            >
              {retry.pending ? "頼んでいます" : "もう一度作る"}
            </Button>
          </div>
        ) : null}

        {error ? (
          <p className="mt-2 text-sm text-destructive" role="alert">
            {error}
          </p>
        ) : null}
      </div>
    </section>
  );
}
