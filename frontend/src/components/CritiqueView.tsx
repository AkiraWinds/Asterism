import { Critique } from "@/lib/api";
import { SectionLabel, Star } from "@/components/ui";
import { AnalysisSectionError } from "./AnalysisSectionError";
import { FeedbackControls } from "./FeedbackControls";
import { useFeedback } from "@/lib/useFeedback";

const SECTIONS: { key: keyof Critique; label: string }[] = [
  { key: "hidden_assumptions", label: "hidden assumptions" },
  { key: "potential_issues", label: "potential issues" },
  { key: "needs_verification", label: "needs verification" },
  { key: "bias_indicators", label: "bias indicators" },
];

export function CritiqueView({
  sourceId,
  critique,
  error,
  onRetry,
  retrying,
}: {
  sourceId: string;
  critique: Critique | null;
  error: string | null;
  onRetry: () => void;
  retrying: boolean;
}) {
  const { find, upsertLocal } = useFeedback(sourceId);

  if (!critique) {
    return <AnalysisSectionError message={error ?? "Unknown error"} onRetry={onRetry} retrying={retrying} />;
  }

  return (
    <div className="flex flex-col gap-8">
      {SECTIONS.map(({ key, label }) => {
        const items = critique[key];
        if (items.length === 0) return null;
        return (
          <section key={key}>
            <SectionLabel>{label}</SectionLabel>
            <ul>
              {items.map((item, i) => (
                <li key={i} className="flex gap-2.5 border-b border-border py-3.5">
                  <Star size={10} className="mt-[7px]" />
                  <div className="min-w-0 flex-1">
                    <p className="font-serif text-[1rem] leading-[1.5] text-foreground">{item}</p>
                    <div className="mt-1.5">
                      <FeedbackControls
                        sourceId={sourceId}
                        kind="critique"
                        content={item}
                        section={key}
                        existingFeedback={find("critique", key, item)}
                        onFeedbackChange={upsertLocal}
                      />
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
