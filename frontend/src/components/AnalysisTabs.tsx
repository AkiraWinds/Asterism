"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AnalysisResult } from "@/lib/api";
import { TabsUnderline } from "@/components/ui";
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

// The reader pane already shows the title as the page heading. Extracted
// pages usually repeat it as their first heading, often after a line or two of
// page chrome (an event or section label). When the first heading is the title,
// drop it and everything above it; otherwise leave the content alone.
function withoutRepeatedTitle(content: string, title: string): string {
  const first = content.match(/^#{1,6}[ \t]+(.+?)[ \t#]*$/m);
  const normalize = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();
  if (!first || normalize(first[1]) !== normalize(title)) return content;
  return content.slice(first.index! + first[0].length);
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
  analysis: AnalysisResult;
  onRetry: () => void;
  retrying: boolean;
  active: AnalysisTab;
  onTabChange: (tab: AnalysisTab) => void;
}) {
  return (
    <div className="mt-6">
      <TabsUnderline tabs={TABS} value={active} onChange={onTabChange} />

      {/* One reading column for every tab; no card box around the article. */}
      <div className="mt-8">
        {active === "reader" && (
          <div className="prose prose-paper max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{withoutRepeatedTitle(content, title)}</ReactMarkdown>
          </div>
        )}
        {active === "digest" && (
          <DigestView
            sourceId={sourceId}
            digest={analysis.digest}
            error={analysis.digest_error}
            onRetry={onRetry}
            retrying={retrying}
          />
        )}
        {active === "critique" && (
          <CritiqueView
            sourceId={sourceId}
            critique={analysis.critique}
            error={analysis.critique_error}
            onRetry={onRetry}
            retrying={retrying}
          />
        )}
        {active === "claims" && (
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
