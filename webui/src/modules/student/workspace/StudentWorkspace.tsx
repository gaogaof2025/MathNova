import { Maximize2, Minimize2, Moon, PanelRightClose, PanelRightOpen, Sun, Wifi, WifiOff } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/platform/http/api";

import { Composer } from "@/modules/student/components/Composer";
import { AccountDialog } from "@/modules/student/components/AccountDialog";
import { ConfirmDialog } from "@/shared/ui/ConfirmDialog";
import { LearningModePicker } from "@/modules/student/components/LearningModePicker";
import { LearningPanel } from "@/modules/student/components/LearningPanel";
import { LoginDialog } from "@/modules/student/components/LoginDialog";
import { MessageList } from "@/modules/student/components/MessageList";
import { SettingsDialog } from "@/modules/student/components/SettingsDialog";
import { Sidebar, SidebarToggle } from "@/modules/student/components/Sidebar";
import { ToolDock, type ToolDockTabDropPosition, type ToolDockTool } from "@/modules/student/components/ToolDock";
import { LearningConfigNotice } from "@/modules/student/workspace/LearningConfigNotice";
import { useStudentWorkspace } from "@/modules/student/workspace/public";
import { useSessionScrollRestoration } from "@/modules/student/workspace/hooks/useSessionScrollRestoration";
import type { LearningCatalog } from "@/shared/types";

import tutorLogo from "../../../../logo/ai-tutor.png";

function StudentFooter() {
  return (
    <footer className="student-footer">
      <img src={tutorLogo} width={20} height={20} alt="" />
      <span>打造专属你的AI数学导师</span>
    </footer>
  );
}

function MathNovaWelcome() {
  return (
    <div className="mathnova-welcome">
      <h1>MathNova</h1>
      <h2>数启 · AI 数学导师</h2>
      <p lang="en">Explore Mathematics. Inspire Intelligence.</p>
      <p>探索数学之美，启迪智慧思维。</p>
    </div>
  );
}


interface SessionTools {
  openTools: ToolDockTool[];
  activeTool: ToolDockTool | null;
  menuOpen: boolean;

}

const emptyTools: SessionTools = {
  openTools: [], activeTool: null, menuOpen: false,
};

function visibleTools(openTools: ToolDockTool[], filesOpen: boolean): ToolDockTool[] {
  if (openTools.includes("files") === filesOpen) return openTools;
  return filesOpen ? [...openTools, "files"] : openTools.filter((tool) => tool !== "files");
}


export function StudentWorkspace() {
  const workspace = useStudentWorkspace();
  return <StudentView key={JSON.stringify([workspace.authSession?.user_id, workspace.workspaceId])} workspace={workspace} />;
}

