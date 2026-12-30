"use client";

import type {
  CaptureMessageResponse,
  CaptureResponse,
  ScenarioResponse,
} from "@misura/api-client";
import {
  type FormEvent,
  startTransition,
  useActionState,
  useCallback,
  useState,
  useTransition,
} from "react";

import { ConfirmDialog } from "@/components/app/confirm-dialog";
import { callAction } from "@/lib/api/call-action";
import { formatJstTime } from "@/lib/date-time";

import {
  acceptCaptureScenarioAction,
  deleteCaptureAction,
  listCaptureMessagesAction,
  replyToCaptureAction,
  retryCaptureAction,
  unmarkScenarioDoneAction,
  updateCaptureAction,
} from "./actions";
import {
  initialUpdateCaptureActionState,
  type UpdateCaptureActionState,
} from "./capture-action-state";
import { CaptureDetailEditorView } from "./capture-detail-editor-view";
import {
  captureStatusMessage,
  isCaptureProcessing,
} from "./capture-processing-status";
import { scenarioSummary } from "./scenario-summary";
import { useCapturePolling } from "./use-capture-polling";

type CaptureDetailEditorProps = {
  captureId: string;
  defaultValue: string;
  initialStatus: string;
  timeLabel: string;
  initialClarificationText?: string | null;
  initialScenario?: ScenarioResponse | null;
  /** ページを開いたときの、やり取り。読めなかったときは、空の配列。 */
  initialMessages?: CaptureMessageResponse[];
};

/**
 * 記録の詳細の、状態と操作を持つ部分。表示は `CaptureDetailEditorView` に任せる。
 *
 * 処理中の間は、記録を読み直して、状態の変化を画面に映す。聞き返しに返信すると、
 * 記録は処理に戻り、同じ読み直しで、次の聞き返しか、決まった結果を待つ。やり取りは、
 * 画面で足さずに、サーバーから読み直す。表示と、保存された内容をずらさないため。
 */
