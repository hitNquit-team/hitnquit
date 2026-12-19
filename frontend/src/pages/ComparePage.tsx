import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { Prediction, Setup } from "../api/client";
import { COMPARE_ALL } from "../lib/commands";
import { errorText, reasonName } from "../lib/dictionaries";
import { aboutTenure, decimal, percent, shortTenure } from "../lib/format";
import { STAGES, errorCode, evaluateResume } from "../state/useEvaluation";

/** On historical data the forecast misses by 41 months on average (docs/model2). */
const TYPICAL_ERROR_MONTHS = 41;

interface Candidate {
  id: string;
  label: string;
  sample: string | null;
  file: File | null;
  stage: number;
  status: "waiting" | "running" | "done" | "failed";
  prediction: Prediction | null;
  code: string | null;
}

type Order = "tenure" | "risk";

const fromSample = (file: string, label: string): Candidate => ({
  id: `sample:${file}`, label, sample: file, file: null, stage: 0, status: "waiting", prediction: null, code: null,
});
const fromFile = (file: File): Candidate => ({
  id: `file:${file.name}:${file.size}:${file.lastModified}`, label: file.name, sample: null, file,
  stage: 0, status: "waiting", prediction: null, code: null,
});
const tenureOf = (candidate: Candidate) =>
  candidate.prediction?.status === "completed" ? (candidate.prediction.predicted_tenure ?? null) : null;

