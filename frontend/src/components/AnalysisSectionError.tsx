import { Button } from "@/components/ui";

// Quiet failure line + Retry, no red box (redesign section 6).
export function AnalysisSectionError({
  message,
  onRetry,
  retrying,
}: {
  message: string;
  onRetry: () => void;
  retrying: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-3 py-2">
      <p className="text-[0.8125rem] text-destructive">This section failed to analyze: {message}</p>
      <Button onClick={onRetry} disabled={retrying} className="h-8">
        {retrying ? "Retrying…" : "Retry"}
      </Button>
    </div>
  );
}
