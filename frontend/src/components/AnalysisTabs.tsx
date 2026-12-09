"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AnalysisResult } from "@/lib/api";
import { Button, TabsUnderline } from "@/components/ui";
import { DigestView } from "./DigestView";
import { CritiqueView } from "./CritiqueView";
import { ClaimsView } from "./ClaimsView";

export type AnalysisTab = "reader" | "digest" | "critique" | "claims";

const TABS: { value: AnalysisTab; label: string }[] = [
  { value: "reader", label: "Reader" },
  { value: "digest", label: "Digest" },
  { value: "critique", label: "Critique" },
  { value: "claims", label: "Claims" },
];

// The reader pane already shows the title as the page heading, and extracted
// articles usually open with that same text as an H1 — drop that one repeat.
function withoutRepeatedTitle(content: string, title: string): string {
  const first = content.match(/^\s*#[ \t]+(.+?)[ \t#]*(?:\n|$)/);
  const same = first && first[1].trim().toLowerCase() === title.trim().toLowerCase();
  return same ? content.slice(first[0].length) : content;
}

export function AnalysisTabs({
  sourceId,
  title,
  content,
  analysis,
  onRetry,
  retrying,
  active,
  onTabChange,
}: {
  sourceId: string;
  title: string;
  content: string;
  // null while the analysis is still running (or hasn't started): the Reader
  // tab works without it, the AI tabs show a placeholder until it lands.
  analysis: AnalysisResult | null;
  onRetry: () => void;
  retrying: boolean;
  active: AnalysisTab;
  onTabChange: (tab: AnalysisTab) => void;
}) {
  return (
    <div className="mt-6">
      <TabsUnderline tabs={TABS} value={active} onChange={onTabChange} />

      {/* One reading column for every tab; no card box around the article. */}
      <div className="mt-8 max-w-[620px]">
        {active === "reader" && (
          <div className="prose prose-paper max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{withoutRepeatedTitle(content, title)}</ReactMarkdown>
          </div>
        )}
        {active !== "reader" && !analysis && (
          <div className="flex items-center gap-3 text-[0.8125rem] text-muted-foreground">
            {retrying ? (
              <p className="font-serif italic">Analyzing… this tab fills in when it&apos;s done.</p>
            ) : (
              <Button variant="primary" onClick={onRetry}>
                Analyze
              </Button>
            )}
          </div>
        )}
        {active === "digest" && analysis && (
          <DigestView
            sourceId={sourceId}
            digest={analysis.digest}
            error={analysis.digest_error}
            onRetry={onRetry}
            retrying={retrying}
          />
        )}
        {active === "critique" && analysis && (
          <CritiqueView
            sourceId={sourceId}
            critique={analysis.critique}
            error={analysis.critique_error}
            onRetry={onRetry}
            retrying={retrying}
          />
        )}
        {active === "claims" && analysis && (
          <ClaimsView
            sourceId={sourceId}
            claims={analysis.claims}
            error={analysis.claims_error}
            onRetry={onRetry}
            retrying={retrying}
          />
        )}
      </div>
    </div>
  );
}
