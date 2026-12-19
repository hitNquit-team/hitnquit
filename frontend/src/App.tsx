import { useEffect, useMemo, useState } from "react";
import { ApiError } from "./api/client";
import { CommandPalette, MAC, type Command } from "./components/CommandPalette";
import { ThemeSwitch } from "./components/ThemeSwitch";
import { COMPARE_ALL, EVALUATE_SAMPLE, ask } from "./lib/commands";
import { errorText } from "./lib/dictionaries";
import { plural } from "./lib/format";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { CandidatePage } from "./pages/CandidatePage";
import { ComparePage } from "./pages/ComparePage";
import { ExitsPage } from "./pages/ExitsPage";
import { useSetup } from "./state/queries";
import { useTheme } from "./state/theme";

const VIEWS = { candidate: "Кандидат", compare: "Порівняння", analytics: "Аналітика", exits: "Звільнення" } as const;
type View = keyof typeof VIEWS;

const viewFromHash = (): View => {
  const name = window.location.hash.slice(1);
  return name in VIEWS ? (name as View) : "candidate";
};
const go = (view: View) => {
  window.location.hash = view;
};

export function App() {
  const [view, setView] = useState<View>(viewFromHash);
  const setup = useSetup();
  const theme = useTheme();

  useEffect(() => {
    const follow = () => setView(viewFromHash());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  // Actions before navigation, so "порівн" finds "compare everyone" before the tab of that name.
  const commands = useMemo<Command[]>(
    () => [
      ...(setup.data?.samples ?? []).map((sample) => ({
        id: `evaluate-${sample.file}`,
        group: "Оцінити",
        title: sample.label,
        run: () => {
          go("candidate");
          ask(EVALUATE_SAMPLE, sample.file);
        },
      })),
      {
        id: "compare-all", group: "Порівняти", title: "Усіх кандидатів-прикладів",
        run: () => {
          go("compare");
          ask(COMPARE_ALL);
        },
      },
      { id: "theme-light", group: "Тема", title: "Світла", run: () => theme.setChoice("light") },
      { id: "theme-dark", group: "Тема", title: "Темна", run: () => theme.setChoice("dark") },
      { id: "theme-system", group: "Тема", title: "Як у системі", run: () => theme.setChoice("system") },
      { id: "print", group: "Звіт", title: "Надрукувати або зберегти в PDF", run: () => window.print() },
      ...(Object.keys(VIEWS) as View[]).map((key) => ({
        id: `go-${key}`, group: "Перейти", title: VIEWS[key], run: () => go(key),
      })),
    ],
    [setup.data?.samples, theme],
  );

  const exited = setup.data?.exited ?? 0;
  const failure = setup.isError ? errorText(setup.error instanceof ApiError ? setup.error.code : "API_UNAVAILABLE") : null;
  return (
    <>
      <header className="topbar">
        <p className="brand">HitNquit</p>
        <nav className="tabs" aria-label="Розділи">
          {(Object.keys(VIEWS) as View[]).map((key) => (
            <a key={key} href={`#${key}`} aria-current={view === key ? "page" : undefined}>
              {VIEWS[key]}
            </a>
          ))}
        </nav>
        {setup.data && (
          <p className="history">
            В історії <strong>{exited}</strong>{" "}
            {plural(exited, "людина, яка звільнилася", "людини, які звільнилися", "людей, які звільнилися")}
          </p>
        )}
        <div className="tools">
          <button type="button" className="palette-button" onClick={() => ask("hitnquit:palette")}>
            Команди <kbd>{MAC ? "⌘" : "Ctrl"} K</kbd>
          </button>
          <ThemeSwitch choice={theme.choice} onChange={theme.setChoice} />
        </div>
      </header>

      {setup.data ? (
        <>
          {/* All stay mounted, so a chosen resume and a result survive a tab switch. */}
          <CandidatePage setup={setup.data} hidden={view !== "candidate"} />
          <ComparePage setup={setup.data} hidden={view !== "compare"} />
          <AnalyticsPage inventedReasons={setup.data.invented_reasons} hidden={view !== "analytics"} />
          <ExitsPage exited={exited} hidden={view !== "exits"} />
        </>
      ) : (
        <main className="layout wide">
          <section className="sheet" aria-live="polite">
            {failure ? (
              <>
                <h1>{failure[0]}</h1>
                <p className="lead">{failure[1]}</p>
              </>
            ) : (
              <p className="lead">Завантажуємо дані компанії…</p>
            )}
          </section>
        </main>
      )}
      <CommandPalette commands={commands} />
    </>
  );
}