export function ComparePage({ setup, hidden }: { setup: Setup; hidden: boolean }) {
  const [vacancyId, setVacancyId] = useState(setup.vacancies[0]?.id ?? "");
  const [chosen, setChosen] = useState(() => new Set(setup.samples.map((sample) => sample.file)));
  const [files, setFiles] = useState<File[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [order, setOrder] = useState<Order>("tenure");
  const picker = useRef<HTMLInputElement>(null);
  const running = candidates.some((candidate) => candidate.status === "running");

  const update = (id: string, change: Partial<Candidate>) =>
    setCandidates((all) => all.map((candidate) => (candidate.id === id ? { ...candidate, ...change } : candidate)));

  const compare = useCallback(
    (list: Candidate[]) => {
      setCandidates(list.map((candidate) => ({ ...candidate, status: "running" })));
      for (const candidate of list) {
        evaluateResume(
          { vacancyId, company: "history", sample: candidate.sample, file: candidate.file, exited: setup.exited },
          (stage) => update(candidate.id, { stage }),
        ).then(
          (state) => update(candidate.id, { status: "done", stage: STAGES.length, prediction: state.job.prediction }),
          (error) => update(candidate.id, { status: "failed", code: errorCode(error) }),
        );
      }
    },
    [vacancyId, setup.exited],
  );

  const everySample = useCallback(
    () => setup.samples.map((sample) => fromSample(sample.file, sample.label)),
    [setup.samples],
  );

  useEffect(() => {
    const run = () => {
      setChosen(new Set(setup.samples.map((sample) => sample.file)));
      compare(everySample());
    };
    window.addEventListener(COMPARE_ALL, run);
    return () => window.removeEventListener(COMPARE_ALL, run);
  }, [compare, everySample, setup.samples]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    compare([
      ...setup.samples.filter((sample) => chosen.has(sample.file)).map((sample) => fromSample(sample.file, sample.label)),
      ...files.map(fromFile),
    ]);
  };

  const done = candidates.filter((candidate) => tenureOf(candidate) !== null);
  const ranked = [...candidates].sort((a, b) => {
    const [x, y] = [tenureOf(a), tenureOf(b)];
    if (x === null || y === null) return Number(x === null) - Number(y === null);
    return order === "tenure"
      ? y - x
      : (a.prediction?.risk_score ?? 0) - (b.prediction?.risk_score ?? 0) || y - x;
  });
  const longest = Math.max(12, ...done.map((candidate) => tenureOf(candidate) ?? 0));
  const byTenure = [...done].sort((a, b) => (tenureOf(b) ?? 0) - (tenureOf(a) ?? 0));
  const [first, second] = byTenure;
  const gap = first && second ? (tenureOf(first) ?? 0) - (tenureOf(second) ?? 0) : null;
  const count = chosen.size + files.length;

  return (
    <main className="layout" hidden={hidden}>
      <form className="panel" onSubmit={submit}>
        <div>
          <label className="field-name" htmlFor="compare-vacancy">Вакансія для всіх</label>
          <select id="compare-vacancy" value={vacancyId} onChange={(event) => setVacancyId(event.target.value)}>
            {setup.vacancies.map(({ id, title, department }) => (
              <option key={id} value={id}>{title === department ? title : `${title}, ${department}`}</option>
            ))}
          </select>
        </div>
        <fieldset>
          <legend className="field-name">Кандидати</legend>
          <div className="options">
            {setup.samples.map((sample) => (
              <label key={sample.file} className="option">
                <input
                  type="checkbox"
                  checked={chosen.has(sample.file)}
                  onChange={(event) => {
                    const next = new Set(chosen);
                    if (event.target.checked) next.add(sample.file);
                    else next.delete(sample.file);
                    setChosen(next);
                  }}
                />
                <span className="option-name">{sample.label}</span>
              </label>
            ))}
            {files.map((file) => (
              <div key={file.name + file.size} className="option">
                <span aria-hidden="true">📄</span>
                <span className="option-name">{file.name}</span>
                <button type="button" className="link" aria-label={`Прибрати ${file.name}`} onClick={() => setFiles(files.filter((item) => item !== file))}>
                  Прибрати
                </button>
              </div>
            ))}
          </div>
          <input
            ref={picker}
            id="compare-files"
            type="file"
            accept=".pdf,.docx"
            multiple
            className="visually-hidden"
            onChange={(event) => {
              setFiles([...files, ...Array.from(event.target.files ?? [])]);
              event.target.value = "";
            }}
          />
          <div className="drop">
            <label htmlFor="compare-files">
              <strong>Додати свої резюме</strong>
              <span>можна кілька файлів одразу</span>
            </label>
          </div>
        </fieldset>
        <button className="primary" disabled={running || count === 0}>
          {running ? "Оцінюємо…" : `Порівняти ${count} ${count === 1 ? "кандидата" : "кандидатів"}`}
        </button>
      </form>

      <section className="sheet" aria-live="polite" aria-busy={running}>
        {candidates.length === 0 ? (
          <div className="welcome">
            <h1>Хто з кандидатів, імовірно, затримається довше?</h1>
            <p className="lead">
              Усі резюме оцінюються одночасно на одну вакансію, а результат стає таблицею. Порівняння показує, на кого
              варто подивитися уважніше, а не кого взяти.
            </p>
          </div>
        ) : (
          <>
            <h1>
              {running || !first
                ? `Оцінюємо ${candidates.length} ${candidates.length === 1 ? "кандидата" : "кандидатів"}…`
                : `Найдовший прогноз у кандидата «${first.label}»: близько ${aboutTenure(tenureOf(first) ?? 0)}`}
            </h1>
            {!running && gap !== null && second && (
              <p className="lead">
                {gap < TYPICAL_ERROR_MONTHS
                  ? `Відрив від «${second.label}» лише ${shortTenure(gap)}, а модель помиляється в середньому на ${TYPICAL_ERROR_MONTHS} місяць. Тож вважайте їх рівними й дивіться на ризик і причину.`
                  : `Відрив від «${second.label}» ${shortTenure(gap)}, більше за середню похибку моделі (${TYPICAL_ERROR_MONTHS} місяць).`}
              </p>
            )}

            <div className="sorter" role="group" aria-label="Порядок">
              <span>Спершу:</span>
              <button type="button" aria-pressed={order === "tenure"} onClick={() => setOrder("tenure")}>найдовший прогноз</button>
              <button type="button" aria-pressed={order === "risk"} onClick={() => setOrder("risk")}>найменший ризик</button>
            </div>

            <ol className="ranking">
              {ranked.map((candidate, index) => {
                const tenure = tenureOf(candidate);
                const prediction = candidate.prediction;
                return (
                  <li key={candidate.id} className={`rank ${candidate.status}`}>
                    <span className="place">{tenure !== null ? index + 1 : ""}</span>
                    <div className="rank-main">
                      <p className="rank-name">{candidate.label}</p>
                      {candidate.status === "running" && <p className="hint">{STAGES[candidate.stage] ?? "Готово"}…</p>}
                      {candidate.status === "failed" && <p className="hint">{errorText(candidate.code ?? "UI_ERROR")[0]}</p>}
                      {candidate.status === "done" && tenure === null && <p className="hint">Прогнозу немає: замало схожих людей</p>}
                      {tenure !== null && (
                        <div className="rank-bar">
                          <span className="rank-track">
                            <span
                              className={tenure <= 12 ? "bar early" : "bar"}
                              style={{ width: `${(tenure / longest) * 100}%` }}
                            />
                          </span>
                          <strong>{shortTenure(tenure)}</strong>
                        </div>
                      )}
                    </div>
                    {prediction?.status === "completed" && (
                      <dl className="rank-facts">
                        <div><dt>Ризик</dt><dd>{percent(prediction.risk_score ?? 0)}</dd></div>
                        <div><dt>Причина</dt><dd>{prediction.likely_reason ? reasonName(prediction.likely_reason) : "немає даних"}</dd></div>
                        <div><dt>Узгодженість</dt><dd>{decimal(prediction.confidence ?? 0, 2)}</dd></div>
                      </dl>
                    )}
                  </li>
                );
              })}
            </ol>
          </>
        )}
      </section>
    </main>
  );
}
