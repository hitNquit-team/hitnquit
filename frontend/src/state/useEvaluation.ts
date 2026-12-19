import { useCallback, useState } from "react";
import { ApiError, api, type Company, type JobState, type Prediction } from "../api/client";

export const STAGES = ["Завантаження", "Розбір резюме", "Пошук схожих людей"] as const;

export interface EvaluationRequest {
  vacancyId: string;
  company: Company;
  sample: string | null;
  file: File | null;
  /** People in the history when the question was asked. */
  exited: number;
}

export interface Result {
  state: JobState;
  company: Company;
  exited: number;
  seconds: number;
  /** The previous prediction for the same resume, vacancy and company. */
  before: Prediction | null;
}

export interface Evaluation {
  status: "idle" | "running" | "failed" | "done";
  stage: number;
  code: string | null;
  /** The last result. While a new one is calculated the old one stays on screen. */
  result: Result | null;
}

const POLL_MS = 250;
const GIVE_UP_MS = 120_000;
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export const errorCode = (error: unknown): string => {
  if (!(error instanceof ApiError)) console.error(error);
  return error instanceof ApiError ? error.code : "UI_ERROR";
};

/** Upload a resume and follow its job until the prediction is ready. */
export async function evaluateResume(request: EvaluationRequest, onStage: (stage: number) => void): Promise<JobState> {
  const started = performance.now();
  const form = new FormData();
  form.set("vacancy_id", request.vacancyId);
  form.set("company", request.company);
  if (request.sample) form.set("sample", request.sample);
  else if (request.file) form.set("file", request.file);
  const { job_id } = await api.upload(form);
  let stage = 1;
  onStage(stage);
  for (;;) {
    const state = await api.job(job_id, request.company);
    if (state.employee.profile && stage < 2) onStage((stage = 2));
    if (state.job.status === "failed") throw new ApiError(state.job.error_code ?? "INTERNAL_ERROR");
    if (state.job.status === "completed") return state;
    if (performance.now() - started > GIVE_UP_MS) throw new ApiError("TIMEOUT");
    await pause(POLL_MS);
  }
}

const sameQuestion = ({ vacancyId, company, sample, file }: EvaluationRequest) =>
  [vacancyId, company, sample ?? `file:${file?.name}:${file?.size}:${file?.lastModified}`].join("|");

const previous = new Map<string, Prediction>();

export function useEvaluation() {
  const [evaluation, setEvaluation] = useState<Evaluation>({ status: "idle", stage: 0, code: null, result: null });

  const evaluate = useCallback(async (request: EvaluationRequest) => {
    const started = performance.now();
    let stage = 0;
    setEvaluation((current) => ({ ...current, status: "running", stage, code: null }));
    try {
      const state = await evaluateResume(request, (reached) => {
        stage = reached;
        setEvaluation((current) => ({ ...current, stage: reached }));
      });
      const key = sameQuestion(request);
      const before = previous.get(key) ?? null;
      if (state.job.prediction?.status === "completed") previous.set(key, state.job.prediction);
      const seconds = (performance.now() - started) / 1000;
      setEvaluation({
        status: "done",
        stage: STAGES.length,
        code: null,
        result: { state, company: request.company, exited: request.exited, seconds, before },
      });
    } catch (error) {
      setEvaluation({ status: "failed", stage, code: errorCode(error), result: null });
    }
  }, []);

  return { evaluation, evaluate };
}
