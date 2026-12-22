import { BookOpenCheck, FileText, Plus, X } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import type { CSSProperties, DragEvent, KeyboardEvent, PointerEvent, ReactNode } from "react";
import { FilesPanel } from "./FilesPanel";

export type ToolDockTool = "files" | "learning";
export type ToolDockTabDropPosition = "before" | "after";
const tools: Array<{
  id: ToolDockTool;
  label: string;
  buttonLabel: string;
  icon: typeof FileText;
  description: string;
}> = [
  { id: "files", label: "文件", buttonLabel: "打开文件工具", icon: FileText, description: "导入并预览 Markdown、TXT 与代码文档。" },
  { id: "learning", label: "学习记录", buttonLabel: "打开学习记录工具", icon: BookOpenCheck, description: "查看本次对话涉及的概念与摘要。" },
];

const DEFAULT_DOCK_WIDTH = 420;
const MIN_DOCK_WIDTH = 320;
const MIN_THREAD_WIDTH = 320;
const DESKTOP_SIDEBAR_WIDTH = 252;
const MOBILE_DOCK_VIEWPORT_RATIO = 0.92;
const TOOL_PANEL_RESIZER_WIDTH = 8;
const MIN_TOOL_PANEL_WIDTH = 96;

function equalToolPanelWidths(count: number) {
  return count > 0 ? Array.from({ length: count }, () => 100 / count) : [];
}

function resizeToolPanelWidths(widths: number[], index: number, deltaPx: number, containerWidth: number) {
  if (index < 0 || index >= widths.length - 1 || containerWidth <= 0) return widths;
  const usableWidth = Math.max(1, containerWidth - TOOL_PANEL_RESIZER_WIDTH * (widths.length - 1));
  const minShare = Math.min(48, (MIN_TOOL_PANEL_WIDTH / usableWidth) * 100);
  const desiredDelta = (deltaPx / usableWidth) * 100;
  const minDelta = minShare - widths[index];
  const maxDelta = widths[index + 1] - minShare;
  const appliedDelta = Math.max(minDelta, Math.min(maxDelta, desiredDelta));
  const next = [...widths];
  next[index] += appliedDelta;
  next[index + 1] -= appliedDelta;
  return next;
}

function getMaxDockWidth() {
  const viewportWidth = window.innerWidth;
  if (viewportWidth <= 900) {
    return Math.max(
      MIN_DOCK_WIDTH,
      Math.floor(viewportWidth * MOBILE_DOCK_VIEWPORT_RATIO),
    );
  }

  const sidebarWidth = viewportWidth > 1024 ? DESKTOP_SIDEBAR_WIDTH : 0;
  return Math.max(
    MIN_DOCK_WIDTH,
    viewportWidth - sidebarWidth - MIN_THREAD_WIDTH,
  );
}

function ToolDockDecoration() {
  return <span className="tool-dock-decoration" data-testid="tool-dock-decoration" aria-hidden="true">·</span>;
}

function ToolPicker({ onOpenTool }: { onOpenTool: (tool: ToolDockTool) => void }) {
  return <nav className="tool-dock-picker" role="menu" aria-label="工具列表">
    {tools.map((item) => {
      const Icon = item.icon;
      return <button key={item.id} type="button" role="menuitem" aria-label={item.buttonLabel} onClick={() => onOpenTool(item.id)}>
        <span><Icon size={17} /></span>
        <strong>{item.label}</strong>
        <ToolDockDecoration />
      </button>;
    })}
  </nav>;
}

