import { useEffect, useState } from "react";
import { Command, X } from "lucide-react";

export interface PaletteAction {
  id: string;
  label: string;
  hint: string;
  run: () => void | Promise<void>;
}

export function CommandPalette({
  open,
  onClose,
  actions,
}: {
  open: boolean;
  onClose: () => void;
  actions: PaletteAction[];
}) {
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIdx(0);
    }
  }, [open]);

  if (!open) return null;

  const filtered = actions.filter((a) =>
    `${a.label} ${a.hint}`.toLowerCase().includes(query.trim().toLowerCase())
  );

  function execute(action: PaletteAction | undefined) {
    if (!action) return;
    onClose();
    void action.run();
  }

  return (
    <div
      className="palette-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="palette-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Global Command Center"
      >
        <div className="palette-header">
          <Command size={16} aria-hidden="true" />
          <input
            autoFocus
            aria-label="Filter commands"
            className="palette-input"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIdx(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                execute(filtered[activeIdx]);
              }
            }}
            placeholder="Jump to view, wake GhostCat, connect ideas, pause automation..."
          />
          <button
            type="button"
            className="icon-btn"
            aria-label="Close command center"
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <ul className="palette-list" role="listbox" aria-label="Commands">
          {filtered.length === 0 ? (
            <li className="palette-empty">No matching commands.</li>
          ) : (
            filtered.map((a, idx) => (
              <li key={a.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={idx === activeIdx}
                  className={`palette-item ${idx === activeIdx ? "is-active" : ""}`}
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => execute(a)}
                >
                  <span>{a.label}</span>
                  <span className="muted">{a.hint}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
}
