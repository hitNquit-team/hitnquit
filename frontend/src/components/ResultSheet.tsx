import type { Setup, Vacancy } from "../api/client";
import { errorText, reasonName } from "../lib/dictionaries";
import { aboutTenure, percent, shortTenure } from "../lib/format";
import { useCountUp } from "../lib/useCountUp";
import type { Evaluation, Result } from "../state/useEvaluation";
import { Facts } from "./Facts";
import { ProfileCard } from "./ProfileCard";
import { Stages } from "./Stages";
import { TenureChart } from "./TenureChart";
import { WhyBox } from "./WhyBox";

export function ResultSheet({ evaluation, setup }: { evaluation: Evaluation; setup: Setup }) {
  const { status, stage, code, result } = evaluation;
  return (
    <section className="sheet" aria-live="polite" aria-busy={status === "running"}>
      {status !== "idle" && (
        <Stages
          reached={stage}
          failed={status === "failed"}
          seconds={status === "done" ? result?.seconds : undefined}
        />
      )}
      {status === "idle" && (
        <div className="welcome">
          <h1>Скільки пропрацює цей кандидат?</h1>
          <p className="lead">
            Виберіть вакансію та резюме. Система знайде схожих людей, які вже пішли з компанії, і порахує прогноз за
            тим, скільки пропрацювали вони.
          </p>
        </div>
      )}
      {status === "failed" && <Failure code={code ?? "UI_ERROR"} />}
      {status === "running" && !result && (
        <>
          <h1>Обробляємо резюме</h1>
          <p className="lead">Зазвичай це займає одну-дві секунди.</p>
        </>
      )}
      {result && status !== "failed" && (
        // While a new result is calculated the old one stays, dimmed, and then turns into the new one.
        <div className={status === "running" ? "result stale" : "result"}>
          <Done result={result} setup={setup} />
        </div>
      )}
    </section>
  );
}

function Failure({ code }: { code: string }) {
  const [headline, lead] = errorText(code);
  return (
    <>
      <h1>{headline}</h1>
      <p className="lead">{lead}</p>
    </>
  );
}

function vacancyName(vacancies: Vacancy[], id: string | null) {
  const vacancy = vacancies.find((item) => item.id === id);
  return vacancy ? vacancy.title : "вакансія";
}

function Done({ result, setup }: { result: Result; setup: Setup }) {
  const { state, before, company, exited } = result;
  const prediction = state.job.prediction;
  const profile = state.employee.profile;
  const ready = prediction?.status === "completed" && prediction.predicted_tenure != null;
  const months = useCountUp(ready ? prediction.predicted_tenure! : 0);
  return (
    <>
      <p className="print-only">
        Звіт HitNquit · {new Date().toLocaleString("uk")} · вакансія: {vacancyName(setup.vacancies, state.job.vacancy_id)}
      </p>
      {ready ? (
        <>
          <div className="headline-row">
            <h1>Ймовірно, пропрацює близько {aboutTenure(months)}</h1>
            <button type="button" className="quiet print-button" onClick={() => window.print()}>
              Зберегти звіт
            </button>
          </div>
          <p className="lead">
            Прогноз спирається на {state.people.length} найсхожіших із {exited} людей, які вже пішли з компанії.
          </p>
          {before && before.predicted_tenure !== prediction.predicted_tenure && (
            <p className="changed" role="status">
              <strong>Прогноз змінився.</strong> Минулого разу для цього резюме:{" "}
              {shortTenure(before.predicted_tenure ?? 0)}, ризик {percent(before.risk_score ?? 0)}
              {before.likely_reason ? `, причина «${reasonName(before.likely_reason)}»` : ""}. Історія звільнень
              поповнилася, і система врахувала це без перенавчання.
            </p>
          )}
          {state.summary && <WhyBox summary={state.summary} prediction={prediction} />}
          <TenureChart people={state.people} predicted={prediction.predicted_tenure!} />
          <Facts prediction={prediction} before={before} people={state.people} inventedReasons={setup.invented_reasons} />
        </>
      ) : (
        <>
          <h1>Прогнозу немає: замало історії</h1>
          <p className="lead">
            {company === "empty"
              ? "У цій компанії ще ніхто не звільнявся, тож порівнювати немає з ким. Система каже про це прямо й не вигадує цифр."
              : "Схожих людей, які вже пішли, менше трьох. Система каже про це прямо й не вигадує цифр."}
          </p>
        </>
      )}
      {profile && <ProfileCard profile={profile} />}
      {ready && (
        <p className="caveat">
          Це прототип. На історичних даних прогноз помиляється в середньому на 41 місяць, тому він підказує рекрутеру,
          на що звернути увагу, і не є підставою для рішення.
        </p>
      )}
    </>
  );
}
