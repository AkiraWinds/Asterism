"use client";

// Boost topics for the Radar right column: removable chips + one underline
// input (Enter to add). Self-contained — nothing else on the page reads them.
import { useEffect, useState } from "react";
import { addBoostTopic, deleteBoostTopic, listBoostTopics, BoostTopic } from "@/lib/api";
import { Chip, SectionLabel, UnderlineInput } from "./ui";

export function RadarBoostTopics() {
  const [topics, setTopics] = useState<BoostTopic[]>([]);
  const [topicTerm, setTopicTerm] = useState("");
  const [topicError, setTopicError] = useState<string | null>(null);

  useEffect(() => {
    listBoostTopics()
      .then(setTopics)
      .catch((err) => setTopicError(err instanceof Error ? err.message : "Failed to load boost topics"));
  }, []);

  async function handleAddTopic(e: React.FormEvent) {
    e.preventDefault();
    const term = topicTerm.trim();
    if (!term) return;
    setTopicError(null);
    try {
      await addBoostTopic(term);
      setTopicTerm("");
      setTopics(await listBoostTopics());
    } catch (err) {
      setTopicError(err instanceof Error ? err.message : "Failed to add topic");
    }
  }

  async function handleDeleteTopic(id: string) {
    setTopicError(null);
    try {
      await deleteBoostTopic(id);
      setTopics(await listBoostTopics());
    } catch (err) {
      setTopicError(err instanceof Error ? err.message : "Failed to delete topic");
    }
  }

  return (
    <section>
      <SectionLabel>boost topics</SectionLabel>
      {topics.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {topics.map((t) => (
            <Chip key={t.id} onRemove={() => handleDeleteTopic(t.id)} tabIndex={-1}>
              {t.term}
            </Chip>
          ))}
        </div>
      )}
      <form onSubmit={handleAddTopic} className="mt-3">
        <UnderlineInput
          value={topicTerm}
          onChange={(e) => setTopicTerm(e.target.value)}
          placeholder="Add topic…"
          aria-label="Add boost topic"
        />
      </form>
      {topicError && <p className="mt-2 text-[0.75rem] text-destructive/80">{topicError}</p>}
    </section>
  );
}
