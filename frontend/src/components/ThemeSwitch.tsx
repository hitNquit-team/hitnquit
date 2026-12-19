import type { ThemeChoice } from "../state/theme";

const CHOICES: [ThemeChoice, string, string][] = [
  ["light", "☀", "Світла тема"],
  ["dark", "☾", "Темна тема"],
  ["system", "◐", "Як у системі"],
];

export function ThemeSwitch({ choice, onChange }: { choice: ThemeChoice; onChange: (choice: ThemeChoice) => void }) {
  return (
    <div className="theme-switch" role="radiogroup" aria-label="Тема">
      {CHOICES.map(([value, icon, name]) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={choice === value}
          aria-label={name}
          title={name}
          onClick={() => onChange(value)}
        >
          <span aria-hidden="true">{icon}</span>
        </button>
      ))}
    </div>
  );
}
