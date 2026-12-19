# HitNquit frontend

React 19 + TypeScript + Vite. The HR page of the demo:

- **Кандидат**: one resume in, the forecast and the ten people behind it out.
  Evaluating the same resume again after the history changed shows what moved;
  numbers and bars run from the old values to the new ones. "Зберегти звіт"
  prints the result or saves it as PDF.
- **Порівняння**: several resumes at once on one vacancy, ranked by forecast or
  risk, with a warning when the gap is smaller than the model's typical error.
- **Аналітика**: everyone who left: tenure distribution, reasons, positions
  people leave fastest. Click a position to see only it.
- **Звільнення**: record an exit with a reason; it counts in the next forecast.
- Light, dark or system theme; command palette on Ctrl+K / ⌘K.

| Part | What |
|---|---|
| UI | React 19, function components and hooks |
| Language | TypeScript, `strict` |
| Build | Vite |
| Server state | TanStack Query: company data, exits, refresh after a change |
| API types | generated from `docs/model2/openapi.json` with openapi-typescript |
| Font | Manrope, bundled: the page needs no internet |
| Tests | Vitest |

```
src/
  api/         client.ts (requests), schema.d.ts (generated, do not edit)
  state/       queries.ts (TanStack Query), useEvaluation.ts (upload and job polling)
  pages/       CandidatePage, ComparePage, AnalyticsPage, ExitsPage
  components/  TenureChart, Facts, ProfileCard, ResultSheet, Stages, CommandPalette, ThemeSwitch
  state/       + theme.ts
  lib/         format.ts (Ukrainian plurals, tenure), dictionaries.ts, useCountUp.ts, commands.ts
```

The page talks only to the demo server (`backend/scripts/demo_ui.py`), never
to the API directly: that server signs the access tokens, so the signing key
stays out of the browser.

## Run

Stack and demo server running (see `backend/scripts/README.md`), then:

```bash
npm install
npm run build      # dist/, served by the demo server at http://localhost:8080
```

For development with instant reload: `npm run dev` (http://localhost:5173,
`/demo/*` is passed to the demo server).

## Checks

```bash
npm run typecheck
npm test
npm run api-types   # after a change of the backend contract
```
