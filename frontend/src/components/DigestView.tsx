import { Digest } from "@/lib/api";
import { SectionLabel, Star } from "@/components/ui";
import { AnalysisSectionError } from "./AnalysisSectionError";
import { FeedbackControls } from "./FeedbackControls";
import { useFeedback } from "@/lib/useFeedback";

export function DigestView({
  sourceId,
  digest,
  error,
  onRetry,
  retrying,
}: {
  sourceId: string;
  digest: Digest | null;
  error: string | null;
  onRetry: () => void;
  retrying: boolean;
}) {
  const { find, upsertLocal } = useFeedback(sourceId);

  if (!digest) {
    return <AnalysisSectionError message={error ?? "Unknown error"} onRetry={onRetry} retrying={retrying} />;
  }

  return (
    <div className="flex flex-col gap-8">
      <p className="font-serif text-[1.15625rem] leading-[1.7] text-foreground">{digest.summary}</p>

      {digest.highlights.length > 0 && (
        <section>
          <SectionLabel>highlights</SectionLabel>
          <ul>
            {digest.highlights.map((h) => (
              <li key={h.id} className="flex gap-2.5 border-b border-border py-3.5">
                <Star size={10} className="mt-[7px]" />
                <div className="min-w-0">
                  <p className="font-serif text-[1rem] leading-[1.5] text-foreground">{h.text}</p>
                  <p className="sc mt-1 text-[0.75rem] text-muted-foreground">{h.type}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {digest.concepts.length > 0 && (
        <section>
          <SectionLabel>concepts</SectionLabel>
          <ul>
            {digest.concepts.map((c) => (
              <li key={c.id} className="flex gap-2.5 border-b border-border py-3.5">
                <Star size={10} className="mt-[7px]" />
                <div className="min-w-0 flex-1">
                  <p className="font-serif text-[1rem] leading-[1.5] text-foreground">
                    <span className="font-medium">{c.term}</span> — {c.definition}
                  </p>
                  <div className="mt-1.5">
                    <FeedbackControls
                      sourceId={sourceId}
                      kind="concept"
                      content={c.definition}
                      term={c.term}
                      existingFeedback={find("concept", undefined, c.definition)}
                      onFeedbackChange={upsertLocal}
                    />
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {digest.structure.length > 0 && (
        <section>
          <SectionLabel>structure</SectionLabel>
          <ol className="mt-3 list-decimal space-y-1.5 pl-5 font-serif text-[1rem] leading-[1.5] text-foreground marker:text-muted-foreground">
            {digest.structure.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
