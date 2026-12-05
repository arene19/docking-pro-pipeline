import { useState } from "react";
import {
  GLOSSARY_ROWS,
  buildOnboardingChecklist,
  type OnboardingFlags,
} from "../glossary";

type Props = {
  flags: OnboardingFlags | null;
  hasStation: boolean;
};

export function OnboardingChecklist({ flags, hasStation }: Props) {
  const [showGlossary, setShowGlossary] = useState(false);
  if (!flags) return null;

  const items = buildOnboardingChecklist(flags, hasStation);
  const doneCount = items.filter((i) => i.done).length;
  const setup = items.filter((i) => i.section === "setup");
  const after = items.filter((i) => i.section === "after");

  return (
    <div className="sidebar-checklist">
      <strong>What&apos;s next?</strong>
      {(
        [
          ["Setup", setup],
          ["After first run", after],
        ] as const
      ).map(([title, sectionItems]) => (
        <div key={title}>
          <div className="checklist-section">{title}</div>
          {sectionItems.map((item) => (
            <div key={item.label} className={item.done ? "done" : undefined}>
              {item.done ? "✓" : "○"} {item.label}
              {!item.done && <small>{item.hint}</small>}
            </div>
          ))}
        </div>
      ))}
      <div className="checklist-progress">
        {doneCount}/{items.length} complete
      </div>
      <button
        type="button"
        className="secondary glossary-toggle"
        onClick={() => setShowGlossary((v) => !v)}
      >
        {showGlossary ? "Hide glossary" : "Quick glossary"}
      </button>
      {showGlossary && (
        <dl className="sidebar-glossary">
          {GLOSSARY_ROWS.map((row) => (
            <div key={row.term}>
              <dt>{row.term}</dt>
              <dd>{row.meaning}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
