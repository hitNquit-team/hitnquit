import { useMemo, useState } from "react";
import type { Leaver } from "../api/client";
import { errorText, reasonName } from "../lib/dictionaries";
import { percent, plural } from "../lib/format";
import { useHistory } from "../state/queries";
import { errorCode } from "../state/useEvaluation";

const EARLY_MONTHS = 12;
const LAST_BIN = 10;
const FEW = 5;
const ALL = "";

const binOf = (months: number) => (months <= EARLY_MONTHS ? 0 : Math.min(LAST_BIN, Math.ceil(months / 12) - 1));
const binName = (bin: number) => (bin === 0 ? "до 1 р." : bin === LAST_BIN ? "10+ р." : `${bin}–${bin + 1} р.`);
const jobOf = (person: Leaver) => person.job_title ?? "Посада невідома";

/** A round step for gridlines: 1, 2 or 5 times a power of ten. */
function gridStep(max: number): number {
  const rough = max / 3;
  const power = 10 ** Math.floor(Math.log10(Math.max(rough, 1)));
  return [1, 2, 5, 10].map((factor) => factor * power).find((step) => step >= rough) ?? power * 10;
}

export function AnalyticsPage({ hidden, inventedReasons }: { hidden: boolean; inventedReasons: boolean }) {
  const history = useHistory();
  const [job, setJob] = useState(ALL);
  const everyone = history.data?.people ?? [];

  const positions = useMemo(() => {
    const groups = new Map<string, Leaver[]>();
    for (const person of everyone) groups.set(jobOf(person), [...(groups.get(jobOf(person)) ?? []), person]);
    return [...groups.entries()]
      .map(([name, people]) => ({
        name,
        count: people.length,
        early: people.filter((person) => person.tenure_months <= EARLY_MONTHS).length / people.length,
      }))
      .sort((a, b) => Number(a.count < FEW) - Number(b.count < FEW) || b.early - a.early || b.count - a.count);
  }, [everyone]);

  const people = job === ALL ? everyone : everyone.filter((person) => jobOf(person) === job);
  const early = people.filter((person) => person.tenure_months <= EARLY_MONTHS).length;
  const fresh = people.filter((person) => person.through_form).length;
  const bins = Array.from({ length: LAST_BIN + 1 }, (_, bin) => people.filter((person) => binOf(person.tenure_months) === bin).length);
  const tallest = Math.max(1, ...bins);
  const step = gridStep(tallest);
  const top = Math.ceil(tallest / step) * step;
  const reasons = [...people.reduce((counts, person) => {
    if (person.reason) counts.set(person.reason, (counts.get(person.reason) ?? 0) + 1);
    return counts;
  }, new Map<string, number>())].sort((a, b) => b[1] - a[1]);
  const withReason = reasons.reduce((sum, [, count]) => sum + count, 0);
  const mostReason = reasons[0]?.[1] ?? 1;

  if (history.isError) {
    const [headline, lead] = errorText(errorCode(history.error));
    return (
      <main className="layout wide" hidden={hidden}>
        <section className="sheet"><h1>{headline}</h1><p className="lead">{lead}</p></section>
      </main>
    );
  }

  return (
    <main className="layout wide" hidden={hidden}>
      <section className="sheet analytics" aria-busy={history.isPending}>
        <div className="filters">
          <label className="field-name" htmlFor="analytics-job">Посада</label>
          <select id="analytics-job" value={job} onChange={(event) => setJob(event.target.value)}>
            <option value={ALL}>Усі посади</option>
            {positions.map((position) => (
              <option key={position.name} value={position.name}>{position.name} ({position.count})</option>
            ))}
          </select>
          {job !== ALL && <button type="button" className="quiet" onClick={() => setJob(ALL)}>Показати всіх</button>}
        </div>

        <h1>
          {people.length
            ? `${percent(early / people.length)} людей пішли в перший рік`
            : history.isPending ? "Рахуємо…" : "Тут ще ніхто не звільнявся"}
        </h1>
        <p className="lead">
          {people.length > 0 &&
            `${early} з ${people.length} ${plural(people.length, "людини", "людей", "людей")}, які пішли${job === ALL ? " з компанії" : ` з посади ${job}`}, пропрацювали 12 місяців або менше.`}
          {fresh > 0 && ` ${fresh} ${plural(fresh, "звільнення записане", "звільнення записані", "звільнень записані")} через форму.`}
        </p>

        <figure className="histogram">
          <figcaption>
            <h2>Скільки пропрацювали до звільнення</h2>
            <p className="legend">
              <span className="key-early">перший рік</span>
              <span className="key-stay">довше</span>
            </p>
          </figcaption>
          <div className="columns" style={{ "--top": top } as React.CSSProperties}>
            {Array.from({ length: Math.floor(top / step) + 1 }, (_, index) => (
              <div key={index} className="gridline" style={{ bottom: `${((index * step) / top) * 100}%` }}>
                <span>{index * step}</span>
              </div>
            ))}
            {bins.map((count, bin) => (
              <div key={bin} className={bin % 2 ? "column odd" : "column"} tabIndex={0} aria-label={`${binName(bin)}: ${count}`}>
                <div className={bin === 0 ? "pillar early" : "pillar"} style={{ height: `${(count / top) * 100}%` }} />
                <span className="column-tip" aria-hidden="true">
                  {count} {plural(count, "людина", "людини", "людей")}
                  {people.length > 0 && `, ${percent(count / people.length)}`}
                </span>
                <span className="column-name">{binName(bin)}</span>
              </div>
            ))}
          </div>
          <details className="as-table">
            <summary>Показати таблицею</summary>
            <table>
              <thead><tr><th>Стаж</th><th>Людей</th></tr></thead>
              <tbody>{bins.map((count, bin) => <tr key={bin}><td>{binName(bin)}</td><td>{count}</td></tr>)}</tbody>
            </table>
          </details>
        </figure>

        <div className="analytics-pair">
          <section>
            <h2>Чому йдуть</h2>
            <p className="hint">
              {withReason ? `Причина відома для ${withReason} з ${people.length}.` : "Причин ще не записано."}
              {inventedReasons && " Імпортовані причини вигадані для демонстрації."}
            </p>
            <ul className="hbars">
              {reasons.map(([reason, count]) => (
                <li key={reason}>
                  <span className="hbar-name">{reasonName(reason)}</span>
                  <span className="hbar-track"><span className="hbar" style={{ width: `${(count / mostReason) * 100}%` }} /></span>
                  <span className="hbar-value">{count}</span>
                </li>
              ))}
            </ul>
          </section>

          <section>
            <h2>Звідки йдуть найшвидше</h2>
            <p className="hint">Частка тих, хто пішов у перший рік. Натисніть посаду, щоб побачити тільки її.</p>
            <ul className="hbars positions">
              {positions.map((position) => (
                <li key={position.name}>
                  <button
                    type="button"
                    className={`position${job === position.name ? " chosen" : ""}${position.count < FEW ? " few" : ""}`}
                    aria-pressed={job === position.name}
                    onClick={() => setJob(job === position.name ? ALL : position.name)}
                  >
                    <span className="hbar-name">{position.name}</span>
                    <span className="hbar-track"><span className="hbar early" style={{ width: `${position.early * 100}%` }} /></span>
                    <span className="hbar-value">
                      {percent(position.early)} <small>з {position.count}</small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="hint">Посади, де пішло менше {FEW} людей, унизу: на них висновків не зробиш.</p>
          </section>
        </div>
      </section>
    </main>
  );
}
