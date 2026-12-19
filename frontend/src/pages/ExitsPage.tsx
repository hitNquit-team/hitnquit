import { useMemo, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { REASONS, RETENTION, errorText, reasonName } from "../lib/dictionaries";
import { plural, shortTenure } from "../lib/format";
import { useExits, useRecordExit, useUndoExit } from "../state/queries";

type Message = { kind: "recorded" } | { kind: "undone"; number: string } | { kind: "error"; code: string };

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : "UI_ERROR");

export function ExitsPage({ exited, hidden }: { exited: number; hidden: boolean }) {
  const exits = useExits();
  const record = useRecordExit();
  const undo = useUndoExit();
  const [job, setJob] = useState("");
  const [person, setPerson] = useState("");
  const [reason, setReason] = useState("");
  const [second, setSecond] = useState("");
  const [retention, setRetention] = useState("");
  const [message, setMessage] = useState<Message | null>(null);

  const employees = exits.data?.employees ?? [];
  const recorded = exits.data?.recorded ?? [];
  const jobs = useMemo(() => [...new Set(employees.map((employee) => employee.job_title ?? "Посада невідома"))], [employees]);
  const currentJob = jobs.includes(job) ? job : (jobs[0] ?? "");
  const people = employees.filter((employee) => (employee.job_title ?? "Посада невідома") === currentJob);
  const currentPerson = people.some((employee) => employee.id === person) ? person : (people[0]?.id ?? "");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    record.mutate(
      { employee_id: currentPerson, reason, second_reason: second || null, retention: retention || null },
      {
        onSuccess: () => {
          setMessage({ kind: "recorded" });
          setReason("");
          setSecond("");
          setRetention("");
        },
        onError: (error) => setMessage({ kind: "error", code: codeOf(error) }),
      },
    );
  };

  let headline = "Чому людина йде?";
  let lead =
    "Запишіть причину, коли працівник звільняється. Його досвід одразу врахується в прогнозах для наступних кандидатів. На прогноз впливають стаж і основна причина, інші відповіді зберігаються для аналізу.";
  if (exits.isError) [headline, lead] = errorText(codeOf(exits.error));
  else if (message?.kind === "recorded") {
    headline = "Звільнення записано";
    lead = `Тепер в історії ${exited} ${plural(exited, "людина", "людини", "людей")}. Оцініть кандидата ще раз: якщо ця людина серед десяти найсхожіших, вона з'явиться на графіку з позначкою «Нове».`;
  } else if (message?.kind === "undone") {
    headline = "Звільнення скасовано";
    lead = `Працівник № ${message.number} знову в штаті. Попередні прогнози не змінюються.`;
  } else if (message?.kind === "error") [headline, lead] = errorText(message.code);

  return (
    <main className="layout" hidden={hidden}>
      <form className="panel" onSubmit={submit}>
        <div>
          <label className="field-name" htmlFor="exit-job">Посада</label>
          <select id="exit-job" value={currentJob} onChange={(event) => setJob(event.target.value)}>
            {jobs.map((name) => <option key={name}>{name}</option>)}
          </select>
        </div>
        <div>
          <label className="field-name" htmlFor="exit-person">Працівник</label>
          <select id="exit-person" required value={currentPerson} onChange={(event) => setPerson(event.target.value)}>
            {people.map((employee) => (
              <option key={employee.id} value={employee.id}>
                № {employee.number}, стаж {shortTenure(employee.tenure_months)}
              </option>
            ))}
          </select>
          <p className="hint">Імен у даних немає, тому людей позначено номерами.</p>
        </div>
        <div>
          <label className="field-name" htmlFor="exit-reason">Основна причина</label>
          <select
            id="exit-reason"
            required
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
              if (event.target.value === second) setSecond("");
            }}
          >
            <option value="">Виберіть причину</option>
            {Object.entries(REASONS).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </div>
        <div>
          <label className="field-name" htmlFor="exit-second">Друга причина</label>
          <select id="exit-second" value={second} onChange={(event) => setSecond(event.target.value)}>
            <option value="">Не вказано</option>
            {Object.entries(REASONS).map(([code, name]) => (
              <option key={code} value={code} disabled={code === reason}>{name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="field-name" htmlFor="exit-retention">Що могло б утримати</label>
          <select id="exit-retention" value={retention} onChange={(event) => setRetention(event.target.value)}>
            <option value="">Не вказано</option>
            {Object.entries(RETENTION).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </div>
        <button className="primary" disabled={record.isPending || !currentPerson}>
          {record.isPending ? "Записуємо…" : "Записати звільнення"}
        </button>
      </form>

      <section className="sheet" aria-live="polite">
        <h1>{headline}</h1>
        <p className="lead">{lead}</p>
        {recorded.length > 0 && (
          <section className="profile">
            <h2>Записані звільнення</h2>
            <ul className="exits">
              {recorded.map((exit) => (
                <li key={exit.id}>
                  <div>
                    <p className="exit-who">{exit.job_title}, № {exit.number}, стаж {shortTenure(exit.tenure_months)}</p>
                    <p className="hint">
                      {[
                        `Причина: ${reasonName(exit.reason)}`,
                        exit.second_reason && `друга: ${reasonName(exit.second_reason)}`,
                        exit.retention && `могло б утримати: ${RETENTION[exit.retention] ?? exit.retention}`,
                      ].filter(Boolean).join("; ")}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="quiet"
                    disabled={undo.isPending}
                    aria-label={`Скасувати звільнення № ${exit.number}`}
                    onClick={() =>
                      undo.mutate(exit.id, {
                        onSuccess: () => setMessage({ kind: "undone", number: exit.number }),
                        onError: (error) => setMessage({ kind: "error", code: codeOf(error) }),
                      })
                    }
                  >
                    Скасувати
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </section>
    </main>
  );
}
