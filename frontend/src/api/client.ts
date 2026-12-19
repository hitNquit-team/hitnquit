/**
 * Client of the demo server (scripts/demo_ui.py).
 *
 * The API's own shapes come from src/api/schema.d.ts, generated from the
 * OpenAPI contract of the backend (`npm run api-types`), so a change of the
 * contract breaks the type check here instead of the page at the demo.
 * The /demo/* additions have no OpenAPI document and are described by hand.
 */
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Job = Schemas["JobResponse"];
export type Prediction = Schemas["Model2PredictionResponse"];
export type EmployeeProfile = Schemas["EmployeeProfileResponse"];
export type Profile = Schemas["ParsedProfileV1"];

export type Company = "history" | "empty";

export interface Vacancy {
  id: string;
  title: string;
  department: string;
}

export interface Sample {
  file: string;
  label: string;
  vacancy_id: string;
}

export interface Setup {
  exited: number;
  invented_reasons: boolean;
  vacancies: Vacancy[];
  samples: Sample[];
}

/** A person who left and was used for the prediction. */
export interface Person {
  job_title: string | null;
  department: string | null;
  experience: string | null;
  education: string | null;
  tenure_months: number;
  similarity: number;
  exit_reason: string | null;
  through_form: boolean;
}

/** Plain facts about the people behind a prediction (scripts/demo_ui.py: summarize). */
export interface Summary {
  count: number;
  shortest: number;
  longest: number;
  median: number;
  early: number;
  common_role: { job_title: string | null; department: string | null; count: number } | null;
  exit_reasons: { reason: string; count: number }[];
}

export interface JobState {
  job: Job;
  employee: EmployeeProfile;
  people: Person[];
  summary: Summary | null;
}

export interface Employee {
  id: string;
  number: string;
  job_title: string | null;
  tenure_months: number;
}

export interface RecordedExit extends Employee {
  reason: string;
  second_reason: string | null;
  retention: string | null;
}

export interface Exits {
  employees: Employee[];
  recorded: RecordedExit[];
}

export interface ExitAnswers {
  employee_id: string;
  reason: string;
  second_reason: string | null;
  retention: string | null;
}

/** Someone who left, as the analytics tab sees them: no name, no id. */
export interface Leaver {
  job_title: string | null;
  tenure_months: number;
  reason: string | null;
  through_form: boolean;
}

export class ApiError extends Error {
  readonly code: string;

  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

async function ask<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError("API_UNAVAILABLE");
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = (body as { error?: { code?: string } }).error?.code;
    throw new ApiError(code ?? `HTTP ${response.status}`);
  }
  return body as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  setup: () => ask<Setup>("/demo/setup"),
  upload: (form: FormData) => ask<{ job_id: string }>("/demo/uploads", { method: "POST", body: form }),
  job: (jobId: string, company: Company) => ask<JobState>(`/demo/jobs/${jobId}?company=${company}`),
  exits: () => ask<Exits>("/demo/exits"),
  history: () => ask<{ people: Leaver[] }>("/demo/history"),
  recordExit: (answers: ExitAnswers) => ask<void>("/demo/exits", json("POST", answers)),
  undoExit: (employeeId: string) => ask<void>(`/demo/exits/${employeeId}`, { method: "DELETE" }),
};
