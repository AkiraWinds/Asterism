"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AnalysisResult } from "@/lib/api";
import { TabsUnderline } from "@/components/ui";
import { DigestView } from "./DigestView";
import { CritiqueView } from "./CritiqueView";
import { ClaimsView } from "./ClaimsView";
import { withoutRepeatedTitle } from "@/lib/withoutRepeatedTitle";

export type AnalysisTab = "reader" | "digest" | "critique" | "claims";

const TABS: { value: AnalysisTab; label: string }[] = [
  { value: "reader", label: "Reader" },
  { value: "digest", label: "Digest" },
  { value: "critique", label: "Critique" },
  { value: "claims", label: "Claims" },
];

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
