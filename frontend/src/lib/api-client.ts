import type { components } from "./api-types";

/** API と通信の失敗を同じ形式で扱う例外。 */
export class ApiError extends Error {
  /** 状態コードと項目別の説明を保持する。 */
  constructor(
    message: string,
    public readonly status: number,
    public readonly code: string,
    public readonly fields: components["schemas"]["ErrorField"][] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** 未知の JSON が安全に参照できるオブジェクトか調べる。 */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** 統一されたエラー応答だけを抽出する。 */
function readError(value: unknown): components["schemas"]["ErrorBody"] | null {
  if (!isRecord(value) || !isRecord(value.error)) return null;
  const { code, message, fields } = value.error;
  if (typeof code !== "string" || typeof message !== "string") return null;
  return {
    code, message,
    fields: Array.isArray(fields) ? fields.filter(
      (field): field is components["schemas"]["ErrorField"] =>
        isRecord(field) && typeof field.name === "string" && typeof field.message === "string",
    ) : [],
  };
}

/** 同じオリジンの API を呼び、非 JSON の中継失敗も型付き例外に変える。 */
export async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...options,
      headers: { Accept: "application/json", ...(options?.body ? { "Content-Type": "application/json" } : {}), ...options?.headers },
    });
  } catch {
    throw new ApiError("通信できませんでした。接続を確認して、もう一度お試しください。", 0, "network_error");
  }
  if (response.ok && response.status === 204) return undefined as T;
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new ApiError("サーバーから正しい応答を受け取れませんでした。もう一度お試しください。", response.status, "invalid_response");
  }
  if (!response.ok) {
    const error = readError(data);
    throw new ApiError(error?.message ?? "処理に失敗しました。もう一度お試しください。", response.status, error?.code ?? "http_error", error?.fields);
  }
  return data as T;
}
