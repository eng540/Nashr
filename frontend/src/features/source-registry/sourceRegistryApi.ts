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

export type CandidateEvidence = {
  unit_id: string; item_id: string; registration_id: string; content_sha256: string; unit_index: number; text: string;
};
export type UnitCandidate = {
  kind: "duplicates" | "contradicts" | "extends" | "possibly_related" | "polarity_conflict" | string;
  similarity: number; review_only: boolean; evidence: [CandidateEvidence, CandidateEvidence];
};
export type DiscoveryFinding = {
  category: "recurring_question" | "question_needs_answer_review" | string; summary: string; review_only: boolean;
  answer_checked: boolean; note: string; evidence: { unit_id: string; item_id: string; registration_id: string; content_sha256: string }[];
};
export type DiscoveryBlock = {
  review_only: boolean; findings: DiscoveryFinding[];
  limits: { units_capped: boolean; questions_capped: boolean; findings_capped: boolean };
  coverage: { units_total: number; units_used: number; questions_used: number; findings_found: number };
};
export type CandidatesResponse = {
  discovery?: DiscoveryBlock;
  heuristic_version: string; related_threshold: number; unit_count: number; truncated: boolean; candidates: UnitCandidate[];
  limits: { units_capped: boolean; pairs_capped: boolean; candidates_capped: boolean; items_capped: boolean };
  coverage: { units_total: number; units_used: number; pairs_examined: number; candidates_found: number; items_with_units: number; items_with_units_used: number; items_compared: number; pairs_eligible: number; items_loaded: number };
};

export type UnitRow = { id: string; unit_type: string; text: string; text_truncated?: boolean; state: "ok" | "source_changed" | "source_missing" | string; source_name: string | null; title: string };
export type UnitsResponse = { units: UnitRow[]; truncated: boolean; limit: number };
export type SourceOpen = {
  unit_id: string; state: "ok" | "source_changed" | "source_missing" | string; title: string; external_id: string; source_name: string | null; connector_kind: string | null;
  saved_text: string; span_start: number; span_end: number;
  context: { before: string; span: string; after: string; truncated_before: boolean; truncated_after: boolean } | null;
};

export type ComposeResult = {
  mode: string; source_count: number; unit_count: number; answer: string;
  pieces: { n: number; unit_id: string; unit_type: string; text: string; reference: { title: string; state: string; span_start: number; span_end: number } }[];
};
export const RELATION_KIND_LABELS: Record<string, string> = {
  supports: "تدعم", contradicts: "تناقض", extends: "توسّع", duplicates: "تكرّر", answers: "تجيب عن", derived_from: "مشتقة من",
};
export const MAX_COMPOSE_UNITS = 12;

export type TopicOpportunity = { question: string; rationale: string; sources: { title: string; url: string }[] };
export type TopicStartResult = {
  status: "ok" | "blocked"; blocker: { code: string; message: string } | null; opportunities: TopicOpportunity[]; sources_verified?: boolean; review_only?: boolean; seed?: string;
};

export type ItemRow = { id: string; title: string; external_id: string; missing_upstream: boolean; length: number };
export type ItemsResponse = { items: ItemRow[]; truncated: boolean; limit: number };
export type ItemWindow = {
  item_id: string; title: string; missing_upstream: boolean; content_sha256: string; offset: number; text: string; total: number;
  has_more: boolean; has_previous: boolean; max_unit_chars: number;
};

/** Unit routes answer with an Arabic message of their own; show it only when it is Arabic text, else a generic line. */
export function unitErrorText(status: number, payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  const msg = detail && typeof detail === "object" ? (detail as { message?: unknown }).message : null;
  if (typeof msg === "string" && /[\u0600-\u06FF]/.test(msg)) return msg;
  if (status === 401) return "انتهت الجلسة. سجّل الدخول مرة أخرى ثم أعد المحاولة.";
  if (status === 403) return "رُفض الطلب لأنه لم يبدأ من صفحة Nashr نفسها. أعد تحميل الصفحة.";
  if (status === 503) return "استيراد المصادر معطّل حتى تُضبط المصادقة على الخادم.";
  return "تعذر تنفيذ العملية.";
}

export const URL_KINDS = ["rss", "web"] as const;
export const FILE_KINDS = ["text", "docx", "epub", "transcript"] as const;
const BASE = "/api/source-registrations";

