import type { Prediction, Summary } from "../api/client";
import { reasonName } from "../lib/dictionaries";
import { longTenure, percent, plural, shortTenure } from "../lib/format";

/** Why the forecast is what it is, in plain sentences about the matched people. */
export function WhyBox({ summary, prediction }: { summary: Summary; prediction: Prediction }) {
  const { count, shortest, longest, median, early, common_role: role, exit_reasons: reasons } = summary;
  const risk = percent(prediction.risk_score ?? 0);
  const lines = [
    `${count} ${plural(count, "найсхожіша людина пропрацювала", "найсхожіші людини пропрацювали", "найсхожіших людей пропрацювали")} від ${shortTenure(shortest)} до ${shortTenure(longest)}, половина з них довше ніж ${longTenure(median)}.`,
    `Прогноз ${shortTenure(prediction.predicted_tenure ?? 0)} дорівнює їхньому середньому стажу, де схожіші на кандидата люди важать більше.`,
  ];
  if (role && role.count > 1) {
    const name = [role.job_title, role.department && role.department !== role.job_title ? `відділ ${role.department}` : ""]
      .filter(Boolean)
      .join(", ");
    lines.push(`Найчастіше серед них: ${name} (${role.count} з ${count}).`);
  }
  lines.push(
    early
      ? `Протягом першого року ${plural(early, "пішла", "пішли", "пішли")} ${early} ${plural(early, "людина", "людини", "людей")} з ${count}, тому ризик раннього звільнення ${risk}.`
      : `Ніхто з них не пішов протягом першого року, тому ризик раннього звільнення ${risk}.`,
  );
  lines.push(
    reasons.length
      ? `Чому вони звільнялися: ${reasons.map(({ reason, count: n }) => `${reasonName(reason)} (${n})`).join(", ")}.`
      : "Причини їхнього звільнення в історії не записані, тому причину для кандидата система не вгадує.",
  );
  return (
    <section className="why-box">
      <h2>Чому такий прогноз</h2>
      <ul>{lines.map((line) => <li key={line}>{line}</li>)}</ul>
    </section>
  );
}
