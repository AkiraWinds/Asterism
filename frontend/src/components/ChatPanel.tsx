"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChatTurn,
  ConversationSummary,
  createConversation,
  deleteConversation,
  getChatHistory,
  listConversations,
  saveHighlight,
  streamChatMessage,
} from "@/lib/api";
import { ArrowUp, BookmarkSimple, CaretDown, CaretRight, Check, Plus, X } from "@phosphor-icons/react";
import { Badge, FloatCard, cx } from "@/components/ui";
import { useChatPanelControls } from "./WorkspaceLayout";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export function ChatPanel({
  sourceId,
  sourceTitle,
  attachedHighlight,
  onClearAttachedHighlight,
}: {
  sourceId: string;
  /** Used only for the composer placeholder ("Ask about {title}…"). */
  sourceTitle?: string;
  attachedHighlight: string | null;
  onClearAttachedHighlight: () => void;
}) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [loadError, setLoadError] = useState<string | null>(null);
  // "Save as note" state for assistant turns, keyed by turn index — UI-only,
  // not persisted (a turn already saved is a harmless duplicate no-op if
  // saved again; see find_duplicate_highlight on the backend), so this
  // resets on reload rather than round-tripping through the API on load.
  const [savedTurns, setSavedTurns] = useState<Set<number>>(new Set());
  const [savingTurn, setSavingTurn] = useState<number | null>(null);
  const [saveErrors, setSaveErrors] = useState<Record<number, string>>({});
  const bottomRef = useRef<HTMLDivElement>(null);
  const [threadMenuOpen, setThreadMenuOpen] = useState(false);
  const { collapse } = useChatPanelControls();

  useEffect(() => {
    listConversations(sourceId)
      .then((list) => {
        setConversations(list);
        setActiveId((prev) => prev ?? list[0]?.id ?? null);
      })
      .catch((err) => setLoadError(err instanceof Error ? err.message : "Failed to load chats"));
  }, [sourceId]);

  useEffect(() => {
    if (!activeId) return;
    getChatHistory(sourceId, activeId)
      .then(setTurns)
      .catch((err) => setLoadError(err instanceof Error ? err.message : "Failed to load chat"));
  }, [sourceId, activeId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, streamingText]);

  async function handleNewChat() {
    const created = await createConversation(sourceId);
    setConversations((prev) => [...prev, created]);
    setActiveId(created.id);
  }

  async function handleDeleteChat(id: string) {
    if (!window.confirm("Delete this chat? This can't be undone.")) return;
    const replacement = await deleteConversation(sourceId, id);
    const list = await listConversations(sourceId);
    setConversations(list);
    if (activeId === id) {
      setActiveId(replacement?.id ?? list[0]?.id ?? null);
    }
  }

  async function handleSend() {
    const message = input.trim();
    if (!message || sending || !activeId) return;

    setInput("");
    setSending(true);
    setStreamingText("");
    const userTurn: ChatTurn = {
      role: "user",
      content: message,
      attached_highlight: attachedHighlight,
      truncated: false,
      created_at: new Date().toISOString(),
    };
    setTurns((prev) => [...prev, userTurn]);

    try {
      let accumulated = "";
      const { truncated } = await streamChatMessage(sourceId, activeId, message, attachedHighlight, (chunk) => {
        accumulated += chunk;
        setStreamingText(accumulated);
      });
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: accumulated,
          attached_highlight: null,
          truncated,
          created_at: new Date().toISOString(),
        },
      ]);
      // The highlight was successfully sent as context for this turn — don't
      // let it silently persist and get attached to unrelated future messages.
      onClearAttachedHighlight();
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: err instanceof Error ? err.message : "Failed to send message",
          attached_highlight: null,
          truncated: true,
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setStreamingText("");
      setSending(false);
    }
  }

  // Saves a finished assistant reply into the same highlight/note store the
  // reader's text-selection toolbar writes to — reusing POST
  // /sources/{id}/highlights with note: null, the same way promote_feedback
  // already reuses it for non-source-quote AI content on the backend. That
  // also means a saved reply goes through concept extraction into the graph,
  // same as any other highlight.
  async function handleSaveAsNote(turnIndex: number, content: string) {
    if (savingTurn !== null || savedTurns.has(turnIndex)) return;
    setSavingTurn(turnIndex);
    setSaveErrors((prev) => {
      const next = { ...prev };
      delete next[turnIndex];
      return next;
    });
    try {
      const result = await saveHighlight(sourceId, content, null);
      setSavedTurns((prev) => new Set(prev).add(turnIndex));
      if (result.extraction_error) {
        setSaveErrors((prev) => ({ ...prev, [turnIndex]: `Saved, but concept extraction failed: ${result.extraction_error}` }));
      }
    } catch (err) {
      setSaveErrors((prev) => ({ ...prev, [turnIndex]: err instanceof Error ? err.message : "Failed to save" }));
    } finally {
      setSavingTurn(null);
    }
  }

  const activeConversation = conversations.find((c) => c.id === activeId);

  const markdownClass = "prose prose-paper prose-chat max-w-none";

  return (
    <div className="flex h-full flex-col">
      <div className="shrink-0 pb-3 pl-6 pr-8 pt-6">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-serif text-[1.25rem] font-medium text-foreground">Ask this source</h2>
          <button
            type="button"
            onClick={collapse}
            aria-label="Collapse chat"
            title="Collapse chat"
            className="rounded p-1 text-muted-foreground transition-colors hover:text-foreground"
          >
            <CaretRight size={16} />
          </button>
        </div>

        {/* Conversation switcher: a quiet dropdown instead of a tab strip. */}
        <div className="relative mt-1">
          <button
            type="button"
            onClick={() => setThreadMenuOpen((v) => !v)}
            aria-expanded={threadMenuOpen}
            aria-haspopup="menu"
            className="inline-flex items-center gap-1 text-[0.75rem] text-muted-foreground transition-colors hover:text-foreground"
          >
            {activeConversation?.title ?? "Main thread"} <CaretDown size={11} />
          </button>
          {threadMenuOpen && (
            <FloatCard role="menu" className="absolute left-0 top-6 z-20 w-60 py-1.5">
              {conversations.map((c) => (
                <div key={c.id} className="group flex items-center gap-2 px-3 py-1.5 text-[0.8125rem]">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setActiveId(c.id);
                      setThreadMenuOpen(false);
                    }}
                    className={cx(
                      "min-w-0 flex-1 truncate text-left",
                      c.id === activeId ? "font-medium text-accent" : "text-foreground"
                    )}
                  >
                    {c.title}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteChat(c.id)}
                    aria-label={`Delete ${c.title}`}
                    className="text-muted-foreground opacity-0 hover:text-destructive focus:opacity-100 group-hover:opacity-100"
                  >
                    <X size={12} />
                  </button>
                </div>
              ))}
              <div className="mt-1 border-t border-border px-3 pt-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setThreadMenuOpen(false);
                    handleNewChat();
                  }}
                  className="inline-flex items-center gap-1.5 py-1 text-[0.8125rem] font-medium text-accent"
                >
                  <Plus size={12} /> New thread
                </button>
              </div>
            </FloatCard>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto pb-4 pl-6 pr-8">
        {loadError && <p className="text-[0.8125rem] text-destructive">{loadError}</p>}
        {turns.map((turn, i) =>
          turn.role === "user" ? (
            <div key={i} className="flex justify-end pl-8">
              <p className="rounded-[16px] rounded-br-sm bg-muted/70 px-4 py-2.5 text-[0.875rem] text-foreground">
                {turn.content}
              </p>
            </div>
          ) : (
            <div key={i} className="group">
              <div className={markdownClass}>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{turn.content}</ReactMarkdown>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[0.75rem]">
                {turn.truncated && <p className="text-muted-foreground">Response interrupted</p>}
                {!turn.truncated && turn.content && (
                  <button
                    type="button"
                    onClick={() => handleSaveAsNote(i, turn.content)}
                    disabled={savingTurn === i || savedTurns.has(i)}
                    className={cx(
                      "flex items-center gap-1 transition-opacity duration-150",
                      savedTurns.has(i) || savingTurn === i ? "opacity-100" : "opacity-0 focus:opacity-100 group-hover:opacity-100",
                      savedTurns.has(i) ? "text-accent" : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {savedTurns.has(i) ? (
                      <>
                        <Check size={12} /> Saved to highlights
                      </>
                    ) : (
                      <>
                        <BookmarkSimple size={12} /> {savingTurn === i ? "Saving…" : "Save to highlights"}
                      </>
                    )}
                  </button>
                )}
                {saveErrors[i] && <p className="text-destructive">{saveErrors[i]}</p>}
              </div>
            </div>
          )
        )}
        {sending && (
          <div>
            {streamingText ? (
              <div className={markdownClass}>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamingText}</ReactMarkdown>
              </div>
            ) : (
              <p className="inline-flex items-center gap-1 py-2 text-muted-foreground" aria-label="Thinking">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current" />
              </p>
            )}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="shrink-0 space-y-2.5 border-t border-border pb-5 pl-6 pr-8 pt-3">
        {attachedHighlight && (
          <Badge onRemove={onClearAttachedHighlight}>
            Highlight · &ldquo;{attachedHighlight.slice(0, 60)}
            {attachedHighlight.length > 60 ? "…" : ""}&rdquo;
          </Badge>
        )}
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") handleSend();
            }}
            placeholder={sourceTitle ? `Ask about ${sourceTitle}…` : "Ask about this source…"}
            aria-label="Message"
            disabled={sending}
            className="min-w-0 flex-1 bg-transparent py-2 text-[0.875rem] text-foreground outline-none placeholder:text-muted-foreground"
          />
          <button
            type="button"
            onClick={handleSend}
            disabled={sending || !input.trim()}
            aria-label="Send"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent text-accent-on transition-colors hover:bg-accent-hover disabled:opacity-40"
          >
            <ArrowUp size={15} weight="bold" />
          </button>
        </div>
      </div>
    </div>
  );
}
