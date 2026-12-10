"use client";

import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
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

// v3: v2 could persist the chat column auto-collapsed (layout {chat: 0}),
// which then reopened as a sliver; a new id drops those saved layouts.
const LAYOUT_ID = "asterism-workspace-layout-v3";

const subscribeNever = () => () => {};

// Chat opens at a quarter of the window.
const CHAT_DEFAULT_SIZE = "25%";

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
    // Save only widths the user dragged to. Without this, the automatic
    // collapse below (nothing selected) was saved too, so the next page load
    // started with chat at 0 and no remembered width to reopen to.
    onlySaveAfterUserInteractions: true,
  });
  const chatRef = usePanelRef();
  const [collapsed, setCollapsed] = useState(false);

  // The chat width to reopen to: the last one it had while open, else a
  // quarter of the window (e.g. the saved layout has it collapsed). The
  // library's own expand() falls back to minSize when it has no remembered
  // width, which reopened chat as a sliver. collapse() records the width
  // itself because it can run at mount, before onResize has reported one.
  const lastOpenSize = useRef<string | null>(null);
  const collapse = useCallback(() => {
    const chat = chatRef.current;
    if (!chat || chat.isCollapsed()) return;
    lastOpenSize.current = `${chat.getSize().asPercentage}%`;
    chat.collapse();
  }, [chatRef]);
  const expand = useCallback(() => {
    const chat = chatRef.current;
    if (chat?.isCollapsed()) chat.resize(lastOpenSize.current ?? CHAT_DEFAULT_SIZE);
  }, [chatRef]);

  // The saved layout lives in localStorage, which the server can't read, so
  // a server-rendered Group would be built at the default split and React's
  // hydration keeps the server's inline widths rather than patching them:
  // saved widths were never restored. Rendering the Group only in the browser
  // lets its first render already use the saved layout. (Sources load in the
  // browser anyway, so the server-rendered workspace was empty either way.)
  const inBrowser = useSyncExternalStore(subscribeNever, () => true, () => false);

  // inBrowser is a dependency so this also runs once the Group has mounted
  // (on the first render chatRef is still empty).
  useEffect(() => {
    if (autoCollapseChat) collapse();
    else expand();
  }, [autoCollapseChat, collapse, expand, inBrowser]);

  const controls = useMemo(() => ({ collapsed, collapse, expand }), [collapsed, collapse, expand]);

  if (!inBrowser) return null;

  return (
    <ChatPanelControlsContext.Provider value={controls}>
      <Group
        orientation="horizontal"
        id={LAYOUT_ID}
        defaultLayout={defaultLayout}
        onLayoutChanged={onLayoutChanged}
        className="flex min-h-0 flex-1"
        // The drag zone around each 1px separator line: 16px for a mouse
        // (the library default is 10), 28px for touch (default 20).
        resizeTargetMinimumSize={{ fine: 16, coarse: 28 }}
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
          defaultSize={CHAT_DEFAULT_SIZE}
          minSize="280px"
          collapsible
          collapsedSize="0px"
          panelRef={chatRef}
          onResize={(size) => {
            setCollapsed(size.inPixels === 0);
            if (size.inPixels > 0) lastOpenSize.current = `${size.asPercentage}%`;
          }}
          id="chat"
          className="min-w-0"
        >
          {chatPanel}
        </Panel>
      </Group>
    </ChatPanelControlsContext.Provider>
  );
}
