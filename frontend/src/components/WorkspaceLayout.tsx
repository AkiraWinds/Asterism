"use client";

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Panel, Group, Separator, useDefaultLayout, usePanelRef } from "react-resizable-panels";

interface WorkspaceLayoutProps {
  deleteError?: ReactNode;
  libraryColumn: ReactNode;
  readerPane: ReactNode;
  chatPanel: ReactNode;
  /** When true (no source selected) the chat column collapses itself; it re-expands once this turns false. */
  autoCollapseChat?: boolean;
}

// Guards every localStorage access so a corrupted/tampered stored value (or
// storage being unavailable, e.g. private-browsing quota errors, or absent
// entirely during SSR where `localStorage` is undefined) can never throw
// during render. getItem additionally round-trips the value through
// JSON.parse itself: the library's own defaultLayout derivation does an
// unguarded JSON.parse on whatever getItem returns, so invalid JSON has to
// be filtered out here rather than relying on the caller to catch it.
const safeStorage = {
  getItem: (key: string) => {
    try {
      const value = localStorage.getItem(key);
      JSON.parse(value ?? "null");
      return value;
    } catch {
      return null;
    }
  },
  setItem: (key: string, value: string) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Storage full/blocked — silently skip persistence rather than crash.
    }
  },
};

// Lets the chat header's chevron collapse the chat column and the reader's
// "Ask" button bring it back, without threading callbacks through page.tsx.
interface ChatPanelControls {
  collapsed: boolean;
  collapse: () => void;
  expand: () => void;
}
const ChatPanelControlsContext = createContext<ChatPanelControls>({
  collapsed: false,
  collapse: () => {},
  expand: () => {},
});
export function useChatPanelControls(): ChatPanelControls {
  return useContext(ChatPanelControlsContext);
}

// v2: the Editorial-paper redesign changed the default split (22/53/25) and
// made chat collapsible — a new id keeps old saved widths from fighting it.
const LAYOUT_ID = "asterism-workspace-layout-v2";

export function WorkspaceLayout({
  deleteError,
  libraryColumn,
  readerPane,
  chatPanel,
  autoCollapseChat = false,
}: WorkspaceLayoutProps) {
  const { defaultLayout, onLayoutChanged } = useDefaultLayout({
    id: LAYOUT_ID,
    storage: safeStorage,
  });
  const chatRef = usePanelRef();
  const [collapsed, setCollapsed] = useState(false);

  const collapse = useCallback(() => chatRef.current?.collapse(), [chatRef]);
  const expand = useCallback(() => chatRef.current?.expand(), [chatRef]);

  useEffect(() => {
    if (autoCollapseChat) collapse();
    else expand();
  }, [autoCollapseChat, collapse, expand]);

  const controls = useMemo(() => ({ collapsed, collapse, expand }), [collapsed, collapse, expand]);

  return (
    <ChatPanelControlsContext.Provider value={controls}>
      <Group
        orientation="horizontal"
        id={LAYOUT_ID}
        defaultLayout={defaultLayout}
        onLayoutChanged={onLayoutChanged}
        className="flex min-h-0 flex-1"
      >
        {/* minSize/defaultSize are numbers-as-pixels or strings-as-units in
            this library, never bare-number percentages — explicit "%"/"px"
            units keep these panels at their intended split with pixel
            floors. Stable ids keep the persisted layout (see safeStorage
            above) tied to these specific panels rather than to tree position
            via React's useId(), so future markup changes don't silently
            discard a user's saved widths. */}
        <Panel defaultSize="22%" minSize="240px" id="library" className="min-w-0">
          {deleteError}
          {libraryColumn}
        </Panel>

        <Separator className="workspace-resize-handle" disableDoubleClick />

        <Panel defaultSize="53%" minSize="420px" id="reader" className="min-w-0">
          {readerPane}
        </Panel>

        <Separator className="workspace-resize-handle" disableDoubleClick />

        <Panel
          defaultSize="25%"
          minSize="280px"
          collapsible
          collapsedSize="0px"
          panelRef={chatRef}
          onResize={(size) => setCollapsed(size.inPixels === 0)}
          id="chat"
          className="min-w-0"
        >
          {chatPanel}
        </Panel>
      </Group>
    </ChatPanelControlsContext.Provider>
  );
}
