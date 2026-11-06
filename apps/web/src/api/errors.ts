export function errorMessage(error: unknown): string {
  const cause = error as { response?: { data?: { detail?: unknown } }; message?: string };
  const detail = cause?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail
    && typeof detail.message === "string") return detail.message;
  return cause?.message || "加载失败，请稍后重试。";
}
