import { useEffect, useMemo, useRef, useState } from "react";

export interface Command {
  id: string;
  group: string;
  title: string;
  run: () => void;
}

export const MAC = /Mac|iPhone|iPad/.test(navigator.platform);

/** Ctrl+K (⌘K on a Mac): find an action by typing, run it with Enter. */
export function CommandPalette({ commands }: { commands: Command[] }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  const found = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return commands.filter((command) => {
      const text = `${command.group} ${command.title}`.toLowerCase();
      return words.every((word) => text.includes(word));
    });
  }, [commands, query]);

  useEffect(() => {
    const open = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (dialog.current?.open) dialog.current.close();
        else show();
      }
    };
    const show = () => {
      setQuery("");
      setActive(0);
      dialog.current?.showModal();
    };
    window.addEventListener("keydown", open);
    window.addEventListener("hitnquit:palette", show);
    return () => {
      window.removeEventListener("keydown", open);
      window.removeEventListener("hitnquit:palette", show);
    };
  }, []);

  const run = (command: Command | undefined) => {
    if (!command) return;
    dialog.current?.close();
    command.run();
  };

  return (
    <dialog
      ref={dialog}
      className="palette"
      aria-label="Команди"
      onClick={(event) => event.target === dialog.current && dialog.current?.close()}
    >
      <input
        autoFocus
        className="palette-search"
        placeholder="Що зробити? Наприклад: лаборант, темна, порівняти"
        value={query}
        role="combobox"
        aria-expanded="true"
        aria-controls="palette-list"
        aria-activedescendant={found[active] ? `command-${found[active].id}` : undefined}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") setActive((active + 1) % Math.max(found.length, 1));
          else if (event.key === "ArrowUp") setActive((active - 1 + found.length) % Math.max(found.length, 1));
          else if (event.key === "Enter") run(found[active]);
          else return;
          event.preventDefault();
        }}
      />
      <ul id="palette-list" role="listbox" className="palette-list">
        {found.map((command, index) => (
          <li
            key={command.id}
            id={`command-${command.id}`}
            role="option"
            aria-selected={index === active}
            onMouseEnter={() => setActive(index)}
            onClick={() => run(command)}
          >
            <span className="palette-group">{command.group}</span>
            {command.title}
          </li>
        ))}
        {found.length === 0 && <li className="palette-empty">Нічого не знайдено</li>}
      </ul>
      <p className="palette-keys">↑ ↓ вибрати · Enter виконати · Esc закрити</p>
    </dialog>
  );
}
