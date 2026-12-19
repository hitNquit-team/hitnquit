import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import type { Setup } from "../api/client";
import { ResultSheet } from "../components/ResultSheet";
import { EVALUATE_SAMPLE } from "../lib/commands";
import { useEvaluation } from "../state/useEvaluation";

const OWN = "own";
const MAX_BYTES = 5 * 1024 * 1024;

export function CandidatePage({ setup, hidden }: { setup: Setup; hidden: boolean }) {
  const first = setup.samples[0];
  const [vacancyId, setVacancyId] = useState(first?.vacancy_id ?? setup.vacancies[0]?.id ?? "");
  const [choice, setChoice] = useState(first?.file ?? OWN);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [empty, setEmpty] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const { evaluation, evaluate } = useEvaluation();
  const busy = evaluation.status === "running";

  // The command palette can ask for one of the samples.
  useEffect(() => {
    const evaluateSample = (event: Event) => {
      const sample = setup.samples.find((item) => item.file === (event as CustomEvent<string>).detail);
      if (!sample) return;
      setChoice(sample.file);
      setVacancyId(sample.vacancy_id);
      void evaluate({ vacancyId: sample.vacancy_id, company: empty ? "empty" : "history", sample: sample.file, file: null, exited: setup.exited });
    };
    window.addEventListener(EVALUATE_SAMPLE, evaluateSample);
    return () => window.removeEventListener(EVALUATE_SAMPLE, evaluateSample);
  }, [evaluate, setup, empty]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (choice === OWN && !file) {
      picker.current?.click();
      return;
    }
    void evaluate({
      vacancyId,
      company: empty ? "empty" : "history",
      sample: choice === OWN ? null : choice,
      file: choice === OWN ? file : null,
      exited: setup.exited,
    });
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) {
      setFile(dropped);
      setChoice(OWN);
    }
  };

  return (
    <main className="layout" hidden={hidden}>
      <form className="panel" onSubmit={submit}>
        <div>
          <label className="field-name" htmlFor="vacancy">Вакансія</label>
          <select id="vacancy" value={vacancyId} onChange={(event) => setVacancyId(event.target.value)}>
            {setup.vacancies.map(({ id, title, department }) => (
              <option key={id} value={id}>{title === department ? title : `${title}, ${department}`}</option>
            ))}
          </select>
        </div>

        <fieldset>
          <legend className="field-name">Резюме</legend>
          <div className="options">
            {setup.samples.map((sample) => (
              <label key={sample.file} className="option">
                <input
                  type="radio"
                  name="resume"
                  checked={choice === sample.file}
                  onChange={() => {
                    setChoice(sample.file);
                    setVacancyId(sample.vacancy_id);
                  }}
                />
                <span className="option-name">{sample.label}</span>
                <a
                  href={`/demo/samples/${sample.file}`}
                  target="_blank"
                  rel="noopener"
                  aria-label={`Відкрити резюме: ${sample.label}`}
                  onClick={(event) => event.stopPropagation()}
                >
                  {sample.file.split(".").pop()?.toUpperCase()}
                </a>
              </label>
            ))}
            <label className="option">
              <input type="radio" name="resume" checked={choice === OWN} onChange={() => setChoice(OWN)} />
              <span className="option-name">Свій файл</span>
            </label>
          </div>
          <div
            className={`drop${dragging ? " dragging" : ""}`}
            hidden={choice !== OWN}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={drop}
          >
            <input
              ref={picker}
              id="file"
              type="file"
              accept=".pdf,.docx"
              className="visually-hidden"
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setChoice(OWN);
              }}
            />
            <label htmlFor="file">
              {file ? (
                <>
                  <strong>{file.name}</strong>
                  <span>{file.size > MAX_BYTES ? "Більше 5 МБ: сервер його не прийме" : "Натисніть, щоб вибрати інший"}</span>
                </>
              ) : (
                <>
                  <strong>Перетягніть резюме сюди</strong>
                  <span>або натисніть, щоб вибрати файл</span>
                </>
              )}
            </label>
          </div>
          <p className="hint">PDF або DOCX англійською, до 5 МБ. Приклади вигадані.</p>
        </fieldset>

        <label className="check">
          <input type="checkbox" checked={empty} onChange={(event) => setEmpty(event.target.checked)} />
          <span>Компанія без історії звільнень</span>
        </label>

        <button className="primary" disabled={busy}>{busy ? "Оцінюємо…" : "Оцінити кандидата"}</button>
      </form>

      <ResultSheet evaluation={evaluation} setup={setup} />
    </main>
  );
}
