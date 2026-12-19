import { decimal } from "../lib/format";
import { STAGES } from "../state/useEvaluation";

/** Where the resume is now: done, in progress, or where it broke. */
export function Stages({ reached, failed = false, seconds }: { reached: number; failed?: boolean; seconds?: number }) {
  return (
    <ol className="stages">
      {STAGES.map((name, index) => (
        <li key={name} className={index < reached ? "done" : index > reached ? "" : failed ? "broken" : "now"}>
          {name}
        </li>
      ))}
      {seconds !== undefined && <li className="done">Готово за {decimal(seconds, 1)} с</li>}
    </ol>
  );
}
