export type JobStatus =
  | "DISCOVERED"
  | "SCORED"
  | "SKIPPED"
  | "TAILORED"
  | "APPROVED"
  | "FORM_FILLING"
  | "AWAITING_SUBMIT"
  | "APPLIED"
  | "FAILED";

export interface HealthResponse {
  status: string;
  configured_llm_providers: string[];
  master_profile_exists: boolean;
  min_match_score: number;
}

export interface MatchAnalysis {
  score: number;
  detected_language: "tr" | "en";
  decision: "APPLY" | "MAYBE" | "SKIP";
  matched_skills: string[];
  missing_skills: string[];
  key_ats_keywords: string[];
  reasoning: string;
}

export interface JobSummary {
  id: number;
  source: string;
  company: string;
  title: string;
  location: string;
  url: string;
  ats_type: string;
  language: string;
  match_score: number | null;
  match_analysis: MatchAnalysis | null;
  status: JobStatus;
  discovered_at: string | null;
  has_pdf: boolean;
  has_html: boolean;
  application_status: string | null;
  tailoring_notes: string | null;
  ats_keywords_used: string[];
  cover_letter: string | null;
}

export interface JobDetail extends JobSummary {
  description: string;
  application: {
    id: number;
    status: string;
    tailored_cv_json: Record<string, unknown> | null;
    cover_letter: string | null;
    has_pdf: boolean;
    has_html: boolean;
    applied_at: string | null;
  } | null;
}

export interface DiscoveryStats {
  fetched: number;
  filtered_out: number;
  filter_reasons: Record<string, number>;
  duplicates: number;
  inserted: number;
  inserted_job_ids: number[];
  errors: string[];
}

export interface RoleCluster {
  id: string;
  name: string;
  queries: string[];
  enabled: boolean;
}

export interface ATSBoardTarget {
  company: string;
  ats_type: "greenhouse" | "lever" | "ashby";
  board_token: string;
  enabled: boolean;
}

export interface SearchConfig {
  locations: string[];
  role_clusters: RoleCluster[];
  ats_boards: ATSBoardTarget[];
  filter_rules: {
    max_experience_years: number;
    excluded_title_keywords: string[];
    excluded_companies: string[];
  };
  results_per_query: number;
  hours_old: number;
  schedule_interval_hours: number;
}

export interface ExecutionLogItem {
  id: number;
  job_id: number | null;
  application_id: number | null;
  stage: string;
  provider_used: string;
  model_used: string;
  latency_ms: number;
  status: string;
  detail: string;
  created_at: string | null;
}

export interface FilledFieldOutcome {
  field_id: string;
  label: string;
  action: string;
  value_preview: string;
  success: boolean;
  error: string;
}

export interface AgentSessionResult {
  job_id: number;
  status: "AWAITING_SUBMIT" | "NEEDS_LOGIN_OR_CAPTCHA" | "NO_FORM_FOUND" | "FAILED";
  current_url: string;
  fields_detected: number;
  fields_filled: number;
  cv_uploaded: boolean;
  needs_user_attention: string[];
  filled_summary: FilledFieldOutcome[];
  message: string;
  llm_provider: string;
  llm_model: string;
  latency_ms: number;
}
