import { Claim } from "@/lib/api";
import { Star } from "@/components/ui";
import { AnalysisSectionError } from "./AnalysisSectionError";
import { FeedbackControls } from "./FeedbackControls";
import { useFeedback } from "@/lib/useFeedback";

const TYPE_LABELS: Record<Claim["type"], string> = {
  factual: "factual",
  opinion: "opinion",
  prediction: "prediction",
};

export function ClaimsView({
  sourceId,
  claims,
  error,
  onRetry,
  retrying,
}: {
  sourceId: string;
  claims: Claim[] | null;
  error: string | null;
  onRetry: () => void;
  retrying: boolean;
}) {
  const { find, upsertLocal } = useFeedback(sourceId);

  if (!claims) {
    return <AnalysisSectionError message={error ?? "Unknown error"} onRetry={onRetry} retrying={retrying} />;
  }

  if (claims.length === 0) {
    return <p className="font-serif italic text-muted-foreground">No claims extracted.</p>;
  }

  return (
    <ul className="border-t border-border">
      {claims.map((claim) => (
        <li key={claim.id} className="flex gap-2.5 border-b border-border py-4">
          <Star size={10} className="mt-[7px]" />
          <div className="min-w-0 flex-1">
            <p className="sc text-[0.75rem] font-medium text-muted-foreground">{TYPE_LABELS[claim.type]}</p>
            <p className="mt-1 font-serif text-[1rem] leading-[1.5] text-foreground">{claim.text}</p>
            <blockquote className="mt-2 border-l-2 border-accent pl-3 font-serif text-[0.9375rem] italic leading-[1.5] text-muted-foreground">
              {claim.source_quote}
            </blockquote>
            <div className="mt-2">
              <FeedbackControls
                sourceId={sourceId}
                kind="claim"
                content={claim.source_quote}
                existingFeedback={find("claim", undefined, claim.source_quote)}
                onFeedbackChange={upsertLocal}
              />
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}
