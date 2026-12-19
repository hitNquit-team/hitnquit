import { useState } from "react";
import type { Person } from "../api/client";
import { EDUCATION, reasonName } from "../lib/dictionaries";
import { decimal, longTenure, shortTenure, yearsLabel } from "../lib/format";

const EARLY_MONTHS = 12;

/** One row per person who left: the bar is how long they stayed, the line is the forecast. */
export function TenureChart({ people, predicted }: { people: Person[]; predicted: number }) {
  const [open, setOpen] = useState<number | null>(null);
  const longest = Math.max(predicted, EARLY_MONTHS, ...people.map((person) => person.tenure_months));
  const stepYears = [1, 2, 5, 10].find((years) => longest / 12 / years <= 6) ?? 10;
  const end = Math.ceil(longest / 12 / stepYears) * stepYears * 12;
  const at = (months: number) => `${(months / end) * 100}%`;
  const anyReason = people.some((person) => person.exit_reason);
  const ticks = Array.from({ length: end / 12 / stepYears + 1 }, (_, index) => index * stepYears);

  return (
    <figure className="chart">
      <figcaption>
        <h2>Скільки пропрацювали схожі люди</h2>
        <p className="legend">
          <span className="key-early">пішли за 12 місяців або раніше</span>
          <span className="key-stay">пропрацювали довше</span>
          <span className="key-forecast">прогноз для кандидата</span>
        </p>
      </figcaption>
      <div className="plot">
        <div className="field" aria-hidden="true">
          <div className="zone" style={{ width: at(EARLY_MONTHS) }} />
          {ticks.map((years, index) => (
            <div key={years} className={index % 2 ? "tick minor" : "tick"} style={{ left: at(years * 12) }}>
              <span>{years ? yearsLabel(years) : "0"}</span>
            </div>
          ))}
        </div>
        <div className="column-heads" aria-hidden="true">
          <span>Посада, відділ</span>
          <span>Схожість</span>
        </div>
        <ol className="people">
          {people.map((person, row) => {
            const department = person.department !== person.job_title ? person.department : null;
            const sub = [
              department,
              person.exit_reason ? `причина: ${reasonName(person.exit_reason)}` : anyReason ? "причину не записано" : "",
            ].filter(Boolean).join(" · ");
            const details = [
              [person.job_title, department].filter(Boolean).join(", "),
              person.experience && `Досвід до найму: ${person.experience.replace(/ years?$/, " р.")}`,
              person.education && `Освіта: ${person.education.replace(/^\w+/, (level) => EDUCATION[level] ?? level)}`,
              `Пропрацював(-ла): ${longTenure(person.tenure_months)}`,
              `Причина звільнення: ${person.exit_reason ? reasonName(person.exit_reason) : "не записана"}`,
            ].filter(Boolean);
            return (
              <li
                key={row}
                className="person"
                tabIndex={0}
                aria-label={details.join(". ")}
                onMouseEnter={() => setOpen(row)}
                onMouseLeave={() => setOpen(null)}
                onFocus={() => setOpen(row)}
                onBlur={() => setOpen(null)}
              >
                <div className="who">
                  {/* Department and exit reason are visible without hovering: who the candidate resembles. */}
                  <span className="who-text">
                    <span className="job">
                      {person.job_title ?? "Посада невідома"}
                      {person.through_form && <span className="fresh">Нове</span>}
                    </span>
                    {sub && <span className="sub">{sub}</span>}
                  </span>
                  <span className="similarity">{decimal(person.similarity, 2)}</span>
                </div>
                <div className="track">
                  <div
                    className={person.tenure_months <= EARLY_MONTHS ? "bar early" : "bar"}
                    style={{ width: at(person.tenure_months), animationDelay: `${row * 35}ms` }}
                  />
                </div>
                <span className="months">{shortTenure(person.tenure_months)}</span>
                {open === row && (
                  <div className={row < people.length / 2 ? "tip below" : "tip above"} aria-hidden="true">
                    {details.map((line) => <div key={line}>{line}</div>)}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        <div className="field" aria-hidden="true">
          <div className="forecast" style={{ left: at(predicted) }}>
            <span>{shortTenure(predicted)}</span>
          </div>
        </div>
      </div>
    </figure>
  );
}