function StudentView({ workspace }: { workspace: ReturnType<typeof useStudentWorkspace> }) {
  const learningContext = workspace.preferences.context;
  const setLearningContext = workspace.setLearningContext;
  const [sidebarOpen, setSidebarOpen] = useState(() => typeof window !== "undefined" && window.matchMedia("(max-width: 1024px)").matches);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [toolDockOpen, setToolDockOpen] = useState(false);
  const [toolDockExpanded, setToolDockExpanded] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [sessionTools, setSessionTools] = useState<Record<string, SessionTools>>({});
  const [toolError, setToolError] = useState("");
  const sessionId = workspace.activeSessionId;
  const toolSessionKey = sessionId ?? "";
  const scopeKey = JSON.stringify([workspace.authSession?.user_id, workspace.workspaceId, sessionId]);
  const tools = sessionTools[toolSessionKey] ?? emptyTools;
  const { menuOpen: toolMenuOpen } = tools;
  const openTools = useMemo(() => visibleTools(tools.openTools, filesOpen), [tools.openTools, filesOpen]);
  const learningPanelOpen = toolDockOpen && openTools.includes("learning");
  const [savedSummary, setSavedSummary] = useState<{ scope: string; summary: string | null } | null>(null);
  const conversationSummary = savedSummary?.scope === scopeKey ? savedSummary.summary : null;
  const lastCompletedTurn = workspace.messages.reduce<string | null>((latest, message) =>
    message.role === "assistant" && message.status === "completed" ? message.turnId : latest, null);
  useEffect(() => {
    if (!sessionId || !workspace.authSession) return;
    let disposed = false;
    let loading = false;
    const refresh = async () => {
      if (loading) return;
      loading = true;
      try {
        const result = await api.getConversationSummary(sessionId);
        if (!disposed) {
          setSavedSummary({ scope: scopeKey, summary: result.summary });
        }
      } catch {
        // Preserve the last committed summary on temporary read failures.
      } finally {
        loading = false;
      }
    };
    void refresh();
    const timer = learningPanelOpen ? window.setInterval(() => void refresh(), 5000) : undefined;
    return () => {
      disposed = true;
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [sessionId, scopeKey, workspace.authSession, workspace.isRunning, lastCompletedTurn, learningPanelOpen]);
  const activeTool = tools.activeTool && openTools.includes(tools.activeTool)
    ? tools.activeTool
    : openTools[openTools.length - 1] ?? null;
  const updateTools = useCallback((id: string, update: (current: SessionTools) => SessionTools) => {
    setSessionTools((all) => {
      const current = all[id] ?? emptyTools;
      const next = update(current);
      return current === next ? all : { ...all, [id]: next };
    });
  }, []);
  const setToolMenuOpen = useCallback((open: boolean) => {
    updateTools(toolSessionKey, (current) => ({ ...current, menuOpen: open }));
  }, [toolSessionKey, updateTools]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [learningCatalog, setLearningCatalog] = useState<LearningCatalog | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{
  kind: "session" | "category";
  id: string;
  label: string;
  onDeleted?: () => void;
} | null>(null);
  const refreshCourseTopics = useCallback(async () => {
    try {
      const { catalog } = await api.getLearningCatalog(workspace.workspaceId);
      setLearningCatalog(catalog);
    } catch {
      // Keep the last successfully loaded catalogue while offline.
    }
  }, [workspace.workspaceId]);
  useEffect(() => {
    if (workspace.bootStatus !== "ready") return;
    const initialRefresh = window.setTimeout(() => void refreshCourseTopics(), 0);
    window.addEventListener("focus", refreshCourseTopics);
    return () => {
      window.clearTimeout(initialRefresh);
      window.removeEventListener("focus", refreshCourseTopics);
    };
  }, [refreshCourseTopics, workspace.bootStatus]);
  useEffect(() => {
    if (learningContext.topic_id && learningCatalog && !learningCatalog.topics.some((topic) => topic.id === learningContext.topic_id)) {
      setLearningContext({ ...learningContext, topic_id: null, topic_name: "" });
    }
  }, [learningCatalog, learningContext, setLearningContext]);
  const activeSession = workspace.sessions.find((session) => session.session_id === workspace.activeSessionId);
  const activeTitle = activeSession?.title || "新的学习对话";
  const statusText = { connected: "已连接", connecting: "正在连接", reconnecting: "正在恢复连接", offline: "离线" }[workspace.socketStatus];
  const statusOnline = workspace.socketStatus === "connected";
  const hasMessages = workspace.loadingMessages || workspace.messages.length > 0;
  const archived = useMemo(() => workspace.sessions.filter((session) => workspace.preferences.sessions[session.session_id]?.archived), [workspace.preferences.sessions, workspace.sessions]);
  const { scrollRef, onScroll } = useSessionScrollRestoration(workspace.activeSessionId, workspace.messages, workspace.loadingMessages);
  const setCollapsed = (collapsed: boolean) => { setSidebarCollapsed(collapsed); };
  const ensureSession = workspace.ensureSession;
  const openTool = useCallback((tool: ToolDockTool) => {
    const select = (id: string | null) => {
      if (id === null) return;
      setToolDockOpen(true);
      updateTools(id, (current) => {
        const visible = visibleTools(current.openTools, filesOpen || tool === "files");
        return {
          ...current, menuOpen: false, activeTool: tool,
          openTools: visible.includes(tool) ? visible : [...visible, tool],
        };
      });
    };
    setToolError("");
    if (tool === "files") {
      setFilesOpen(true);
      select(toolSessionKey);
    } else if (sessionId) select(sessionId);
    else void ensureSession().then(select).catch(() => setToolError("无法创建会话，请重试打开工具。"));
  }, [ensureSession, filesOpen, sessionId, toolSessionKey, updateTools]);

  const reorderTools = (draggedTool: ToolDockTool, targetTool: ToolDockTool, position: ToolDockTabDropPosition) => {
    updateTools(toolSessionKey, (current) => {
      const visible = visibleTools(current.openTools, filesOpen);
      if (!visible.includes(draggedTool) || !visible.includes(targetTool) || draggedTool === targetTool) return current;
      const next = visible.filter((tool) => tool !== draggedTool);
      next.splice(next.indexOf(targetTool) + (position === "after" ? 1 : 0), 0, draggedTool);
      return { ...current, openTools: next };
    });
  };
  const closeTool = (tool: ToolDockTool) => {
    if (tool === "files") setFilesOpen(false);
    updateTools(toolSessionKey, (current) => {
      const next = visibleTools(current.openTools, filesOpen).filter((item) => item !== tool);
      return { ...current, openTools: next, activeTool: current.activeTool === tool ? next[next.length - 1] ?? null : current.activeTool };
    });
  };
  const toggleToolDock = () => {
    if (toolDockOpen) {
      setToolDockExpanded(false);
      setToolMenuOpen(false);
    }
    setToolDockOpen(!toolDockOpen);
  };

  if (workspace.bootStatus === "loading") return <div className="boot-screen"><span className="boot-orbit" /><strong>正在进入 NLP 学习空间</strong><p>连接教学 Agent 与学习记录……</p></div>;
  if (workspace.bootStatus === "error") return <div className="boot-screen error"><WifiOff size={28} /><strong>暂时无法连接后端</strong><p>{workspace.error}</p><button type="button" onClick={() => location.reload()}>重新连接</button></div>;
  if (workspace.bootStatus === "unauthenticated") return <div className="app-shell unauthenticated-app-shell">
    <Sidebar sessions={[]} preferences={workspace.preferences} activeId={null} open={sidebarOpen} collapsed={sidebarCollapsed} connected={false} onClose={() => setSidebarOpen(false)} onCollapse={() => setCollapsed(true)} onExpand={() => setCollapsed(false)} onSelect={() => setLoginOpen(true)} onCreate={() => setLoginOpen(true)} onRename={() => undefined} onMeta={() => undefined} onAddCategory={() => { setLoginOpen(true); return ""; }} onRenameCategory={() => undefined} onDeleteCategory={() => undefined} onDelete={() => undefined} onAccount={() => setLoginOpen(true)} onSettings={() => setLoginOpen(true)} />
    <main className="thread-shell unauthenticated-student-shell">
      <header className="thread-header">
        <SidebarToggle onClick={() => { setCollapsed(false); setSidebarOpen(true); }} />
        <div className="thread-title" />
        <div className="thread-header-actions" />
      </header>
      <section className="empty-thread-home">
        <div>
          <MathNovaWelcome />
          <Composer centered disabled={false} running={false} onSend={() => setLoginOpen(true)} onCancel={() => undefined} />
        </div>
      </section>
      <StudentFooter />
    </main>
    <LoginDialog
      open={loginOpen}
      onClose={() => setLoginOpen(false)}
      onAuthenticate={async (username, password) => {
        await workspace.authenticate(username, password);
        workspace.retryAuthentication();
      }}
    />  </div>;

  const composer = (centered = false) => <Composer
    key={workspace.composerRevision}
    sessionId={workspace.activeSessionId}
    centered={centered}
    disabled={!statusOnline}
    running={workspace.isRunning}
    cancelling={workspace.isCancelling}
    onSend={(text, attachments) => void workspace.send(text, attachments)}
    onSendWhileRunning={workspace.sendWhileRunning}
    onCancel={workspace.cancel}
    onEnsureSession={workspace.ensureSession}
    contextControl={<LearningModePicker value={learningContext.mode} onChange={(mode) => setLearningContext({ ...learningContext, mode })} />}
  />;

  return <div className={["app-shell", "student-app-shell", sidebarCollapsed ? "sidebar-is-collapsed" : "sidebar-is-expanded", toolDockOpen && toolDockExpanded && "tool-dock-expanded"].filter(Boolean).join(" ")}>
    {toolError && <div role="alert" className="error-card">{toolError}</div>}
    {workspace.settingsError && <div className="error-card settings-save-error" role="alert">{workspace.settingsError}</div>}
    <LearningConfigNotice
      requestError={workspace.requestError}
      onClose={workspace.clearRequestError}
    />
    <Sidebar sessions={workspace.sessions} preferences={workspace.preferences} activeId={workspace.activeSessionId} open={sidebarOpen} collapsed={sidebarCollapsed} connected={statusOnline} onClose={() => setSidebarOpen(false)} onCollapse={() => setCollapsed(true)} onExpand={() => setCollapsed(false)} onSelect={workspace.selectSession} onCreate={() => void workspace.startNewChat()} onRename={workspace.renameSessionTitle} onMeta={workspace.updateSessionMeta} onAddCategory={workspace.addCategory} onRenameCategory={workspace.renameCategory} onDeleteCategory={(id, name) => setDeleteTarget({ kind: "category", id, label: name })} onDelete={(id, title, onDeleted) =>
  setDeleteTarget({
    kind: "session",
    id,
    label: title,
    onDeleted,
  })
} onAccount={() => setAccountOpen(true)} onSettings={() => setSettingsOpen(true)} />
    <main className="thread-shell">
      <header className="thread-header">
        <SidebarToggle onClick={() => { setCollapsed(false); setSidebarOpen(true); }} />
        {hasMessages ? <div className="thread-title"><strong>{activeTitle}</strong><span className={statusOnline ? "online" : ""}>{statusOnline ? <Wifi size={12} /> : <WifiOff size={12} />}{statusText}</span></div> : <div className="thread-title" />}
        <div className="thread-header-actions">
          {toolDockOpen && <button className="icon-button tool-dock-expand-toggle" type="button" aria-label={toolDockExpanded ? "还原工具面板" : "展开工具面板"} aria-pressed={toolDockExpanded} onClick={() => setToolDockExpanded((value) => !value)}>{toolDockExpanded ? <Minimize2 size={17} /> : <Maximize2 size={17} />}</button>}
          <button className="icon-button thread-tool-toggle" type="button" aria-label={toolDockOpen ? "关闭工具侧栏" : "打开工具侧栏"} aria-pressed={toolDockOpen} onClick={toggleToolDock}>{toolDockOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}</button>
          <button className="icon-button theme-toggle" type="button" aria-label="切换主题" onClick={() => void workspace.patchSettings({ theme: workspace.settings.theme === "dark" ? "light" : "dark" })}>{workspace.settings.theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button>
        </div>
      </header>
      {hasMessages ? <><div className="thread-scroll" ref={scrollRef} onScroll={onScroll}><MessageList messages={workspace.messages} loading={workspace.loadingMessages} showReasoning={workspace.settings.show_reasoning} streamRenderIntervalMs={workspace.settings.stream_render_interval_ms} onFollowUp={(text) => void workspace.send(text)} /></div>{composer()}</> : <div className="empty-thread-home"><div><MathNovaWelcome />{composer(true)}</div></div>}
      <StudentFooter />
    </main>
      <ToolDock
      key={scopeKey}
      open={toolDockOpen}
      expanded={toolDockExpanded}
      openTools={openTools}
      activeTool={activeTool}
      toolMenuOpen={toolMenuOpen}
      onToolMenuOpenChange={setToolMenuOpen}
      onOpenTool={openTool}
      onReorderTools={reorderTools}
      onCloseTool={closeTool}
      onActiveToolChange={(tool) => updateTools(toolSessionKey, (current) => ({ ...current, activeTool: tool }))}
      learningPanel={<LearningPanel open onClose={() => closeTool("learning")} title={activeTitle} context={workspace.preferences.context} meta={workspace.activeMeta} summary={conversationSummary} messages={workspace.messages} catalog={learningCatalog} onPrompt={(content) => { setToolDockOpen(false); setToolDockExpanded(false); setToolMenuOpen(false); void workspace.send(content); }} onMeta={(patch) => { if (workspace.activeSessionId) workspace.updateSessionMeta(workspace.activeSessionId, patch); }} />}
      filesUserId={workspace.authSession?.user_id ?? null}
      filesWorkspaceId={workspace.workspaceId}
    />
    <SettingsDialog
      open={settingsOpen}
      settings={workspace.settings}
      onClose={() => setSettingsOpen(false)}
      onChange={(patch) => void workspace.patchSettings(patch)}
    />
    <AccountDialog open={accountOpen} session={workspace.authSession} onClose={() => setAccountOpen(false)} onLogout={async () => { await workspace.logout(); setSessionTools({}); setAccountOpen(false); }} />
    <ConfirmDialog
  open={!!deleteTarget}
  title={
    deleteTarget?.kind === "session"
      ? `删除“${deleteTarget.label}”对话？`
      : `删除“${deleteTarget?.label ?? ""}”分类？`
  }
  description={
    deleteTarget?.kind === "session"
      ? "删除后将同时清除后端对话记录，此操作无法撤销。"
      : "分类中的对话会保留，并移回“未分类”。"
  }
  onClose={() => setDeleteTarget(null)}
  onConfirm={() => {
    if (!deleteTarget) return;

    const target = deleteTarget;
    setDeleteTarget(null);

    if (target.kind === "session") {
      void workspace.deleteSession(target.id).then(() => {
        setSessionTools((all) => {
          const next = { ...all };
          delete next[target.id];
          return next;
        });
        target.onDeleted?.();
      });
      return;
    }

    workspace.deleteCategory(target.id);
  }}
    />

{archived.length > 0 && <span className="sr-only">已归档 {archived.length} 个学习对话</span>}
  </div>;
}
