import type { Person, Prediction } from "../api/client";
import { reasonName } from "../lib/dictionaries";
import { decimal, percent, plural } from "../lib/format";
import { useCountUp } from "../lib/useCountUp";

interface Props {
  prediction: Prediction;
  before: Prediction | null;
  people: Person[];
  inventedReasons: boolean;
}

export function Facts({ prediction, before, people, inventedReasons }: Props) {
  const early = people.filter((person) => person.tenure_months <= 12).length;
  const reason = prediction.likely_reason;
  const risk = useCountUp(prediction.risk_score ?? 0);
  const confidence = useCountUp(prediction.confidence ?? 0);
  const facts = [
    {
      name: "Ризик піти в перший рік",
      value: percent(risk),
      was: before && before.risk_score !== prediction.risk_score ? percent(before.risk_score ?? 0) : null,
      why: early
        ? `${early} з ${people.length} схожих людей ${plural(early, "пішла", "пішли", "пішли")} за 12 місяців або раніше. Схожіші важать більше.`
        : `Ніхто з ${people.length} схожих людей не пішов так рано.`,
    },
    {
      name: "Узгодженість даних",
      value: `${decimal(confidence, 2)} з 1`,
      was: before && before.confidence !== prediction.confidence ? `${decimal(before.confidence ?? 0, 2)} з 1` : null,
      why: "Наскільки близькі до кандидата п'ять найсхожіших людей і чи однакова в них історія. Це не ймовірність.",
    },
    {
      name: "Імовірна причина",
      value: reason ? reasonName(reason) : "Немає даних",
      was: before && before.likely_reason !== reason ? (before.likely_reason ? reasonName(before.likely_reason) : "немає даних") : null,
      why: reason
        ? `Найвагоміша серед п'яти найсхожіших людей.${inventedReasons ? " Причини в імпортованій історії вигадані для демонстрації." : ""}`
        : "В історії цих людей причини звільнення не записані.",
    },
  ];
  return (
    <dl className="facts">
      {facts.map((fact) => (
        <div key={fact.name}>
          <dt>{fact.name}</dt>
          <dd className="fact">{fact.value}</dd>
          {fact.was && <dd className="was">Було: {fact.was}</dd>}
          <dd className="why">{fact.why}</dd>
        </div>
      ))}
    </dl>
  );
}
