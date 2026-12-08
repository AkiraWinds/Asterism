// frontend/src/app/wiki/[slug]/page.tsx
"use client";

import { useParams } from "next/navigation";
import { WikiView } from "@/components/WikiView";

export default function WikiSlugPage() {
  const params = useParams<{ slug: string }>();
  const slug = typeof params?.slug === "string" ? decodeURIComponent(params.slug) : null;
  return <WikiView slug={slug} />;
}
