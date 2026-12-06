import { useState } from "react";
import { Overview } from "./screens/Overview";
import { Skills } from "./screens/Skills";
import { Forge } from "./screens/Forge";
import { Repair } from "./screens/Repair";
import { HealthScreen } from "./screens/Health";
import { Evals } from "./screens/Evals";

const VIEWS = {
  overview: ["Overview", Overview],
  skills: ["Skills & review", Skills],
  forge: ["Skill Forge", Forge],
  repair: ["Repair queue", Repair],
  health: ["Skill health", HealthScreen],
  evals: ["Evals", Evals],
} as const;
type View = keyof typeof VIEWS;

export function App() {
  const [view, setView] = useState<View>("overview");
  const [, Screen] = VIEWS[view];
  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-3">
        <h1 className="text-2xl font-bold">Kural Skill Forge</h1>
        <nav aria-label="Admin sections">
          <ul className="flex flex-wrap gap-2">
            {(Object.keys(VIEWS) as View[]).map((v) => (
              <li key={v}>
                <button
                  type="button"
                  aria-current={view === v ? "page" : undefined}
                  onClick={() => setView(v)}
                  className="rounded border px-3 py-1 aria-[current=page]:bg-slate-900 aria-[current=page]:text-white aria-[current=page]:underline"
                >
                  {VIEWS[v][0]}
                </button>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main>
        <Screen />
      </main>
    </div>
  );
}
