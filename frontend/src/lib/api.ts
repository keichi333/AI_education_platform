import type {
  BranchPublic, CreateBranchRequest, ResolveBranchResponse, SessionAnalyticsPublic,
  CourseChunksResponse, CourseSummary, Health, IngestRequest, IngestResponse, PathSnapshot,
  CommitPathRequest, LongTermProfilePublic, PreviewPathPublic,
  QuizHint, QuizResult, QuizSubmission, ReviewQueueResponse, ReviewStrategyId, Sample, SelectKpRequest,
  PushRemediationRequest, SelectKpResponse, SessionMessagesSnapshot, WidgetTelemetry,
} from "../types/tutor";

export const peekQuiz = (quizId: string) =>
  request<{ quiz_id: string; assistance_used: true }>(
    `/quizzes/${encodeURIComponent(quizId)}/peek`, { method: "POST" },
  );

const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(readonly status: number, readonly detail: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
    this.name = "ApiError";
  }
}

export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`${base}/api/v1${path}`, { cache: "no-store", ...init });
  if (response.ok) return response;

  const text = await response.text();
  let detail: unknown = text || `HTTP ${response.status}`;
  try {
    const body = JSON.parse(text);
    detail = body?.detail?.error_message ?? body?.error_message ?? body?.detail ?? body?.message ?? body ?? detail;
  } catch {
    // Proxies may return a plain text error.
  }
  throw new ApiError(response.status, detail);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await apiFetch(path, init)).json();
}

function post(body: unknown): RequestInit {
  if (body instanceof FormData) return { method: "POST", body };
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export const getHealth = (signal?: AbortSignal) => request<Health>("/health", { signal });
export const getSamples = () => request<Sample[]>("/samples");
export const listCourses = () => request<CourseSummary[]>("/courses");
export const getLearnerProfile = () => request<LongTermProfilePublic>("/learner-profile");
export const resetLearnerProfile = () =>
  request<LongTermProfilePublic>("/learner-profile/reset", { method: "POST" });

export type IngestInput = IngestRequest | FormData;
export const previewCoursePath = (payload: IngestInput) =>
  request<PreviewPathPublic>("/courses/preview-path", post(payload));
export const commitCoursePath = (body: CommitPathRequest) =>
  request<IngestResponse>("/courses/commit-path", post(body));
export const ingestCourse = (payload: IngestInput) =>
  request<IngestResponse>("/courses/ingest", post(payload));

export const getPath = (pathId: string) =>
  request<PathSnapshot>(`/paths/${encodeURIComponent(pathId)}`);

export const getSessionAnalytics = (sessionId: string) =>
  request<SessionAnalyticsPublic>(`/sessions/${encodeURIComponent(sessionId)}/analytics`);

function exportName(header: string, fallback: string) {
  const encoded = /filename\*\s*=\s*UTF-8'[^']*'([^;]+)/i.exec(header)?.[1];
  const plain = /filename\s*=\s*(?:"([^"]+)"|([^;]+))/i.exec(header);
  let name = plain?.[1] ?? plain?.[2] ?? fallback;
  if (encoded) {
    try { name = decodeURIComponent(encoded); } catch { /* Keep the ASCII filename. */ }
  }
  return name.trim().split(/[\\/]/).pop() || fallback;
}

export async function downloadSessionExport(sessionId: string, format: "json" | "csv") {
  try {
    const response = await apiFetch(`/sessions/${encodeURIComponent(sessionId)}/export?format=${format}`);
    const link = document.createElement("a");
    link.download = exportName(response.headers.get("Content-Disposition") ?? "",
      `tutor-session-${sessionId.slice(0, 8)}.${format}`);
    const url = URL.createObjectURL(await response.blob());
    try {
      link.href = url;
      document.body.append(link);
      link.click();
    } finally {
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    }
  } catch (cause) {
    throw new Error(`导出 ${format.toUpperCase()} 失败，请稍后重试。`, { cause });
  }
}

export const getReviewQueue = (pathId: string) =>
  request<ReviewQueueResponse>(`/paths/${encodeURIComponent(pathId)}/review-queue`);

export const updateReviewSettings = (pathId: string, settings: {
  desired_retention?: number; strategy_id?: ReviewStrategyId;
}) =>
  request<ReviewQueueResponse>(`/paths/${encodeURIComponent(pathId)}/review-settings`,
    post(settings));

export const selectKp = (pathId: string, payload: SelectKpRequest) =>
  request<SelectKpResponse>(`/paths/${encodeURIComponent(pathId)}/select-kp`, post(payload));

export const pushRemediation = (sessionId: string, payload: PushRemediationRequest) =>
  request<SelectKpResponse>(`/sessions/${encodeURIComponent(sessionId)}/remediation/push`, post(payload));

export const popRemediation = (sessionId: string, action: "return" | "cancel" = "cancel") =>
  request<SelectKpResponse>(`/sessions/${encodeURIComponent(sessionId)}/remediation/pop`, post({ action }));

export const getSessionMessages = (sessionId: string, threadId = "main") =>
  request<SessionMessagesSnapshot>(
    `/sessions/${encodeURIComponent(sessionId)}/messages?thread_id=${encodeURIComponent(threadId)}`,
  );

export const requestQuizHint = (quizId: string, level?: number) =>
  request<QuizHint>(`/quizzes/${encodeURIComponent(quizId)}/hint`,
    level === undefined ? { method: "POST" } : post({ level }));

export const getCourseChunks = (courseId: string, ids: string[]) =>
  request<CourseChunksResponse>(`/courses/${encodeURIComponent(courseId)}/chunks?ids=${encodeURIComponent(ids.join(","))}`);

export const submitQuiz = (quizId: string, payload: QuizSubmission) =>
  request<QuizResult>(`/quizzes/${encodeURIComponent(quizId)}/submit`, post(payload));

const branches = (sessionId: string) => `/sessions/${encodeURIComponent(sessionId)}/branches`;

export const createBranch = (sessionId: string, payload: CreateBranchRequest) =>
  request<BranchPublic>(branches(sessionId), post(payload));

export const listBranches = (sessionId: string) => request<BranchPublic[]>(branches(sessionId));

export const resolveBranch = (sessionId: string, branchId: string, action: "merge" | "close" = "merge") =>
  request<ResolveBranchResponse>(`${branches(sessionId)}/${encodeURIComponent(branchId)}/resolve`, post({ action }));

export async function sendWidgetTelemetry(sessionId: string, payload: WidgetTelemetry): Promise<void> {
  try {
    await apiFetch(`/sessions/${encodeURIComponent(sessionId)}/widget-telemetry`, post(payload));
  } catch {
    // Optional behavioral evidence must never block the experiment or change mastery.
  }
}
