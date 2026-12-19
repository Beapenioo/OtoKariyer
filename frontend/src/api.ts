import type {
  AgentSessionResult,
  DiscoveryStats,
  ExecutionLogItem,
  HealthResponse,
  JobDetail,
  JobStatus,
  JobSummary,
  SearchConfig,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });

  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) {
        message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/health"),

  listJobs: (status?: string) =>
    request<JobSummary[]>(status ? `/api/jobs?status=${encodeURIComponent(status)}` : "/api/jobs"),

  getJob: (jobId: number) => request<JobDetail>(`/api/jobs/${jobId}`),

  updateJobStatus: (jobId: number, status: JobStatus) =>
    request<{ id: number; status: JobStatus }>(`/api/jobs/${jobId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),

  deleteJob: (jobId: number) =>
    request<{ deleted: boolean; id: number }>(`/api/jobs/${jobId}`, { method: "DELETE" }),

  scoreJob: (jobId: number) =>
    request<{ job_id: number; status: JobStatus }>(`/api/jobs/${jobId}/score`, { method: "POST" }),

  scoreBatch: (limit = 10) =>
    request<{ processed: number; scored: number; failed: number }>("/api/jobs/score-batch", {
      method: "POST",
      body: JSON.stringify({ limit }),
    }),

  tailorCv: (jobId: number) =>
    request<{ job_id: number; application_id: number; tailoring_notes: string }>(
      `/api/jobs/${jobId}/tailor`,
      { method: "POST" }
    ),

  addManualJob: (payload: {
    company: string;
    title: string;
    url: string;
    location: string;
    description: string;
  }) =>
    request<{ id: number; status: string; duplicate: boolean }>("/api/jobs/manual", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSearchConfig: () => request<SearchConfig>("/api/discovery/profiles"),

  saveSearchConfig: (config: SearchConfig) =>
    request<SearchConfig>("/api/discovery/profiles", {
      method: "PUT",
      body: JSON.stringify(config),
    }),

  runDiscovery: (payload: {
    sources: string[];
    cluster_ids?: string[];
    max_queries_per_cluster?: number;
  }) =>
    request<DiscoveryStats>("/api/discovery/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  ingestFromUrl: (url: string) =>
    request<{ prefilter_passed: boolean; prefilter_reason: string; stats: DiscoveryStats }>(
      "/api/discovery/from-url",
      {
        method: "POST",
        body: JSON.stringify({ url, bypass_prefilter: true }),
      }
    ),

  pullAtsBoard: (payload: {
    company: string;
    ats_type: "greenhouse" | "lever" | "ashby";
    board_token: string;
    query_keywords?: string[];
  }) =>
    request<DiscoveryStats>("/api/discovery/ats-board", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProfile: () => request<Record<string, unknown>>("/api/profile"),

  saveProfile: (profile: Record<string, unknown>) =>
    request<Record<string, unknown>>("/api/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    }),

  listLogs: (limit = 80) => request<ExecutionLogItem[]>(`/api/logs?limit=${limit}`),

  fillJobForm: (jobId: number, resumeOpenTab = false) =>
    request<AgentSessionResult>(`/api/agent/jobs/${jobId}/fill`, {
      method: "POST",
      body: JSON.stringify({ resume_open_tab: resumeOpenTab }),
    }),

  closeAgentBrowser: () => request<{ closed: boolean }>("/api/agent/close", { method: "POST" }),
};
