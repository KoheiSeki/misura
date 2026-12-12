import Link from "next/link";

import { ErrorNotice } from "@/components/app/error-notice";
import { ReloadButton } from "@/components/app/reload-button";
import {
  presentApiClientError,
  type ApiErrorAction,
} from "@/lib/api/client-error-message";
import type { ApiClientError } from "@/lib/api/request-api";
import { ROUTES } from "@/lib/routes";

type ApiErrorMessageProps = {
  error: ApiClientError;
};

const LINK_CLASS =
  "text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary";

function actionFor(action: ApiErrorAction | undefined) {
  switch (action) {
    case "reload":
      return <ReloadButton />;
    case "login":
      return (
        <Link href={ROUTES.login} className={LINK_CLASS}>
          ログインする
        </Link>
      );
    case "home":
      return (
        <Link href={ROUTES.today} className={LINK_CLASS}>
          今日へ戻る
        </Link>
      );
    default:
      return undefined;
  }
}

/**
 * API の失敗を、1 文と、次の行動で出す。
 *
 * 文と行動は `presentApiClientError` が決める。利用者が止めた操作(中断)は、何も出さない。
 *
 * @param props.error - 取得か操作の失敗。
 */
export function ApiErrorMessage({ error }: ApiErrorMessageProps) {
  const presentation = presentApiClientError(error);
  if (presentation === null) {
    return null;
  }

  return (
    <ErrorNotice
      message={presentation.message}
      action={actionFor(presentation.action)}
      requestId={presentation.requestId}
    />
  );
}
