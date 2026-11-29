export type SourceRegistration = {
  id: string;
  connector_kind: string;
  locator: string;
  display_name: string;
  active: boolean;
  last_sync_status: "NEVER_RUN" | "SUCCESS" | "FAILED" | string;
  last_sync_at: string | null;
  last_error: string | null;
  last_error_message: string | null;
  consecutive_failures: number;
  item_count: number;
  missing_upstream_count: number;
};

export const URL_KINDS = ["rss", "web"] as const;
export const FILE_KINDS = ["text", "docx", "epub"] as const;
const BASE = "/api/source-registrations";

/** The backend returns detail as a string, a {code,message} object, or a validation list. */
export function errorText(status: number, payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const m = (detail as { message?: unknown }).message;
    if (typeof m === "string") return m;
  }
  if (status === 503) return "استيراد المصادر معطّل حتى تُضبط المصادقة على الخادم.";
  if (status === 401) return "انتهت الجلسة. سجّل الدخول مرة أخرى.";
  return "تعذر تنفيذ العملية.";
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorText(response.status, payload));
  return payload as T;
}

export const sourceRegistryApi = {
  list: () => call<SourceRegistration[]>(BASE),
  register: (body: { connector_kind: string; locator: string; display_name: string }) =>
    call<SourceRegistration>(BASE, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  sync: (id: string) => call<SourceRegistration & { counts: Record<string, number> }>(`${BASE}/${id}/sync`, { method: "POST" }),
  upload: (id: string, file: File, charset?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (charset) form.append("charset", charset);
    return call<SourceRegistration & { counts: Record<string, number> }>(`${BASE}/${id}/upload`, { method: "POST", body: form });
  },
};