export function CaptureDetailEditor({
  captureId,
  defaultValue,
  initialStatus,
  timeLabel,
  initialClarificationText,
  initialScenario,
  initialMessages = [],
}: CaptureDetailEditorProps) {
  const [status, setStatus] = useState(initialStatus);
  const [editing, setEditing] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [state, formAction, pending] = useActionState(
    async (
      previous: UpdateCaptureActionState,
      formData: FormData,
    ): Promise<UpdateCaptureActionState> => {
      const next = await callAction(() =>
        updateCaptureAction(captureId, previous, formData),
      );
      // 保存できたら、入力欄を閉じる。失敗したときは、開いたままにして、入力を残す
      if (next.status === "success") {
        setEditing(false);
      }
      return next;
    },
    initialUpdateCaptureActionState,
  );
  const [deletePending, startDeleteTransition] = useTransition();
  const [deleteError, setDeleteError] = useState<string>();
  const [retryPending, startRetryTransition] = useTransition();
  const [retryError, setRetryError] = useState<string>();
  const [clarificationText, setClarificationText] = useState<
    string | null | undefined
  >(initialClarificationText);
  const [scenario, setScenario] = useState<ScenarioResponse | null | undefined>(
    initialScenario,
  );
  const [messages, setMessages] =
    useState<CaptureMessageResponse[]>(initialMessages);
  const [replyPending, startReplyTransition] = useTransition();
  const [replyError, setReplyError] = useState<string>();
  // 読み直しに失敗しても、今のやり取りを出したままにする。副次の情報なので、
  // 画面にエラーを出さない
  const reloadMessages = useCallback(async () => {
    try {
      const result = await listCaptureMessagesAction(captureId);
      if (result.status === "success") {
        setMessages(result.data);
      }
    } catch {
      // 通信の失敗も、同じく、今のやり取りのままにする
    }
  }, [captureId]);
  const handlePolledCapture = useCallback(
    (capture: CaptureResponse) => {
      const apply = () => {
        setStatus(capture.status);
        setClarificationText(capture.clarificationText);
        setScenario(capture.scenario);
      };
      // 次の聞き返しは、メッセージとして増えている。読み直してから、状態を映す。
      // 先に映すと、新しい聞き返しがやり取りに出る前に、返信の欄が開くため。
      // ほかの完了(route が決まった、聞き返しの上限に達した)では増えないので、
      // 読み直さない
      if (capture.status === "completed" && capture.clarificationText) {
        void reloadMessages().then(apply);
        return;
      }
      apply();
    },
    [reloadMessages],
  );
  const { error: pollingError, retryPolling } = useCapturePolling({
    captureIds: isCaptureProcessing(status) ? [captureId] : [],
    onCapture: handlePolledCapture,
  });
  const [acceptPending, startAcceptTransition] = useTransition();
  const [acceptError, setAcceptError] = useState<string>();
  const [undoDonePending, startUndoDoneTransition] = useTransition();
  const [undoDoneError, setUndoDoneError] = useState<string>();
  const completed = status === "completed";
  const showClarification = completed && Boolean(clarificationText);
  const canReply = showClarification;
  const visibleScenario = completed && !showClarification ? scenario : null;

  // form の action に渡すと、失敗しても、送ったあとに React が欄を元に戻し、書いた内容が
  // 消える。それを避けるため、onSubmit から送る
  function handleUpdate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    startTransition(() => formAction(formData));
  }

  function handleDelete() {
    setConfirmingDelete(false);
    setDeleteError(undefined);
    startDeleteTransition(async () => {
      const result = await callAction(() => deleteCaptureAction(captureId));
      if (result.status === "error") {
        setDeleteError(result.message);
      }
    });
  }

  function handleAccept() {
    setAcceptError(undefined);
    startAcceptTransition(async () => {
      const result = await callAction(() =>
        acceptCaptureScenarioAction(captureId),
      );
      if (result.status === "error") {
        setAcceptError(result.message);
        return;
      }
      if (result.status === "success") {
        setScenario(result.data.scenario);
      }
    });
  }

  function handleUndoDone() {
    setUndoDoneError(undefined);
    startUndoDoneTransition(async () => {
      const result = await callAction(() =>
        unmarkScenarioDoneAction(captureId),
      );
      if (result.status === "error") {
        setUndoDoneError(result.message);
        return;
      }
      if (result.status === "success") {
        setScenario(result.data.scenario);
      }
    });
  }

  function handleReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = new FormData(event.currentTarget).get("body");
    if (typeof body !== "string" || body.trim().length === 0) {
      setReplyError("返信を入力してください。");
      return;
    }
    setReplyError(undefined);
    startReplyTransition(async () => {
      const result = await callAction(() =>
        replyToCaptureAction(captureId, body),
      );
      if (result.status === "error") {
        // 欄と入力は残す。書き直して、送り直せるように
        setReplyError(result.message);
        return;
      }
      if (result.status === "success") {
        setStatus(result.data.status);
        setClarificationText(result.data.clarificationText);
        await reloadMessages();
      }
    });
  }

  const editingDisabled = status === "processing" || status === "completed";

  function handleRetry() {
    setRetryError(undefined);
    startRetryTransition(async () => {
      const result = await callAction(() => retryCaptureAction(captureId));
      if (result.status === "error") {
        setRetryError(result.message);
        return;
      }
      if (result.status === "success") {
        setStatus(result.data.status);
      }
    });
  }

  return (
    <>
      <CaptureDetailEditorView
        defaultValue={defaultValue}
        timeLabel={timeLabel}
        statusMessage={canReply ? "聞き返し" : captureStatusMessage(status)}
        fieldError={
          state.status === "error" ? state.fieldErrors?.rawText : undefined
        }
        message={state.status === "idle" ? undefined : state.message}
        errorMessage={deleteError}
        pollingError={pollingError}
        pollingRetryButtonProps={{ onClick: retryPolling }}
        retryError={retryError}
        retryPending={retryPending}
        retryButtonProps={
          status === "failed" ? { onClick: handleRetry } : undefined
        }
        clarificationText={showClarification ? clarificationText : undefined}
        messages={messages.map((message) => ({
          position: message.position,
          role: message.role,
          body: message.body,
          timeLabel: formatJstTime(message.createdAt),
        }))}
        canReply={canReply}
        replyFormProps={{ onSubmit: handleReply }}
        replyPending={replyPending}
        replyError={replyError}
        scenarioSummary={
          visibleScenario ? scenarioSummary(visibleScenario) : undefined
        }
        scenarioAccepted={visibleScenario?.status === "accepted"}
        acceptButtonProps={
          visibleScenario?.status === "proposed"
            ? { onClick: handleAccept }
            : undefined
        }
        acceptPending={acceptPending}
        acceptError={acceptError}
        scenarioDone={Boolean(visibleScenario?.doneAt)}
        undoDoneButtonProps={
          visibleScenario?.doneAt ? { onClick: handleUndoDone } : undefined
        }
        undoDonePending={undoDonePending}
        undoDoneError={undoDoneError}
        editable={!editingDisabled}
        editing={editing && !editingDisabled}
        editButtonProps={{ onClick: () => setEditing(true) }}
        closeEditButtonProps={{ onClick: () => setEditing(false) }}
        updatePending={pending}
        updateFormProps={{ onSubmit: handleUpdate }}
        deletePending={deletePending}
        deleteButtonProps={{ onClick: () => setConfirmingDelete(true) }}
      />
      <ConfirmDialog
        open={confirmingDelete}
        title="この記録を削除"
        description="戻せない"
        confirmLabel="削除"
        onConfirm={handleDelete}
        onClose={() => setConfirmingDelete(false)}
      />
    </>
  );
}
