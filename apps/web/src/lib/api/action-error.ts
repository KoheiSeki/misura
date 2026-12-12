import { redirect } from "next/navigation";
import {
  ApiClientErrorPresentation,
  presentApiClientError,
} from "./client-error-message";
import { ApiClientError } from "./request-api";

type ActionError<TFieldErrors> = {
  status: "error";
  message: string;
  fieldErrors?: TFieldErrors;
};

export function toActionErrorState<TFieldErrors = never>(
  error: ApiClientError,
  mapFieldErrors?: (
    presentation: ApiClientErrorPresentation,
  ) => TFieldErrors | undefined,
): ActionError<TFieldErrors> {
  if (error.kind === "unauthenticated") {
    redirect("/login");
  }
  const presentation = presentApiClientError(error);
  if (presentation === null) {
    // 利用者が止めた操作。メッセージは出さない(空の文は、画面に何も出さない)
    return { status: "error", message: "" };
  }
  const fieldErrors = mapFieldErrors?.(presentation);
  return {
    status: "error",
    message: presentation.requestId
      ? `${presentation.message}（参照 ID: ${presentation.requestId}）`
      : presentation.message,
    ...(fieldErrors ? { fieldErrors } : {}),
  };
}