export function ToolDock({ open, expanded, openTools, activeTool, toolMenuOpen, onToolMenuOpenChange, onOpenTool, onReorderTools, onCloseTool, onActiveToolChange, learningPanel, filesUserId, filesWorkspaceId }: {
  open: boolean;
  expanded: boolean;
  openTools: ToolDockTool[];
  activeTool: ToolDockTool | null;
  toolMenuOpen: boolean;
  onToolMenuOpenChange: (open: boolean) => void;
  onOpenTool: (tool: ToolDockTool) => void;
  onReorderTools: (draggedTool: ToolDockTool, targetTool: ToolDockTool, position: ToolDockTabDropPosition) => void;
  onCloseTool: (tool: ToolDockTool) => void;
  onActiveToolChange: (tool: ToolDockTool | null) => void;
  learningPanel: ReactNode;
  filesUserId: string | null;
  filesWorkspaceId: string;
}) {
  const [width, setWidth] = useState(() =>
  Math.min(DEFAULT_DOCK_WIDTH, getMaxDockWidth()),
);
  const [resizing, setResizing] = useState(false);
  const [maxWidth, setMaxWidth] = useState(getMaxDockWidth);
  const resizeStart = useRef<{ pointerX: number; width: number } | null>(null);
  const tabStripRef = useRef<HTMLDivElement>(null);
  const tabsHeaderRef = useRef<HTMLElement>(null);
  const draggedTool = useRef<ToolDockTool | null>(null);
  const lastDragOver = useRef<{ tool: ToolDockTool; position: ToolDockTabDropPosition } | null>(null);
  const [draggingTool, setDraggingTool] = useState<ToolDockTool | null>(null);
  const [dragOverTool, setDragOverTool] = useState<ToolDockTool | null>(null);
  const panelStripRef = useRef<HTMLDivElement>(null);
  const panelResizeStart = useRef<{ index: number; pointerX: number; widths: number[]; containerWidth: number } | null>(null);
  const [panelWidths, setPanelWidths] = useState(() => equalToolPanelWidths(openTools.length));
  const [panelResizing, setPanelResizing] = useState(false);

  useEffect(() => {
    const updateMaxWidth = () => {
      const nextMaxWidth = getMaxDockWidth();
      setMaxWidth(nextMaxWidth);
      setWidth((current) => Math.min(current, nextMaxWidth));
    };
    window.addEventListener("resize", updateMaxWidth);
    return () => window.removeEventListener("resize", updateMaxWidth);
  }, []);

  useEffect(() => {
    if (!toolMenuOpen) return undefined;
    const closeMenuOnOutsidePointer = (event: globalThis.PointerEvent) => {
      const target = event.target;
      if (target instanceof Node && tabsHeaderRef.current?.contains(target)) return;
      onToolMenuOpenChange(false);
    };
    document.addEventListener("pointerdown", closeMenuOnOutsidePointer);
    return () => document.removeEventListener("pointerdown", closeMenuOnOutsidePointer);
  }, [onToolMenuOpenChange, toolMenuOpen]);

  useEffect(() => {
    if (!resizing) return undefined;
    const handlePointerMove = (event: globalThis.PointerEvent) => {
      const start = resizeStart.current;
      if (!start) return;
      const nextWidth = Math.min(maxWidth, Math.max(MIN_DOCK_WIDTH, start.width - (event.clientX - start.pointerX)));
      setWidth(nextWidth);
    };
    const stopResizing = () => {
      resizeStart.current = null;
      setResizing(false);
    };
    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", stopResizing, { once: true });
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", stopResizing);
    };
  }, [maxWidth, resizing]);

  useEffect(() => {
    if (!panelResizing) return undefined;
    const handlePanelPointerMove = (event: globalThis.PointerEvent) => {
      const start = panelResizeStart.current;
      if (!start) return;
      setPanelWidths(resizeToolPanelWidths(start.widths, start.index, event.clientX - start.pointerX, start.containerWidth));
    };
    const stopPanelResizing = () => {
      panelResizeStart.current = null;
      setPanelResizing(false);
    };
    window.addEventListener("pointermove", handlePanelPointerMove);
    window.addEventListener("pointerup", stopPanelResizing, { once: true });
    return () => {
      window.removeEventListener("pointermove", handlePanelPointerMove);
      window.removeEventListener("pointerup", stopPanelResizing);
    };
  }, [panelResizing]);

  useEffect(() => {
    if (!activeTool) return;
    const activeTab = tabStripRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.parentElement;
    activeTab?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [activeTool, openTools]);

  const openTool = (tool: ToolDockTool) => {
    onToolMenuOpenChange(false);
    onOpenTool(tool);
  };

  const clearTabDrag = () => {
    draggedTool.current = null;
    lastDragOver.current = null;
    setDraggingTool(null);
    setDragOverTool(null);
  };
  const beginTabDrag = (tool: ToolDockTool, event: DragEvent<HTMLDivElement>) => {
    draggedTool.current = tool;
    lastDragOver.current = null;
    setDraggingTool(tool);
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", tool);
    setDragOverTool(null);
  };
  const dragTabOver = (tool: ToolDockTool, event: DragEvent<HTMLDivElement>) => {
    if (!draggedTool.current || draggedTool.current === tool) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    const position: ToolDockTabDropPosition = openTools.indexOf(draggedTool.current) < openTools.indexOf(tool) ? "after" : "before";
    if (lastDragOver.current?.tool !== tool || lastDragOver.current.position !== position) {
      onReorderTools(draggedTool.current, tool, position);
      lastDragOver.current = { tool, position };
    }
    setDragOverTool(tool);
  };
  const dropTab = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    clearTabDrag();
  };
  const beginResize = (event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    resizeStart.current = { pointerX: event.clientX, width };
    setResizing(true);
  };
  const beginPanelResize = (index: number, event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const containerWidth = panelStripRef.current?.getBoundingClientRect().width ?? 0;
    const currentWidths = panelWidths.length === openTools.length ? panelWidths : equalToolPanelWidths(openTools.length);
    panelResizeStart.current = { index, pointerX: event.clientX, widths: currentWidths, containerWidth: Math.max(1, containerWidth) };
    setPanelResizing(true);
  };
  const resizePanelWithKeyboard = (index: number, event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const containerWidth = panelStripRef.current?.getBoundingClientRect().width ?? 0;
    const currentWidths = panelWidths.length === openTools.length ? panelWidths : equalToolPanelWidths(openTools.length);
    setPanelWidths(resizeToolPanelWidths(currentWidths, index, event.key === "ArrowRight" ? 24 : -24, Math.max(1, containerWidth)));
  };
  const resizeWithKeyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const delta = event.key === "ArrowLeft" ? 24 : -24;
    setWidth((current) => Math.min(maxWidth, Math.max(MIN_DOCK_WIDTH, current + delta)));
  };
  const dockStyle = { "--tool-dock-width": `${width}px` } as CSSProperties;
  const currentPanelWidths = panelWidths.length === openTools.length ? panelWidths : equalToolPanelWidths(openTools.length);
  const panelGridTemplate = currentPanelWidths.flatMap((share, index) => [
    `minmax(0, ${share}fr)`,
    ...(index < currentPanelWidths.length - 1 ? [`${TOOL_PANEL_RESIZER_WIDTH}px`] : []),
  ]).join(" ");
  const showHome = openTools.length === 0;

  return <aside className={["tool-dock", open && "open", expanded && "expanded", resizing && "resizing", panelResizing && "resizing-panels"].filter(Boolean).join(" ")} aria-label="工具侧栏" style={dockStyle}>
    <div className="tool-dock-surface" hidden={!open} aria-hidden={!open}>
      {!expanded && <div className="tool-dock-resize-handle" role="separator" aria-label="调整工具侧栏宽度" aria-orientation="vertical" aria-valuemin={MIN_DOCK_WIDTH} aria-valuemax={maxWidth} aria-valuenow={Math.round(width)} tabIndex={0} onPointerDown={beginResize} onKeyDown={resizeWithKeyboard} />}
      {openTools.length > 0 && <header ref={tabsHeaderRef} className="tool-dock-tabs" role="tablist" aria-label="已打开的工具">
        <div ref={tabStripRef} className="tool-dock-tab-strip">
          {openTools.map((tool, index) => {
            const item = tools.find((candidate) => candidate.id === tool)!;
            const Icon = item.icon;
            const selected = tool === activeTool;
            return <div key={tool} className={["tool-dock-tab", selected && "active", draggingTool === tool && "is-dragging", dragOverTool === tool && "is-drag-over"].filter(Boolean).join(" ")} draggable onDragStart={(event) => beginTabDrag(tool, event)} onDragOver={(event) => dragTabOver(tool, event)} onDrop={dropTab} onDragEnd={clearTabDrag}>
              <button type="button" role="tab" aria-selected={selected} aria-posinset={index + 1} aria-setsize={openTools.length} onClick={() => onActiveToolChange(tool)}><Icon size={15} /><span>{item.label}</span></button>
              <button type="button" aria-label={"关闭" + item.label} onClick={() => onCloseTool(tool)}><X size={14} /></button>
            </div>;
          })}
        </div>
        <div className="tool-dock-add-control">
          <button className="tool-dock-add-tab" type="button" aria-label="显示工具列表" aria-expanded={toolMenuOpen} aria-haspopup="menu" onClick={() => onToolMenuOpenChange(!toolMenuOpen)}><Plus size={16} /></button>
          {toolMenuOpen && <ToolPicker onOpenTool={openTool} />}
        </div>
      </header>}
      {showHome ? <nav className="tool-dock-home" aria-label="工具列表">
        {tools.map((item) => {
          const Icon = item.icon;
          return <button key={item.id} type="button" aria-label={item.buttonLabel} onClick={() => openTool(item.id)}>
            <span><Icon size={18} /></span>
            <strong>{item.label}</strong>
            <ToolDockDecoration />
          </button>;
        })}
      </nav> : <div ref={panelStripRef} className="tool-dock-panels" style={{ "--tool-dock-panel-count": Math.max(1, openTools.length), gridTemplateColumns: panelGridTemplate } as CSSProperties}>
        {openTools.map((tool, index) => {
          const item = tools.find((candidate) => candidate.id === tool)!;
          const panelShare = currentPanelWidths[index] ?? 0;
          return <Fragment key={tool}>
            <div className="tool-dock-panel" data-active={tool === activeTool ? "true" : "false"}>
              {tool === "files" ? <FilesPanel userId={filesUserId} workspaceId={filesWorkspaceId} /> : learningPanel}
            </div>
            {index < openTools.length - 1 && <div className="tool-dock-panel-resizer" role="separator" aria-label={`调整${item.label}与${tools.find((candidate) => candidate.id === openTools[index + 1])?.label ?? "下个页面"}面板宽度`} aria-orientation="vertical" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(panelShare)} tabIndex={0} onPointerDown={(event) => beginPanelResize(index, event)} onKeyDown={(event) => resizePanelWithKeyboard(index, event)}><i /></div>}
          </Fragment>;
        })}
      </div>}
    </div>
  </aside>;
}
