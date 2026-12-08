// frontend/src/app/wiki/page.tsx — opens the most connected page (or the
// "No wiki yet" intro); see WikiView.
"use client";

import { WikiView } from "@/components/WikiView";

export default function WikiIndexPage() {
  return <WikiView slug={null} />;
}