/** Arabic text for every backend reason code (kept in step with app/domain/source_errors.py by a Python test). */
export const CODE_MESSAGES: Record<string, string> = {
  URL_NOT_ALLOWED: "العنوان ليس عنوان http(s) عامًّا يمكن جلبه.",
  DNS_FAILED: "تعذّر تحديد عنوان الخادم في الوقت المناسب. أعد المحاولة بعد قليل.",
  FETCH_TIMEOUT: "استغرق المصدر وقتًا طويلًا في الرد.",
  FETCH_HTTP_ERROR: "ردّ المصدر بخطأ.",
  FETCH_FAILED: "تعذّر الوصول إلى المصدر.",
  TOO_LARGE: "حجم المحتوى أكبر من الحد المسموح.",
  TOO_MANY_REDIRECTS: "أعاد المصدر التوجيه مرات كثيرة.",
  ENCODING_UNSUPPORTED: "ترميز النص غير مدعوم أو لم يُحدَّد. اختر ترميزًا من القائمة.",
  CONTENT_UNREADABLE: "تعذّرت قراءة المحتوى بالصيغة المتوقعة.",
  CONTENT_EMPTY: "لم يُعثر على نص مقروء في المحتوى.",
  ARCHIVE_REJECTED: "الأرشيف يتجاوز حدود الحجم أو نسبة الضغط أو عدد الملفات.",
  DUPLICATE_ID: "يحتوي المصدر عناصر بالمعرّف نفسه.",
  INVALID_ITEM: "عنصر مستورد بلا معرّف ثابت.",
  STORAGE_ERROR: "فشل حفظ النتائج ولم يتغيّر شيء.",
  SOURCE_BUSY: "تجري مزامنة أو رفع لهذا المصدر الآن. انتظر حتى تنتهي ثم أعد المحاولة.",
  INTERNAL_ERROR: "فشلت المزامنة بشكل غير متوقع ولم يتغيّر شيء.",
};

export function reasonText(code: string | null): string {
  return code ? CODE_MESSAGES[code] ?? CODE_MESSAGES.INTERNAL_ERROR : "فشلت المزامنة.";
}

const STATUS_MESSAGES: Record<number, string> = {
  401: "انتهت الجلسة. سجّل الدخول مرة أخرى ثم أعد المحاولة.",
  403: "رُفض الطلب لأنه لم يبدأ من صفحة Nashr نفسها. أعد تحميل الصفحة.",
  404: "المصدر غير موجود.",
  409: "هذا المصدر مسجّل مسبقًا، أو لا يناسب نوعه هذه العملية.",
  429: "يجري فحص آخر الآن. انتظر قليلًا ثم أعد المحاولة.",
  413: "حجم الملف أكبر من الحد المسموح (20 ميغابايت).",
  503: "استيراد المصادر معطّل حتى تُضبط المصادقة على الخادم.",
};

/** Always Arabic. The backend's string details are English or about other pages (e.g. connections),
 *  so they are never shown; only status and reason code are mapped. */
export function errorText(status: number, payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const code = (detail as { code?: unknown }).code;
    if (typeof code === "string" && code in CODE_MESSAGES) return CODE_MESSAGES[code];
  }
  if (status === 422) return "تعذّر قبول المدخلات. تحقق من النوع والرابط.";
  return STATUS_MESSAGES[status] ?? "تعذر تنفيذ العملية.";
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorText(response.status, payload));
  return payload as T;
}

async function callUnits<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(unitErrorText(response.status, payload));
  return payload as T;
}

export const sourceRegistryApi = {
  items: (registrationId: string) => callUnits<ItemsResponse>(`/api/source-items?registration_id=${encodeURIComponent(registrationId)}&limit=50`),
  itemWindow: (itemId: string, offset: number) => callUnits<ItemWindow>(`/api/source-items/${itemId}/content?offset=${offset}&limit=4000`),
  createUnit: (body: { item_id: string; unit_type: string; span_start: number; span_end: number; expected_sha256: string }) =>
    callUnits<UnitRow>("/api/source-units", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  topicStart: (topic: string) =>
    callUnits<TopicStartResult>("/api/discovery/topic-start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ topic }) }),
  sourceStart: (registration_id: string) =>
    callUnits<TopicStartResult>("/api/discovery/source-start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ registration_id }) }),
  compose: (ids: string[]) => callUnits<ComposeResult>(`/api/source-units/compose?${ids.map((i) => `ids=${encodeURIComponent(i)}`).join("&")}`),
  relate: (body: { from_unit_id: string; to_unit_id: string; kind: string }) =>
    callUnits<{ id: string; kind: string; cross_source: boolean }>("/api/source-units/relations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  units: () => callUnits<UnitsResponse>("/api/source-units?limit=50"),
  openSource: (unitId: string) => callUnits<SourceOpen>(`/api/source-units/${unitId}/source`),
  list: () => call<SourceRegistration[]>(BASE),
  register: (body: { connector_kind: string; locator: string; display_name: string }) =>
    call<SourceRegistration>(BASE, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  candidates: () => call<CandidatesResponse>(`${BASE}/candidates?include_findings=true`),
  sync: (id: string) => call<SourceRegistration & { counts: Record<string, number> }>(`${BASE}/${id}/sync`, { method: "POST" }),
  upload: (id: string, file: File, charset?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (charset) form.append("charset", charset);
    return call<SourceRegistration & { counts: Record<string, number> }>(`${BASE}/${id}/upload`, { method: "POST", body: form });
  },
};
