import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

const stream = vi.hoisted(() => {
  let onEvent: ((event: Record<string, unknown>) => void) | undefined;
  let lastRequestId = "";
  let lastModelProfile = "";
  let lastLearningMode = "";
  const listTurns = vi.fn().mockResolvedValue({ items: [] });
  const uploadAttachment = vi.fn(async (sessionId: string, file: File) => ({
    file_name: "safe-image.png",
    url: `/api/v1/uploads/${sessionId}/safe-image.png`,
    media_type: file.type,
    size_bytes: file.size,
    width: 120,
    height: 80,
    sha256: "a".repeat(64),
  }));
  const updateSettings = vi.fn(async (patch: Record<string, unknown>) => ({ settings: {
    locale: "zh-CN", theme: "system",content_font_size: "medium", reduce_motion: false, show_reasoning: false,
    stream_render_interval_ms: 30, model_profile: "deepseek", ...patch,
  } }));
  return {
    lastRequestId: () => lastRequestId,
    lastModelProfile: () => lastModelProfile,
    lastLearningMode: () => lastLearningMode,
    listTurns,
    uploadAttachment,
    updateSettings,
    emit(event: Record<string, unknown>) { onEvent?.(event); },
    StudentSocket: class {
      constructor(event: (value: Record<string, unknown>) => void, private readonly onStatus: (status: "connected") => void) { onEvent = event; }
      connect() { this.onStatus("connected"); }
      close() {}
      setSession() {}
      sendChat(_sessionId: string, _content: string, requestId: string, learningContext?: { mode?: string }, modelProfile?: string) {
        lastRequestId = requestId;
        lastModelProfile = modelProfile ?? "";
        lastLearningMode = learningContext?.mode ?? "";
      }
      resume() {}
      cancel() {}
    },
  };
});

vi.mock("@/platform/realtime/client", () => ({ StudentSocket: stream.StudentSocket }));
vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: vi.fn().mockResolvedValue({}),
  uploadAttachment: stream.uploadAttachment,
  api: {
    uploadLearningDocument: vi.fn(),
    listLearningDocuments: vi.fn().mockResolvedValue({ items: [] }),
    previewLearningMarkdown: vi.fn().mockResolvedValue("跨会话笔记"),
    listSessions: vi.fn().mockResolvedValue({ items: [] }),
    getSettings: vi.fn().mockResolvedValue({
      preferences: { settings: {} },
      runtime: {
        default_model_profile: "deepseek",
        model_profiles: {
          deepseek: { label: "DeepSeek", provider: "deepseek", available: true },
          qwen: { label: "Qwen", provider: "dashscope", available: true },
        },
      },
    }),
    getLearningCatalog: vi.fn().mockResolvedValue({ catalog: { topics: [] } }),
    createSession: vi.fn().mockResolvedValue({ session_id: "session_1", user_id: "user", workspace_id: "default", channel: "web" }),
    listTurns: stream.listTurns,
    getConversationSummary: vi.fn().mockResolvedValue({ summary: null, version: 0 }),
    deleteSession: vi.fn(), updateSettings: stream.updateSettings,
  },
}));

import { App } from "./App";
import { api } from "@/platform/http/api";

const event = (type: string, payload: Record<string, unknown> = {}, timestamp = "2026-07-19T00:00:00Z") => ({ v: "1", type, timestamp, session_id: "session_1", turn_id: "turn_1", payload });

async function openFirstTool(buttonLabel: string) {
  // Some tools first allocate a conversation when opened from an empty chat.
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: buttonLabel })); });
}

describe("student stream rendering", () => {
  it("shows only the saved summary for the selected conversation", async () => {
    const sessions = ["A", "B"].map((id) => ({
      session_id: id, user_id: "user", workspace_id: "default", channel: "web", title: "摘要会话 " + id,
    }));
    vi.mocked(api.listSessions).mockResolvedValueOnce({ items: sessions });
    vi.mocked(api.getConversationSummary).mockImplementation(async (id) =>
      id === "A" ? { summary: "已压缩的会话甲摘要", version: 1 } : { summary: null, version: 0 });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "摘要会话 A" }));
    fireEvent.click(screen.getByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开学习记录工具");
    expect(await screen.findByText("已压缩的会话甲摘要")).toBeVisible();
    vi.mocked(api.getConversationSummary).mockImplementation(async (id) =>
      id === "A" ? { summary: "异步提交的新摘要", version: 2 } : { summary: null, version: 0 });
    expect(await screen.findByText("异步提交的新摘要", {}, { timeout: 7000 })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "摘要会话 B" }));
    if (!screen.queryByText("对话摘要")) {
      await openFirstTool("打开学习记录工具");
    }
    expect(await screen.findByText("无")).toBeVisible();
    expect(screen.queryByText("已压缩的会话甲摘要")).not.toBeInTheDocument();
    expect(screen.queryByText("异步提交的新摘要")).not.toBeInTheDocument();
    vi.mocked(api.getConversationSummary).mockResolvedValue({ summary: null, version: 0 });
  });
  it("shares imported files across chats", async () => {
    const sessions = ["A", "B"].map((id) => ({
      session_id: id, user_id: "user", workspace_id: "default", channel: "web", title: "学习对话 " + id,
    }));
    vi.mocked(api.listSessions).mockResolvedValueOnce({ items: sessions });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "学习对话 B" }));
    fireEvent.click(screen.getByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");
    expect(screen.getByText("学习文档导入")).toBeVisible();
    const note = new File(["跨会话笔记"], "在 B 导入的笔记.md", { type: "text/markdown" });
    const stored = { id: "note-id", name: note.name, format: "markdown" as const, status: "stored" as const,
      bytes: note.size, created_at: new Date().toISOString() };
    vi.mocked(api.uploadLearningDocument).mockResolvedValueOnce(stored);
    fireEvent.change(document.querySelector(".files-panel input[type=file]")!, { target: { files: [note] } });
    expect(await screen.findByRole("button", { name: "预览 在 B 导入的笔记.md" })).toBeVisible();
    vi.mocked(api.listLearningDocuments).mockResolvedValue({ items: [stored] });
    fireEvent.click(screen.getByRole("button", { name: "学习对话 A" }));
    expect(screen.getByRole("tab", { name: "文件" })).toBeVisible();
    expect(await screen.findByRole("button", { name: "预览 在 B 导入的笔记.md" })).toBeVisible();
    vi.mocked(api.listLearningDocuments).mockResolvedValue({ items: [] });
  });

  it("opens the file importer without creating a conversation", async () => {
    vi.mocked(api.createSession).mockClear();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");

    expect(screen.getByText("学习文档导入")).toBeVisible();
    expect(api.createSession).not.toHaveBeenCalled();
  });

  it("uses a tools dock and keeps theme mode in the fixed header actions", async () => {
    render(<App />);

    const themeToggle = await screen.findByRole("button", { name: "切换主题" });
    expect(themeToggle.closest(".thread-header-actions")).toBeVisible();
    expect(document.querySelector(".student-app-shell")).toHaveClass("sidebar-is-expanded");
    expect(screen.queryByAltText("学校校徽")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "打开工具侧栏" }));
    expect(screen.getByRole("button", { name: "打开学习记录工具" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "显示工具列表" })).not.toBeInTheDocument();

    await openFirstTool("打开学习记录工具");
    expect(screen.getByRole("tab", { name: "学习记录" })).toBeVisible();
    expect(document.querySelector(".tool-dock .learning-panel")).toBeInTheDocument();
  });

  it("uses decorative tool marks instead of shortcut labels on the dock home", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));

    const home = document.querySelector(".tool-dock-home");
    expect(home).toBeInTheDocument();
    expect(home?.querySelectorAll("kbd")).toHaveLength(0);
    expect(home?.querySelectorAll('[data-testid="tool-dock-decoration"]')).toHaveLength(2);
    expect([...home?.querySelectorAll<HTMLElement>('[data-testid="tool-dock-decoration"]') ?? []].every((mark) => mark.textContent === "·")).toBe(true);
    expect(home).not.toHaveTextContent("Ctrl+Alt");
  });

  it("does not reserve global keyboard shortcuts for dock tools", async () => {
    render(<App />);

    fireEvent.keyDown(window, { key: "f", ctrlKey: true, altKey: true });

    expect(screen.queryByRole("tab", { name: "文件" })).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "打开工具侧栏" })).toBeInTheDocument();
  });

  it("uses the selected guided mode on the next chat send", async () => {
    render(<App />);
    fireEvent.keyDown(await screen.findByRole("button", { name: "选择模式" }), { key: "Enter" });
    fireEvent.click(screen.getByRole("menuitemradio", { name: "引导模式" }));

    const input = screen.getByRole("textbox", { name: "学习问题" });
    fireEvent.change(input, { target: { value: "我该怎么理解注意力机制？" } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(stream.lastLearningMode()).toBe("socratic"));
    expect(stream.lastModelProfile()).toBe("deepseek");
  });

  it("creates the deferred session when the first action is an image paste", async () => {
    stream.listTurns.mockClear();
    stream.uploadAttachment.mockClear();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: vi.fn(() => "blob:first-image-preview"),
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: vi.fn(),
    });
    render(<App />);
    const uploadButton = await screen.findByRole("button", { name: "上传附件" });
    const file = new File(["image"], "first-image.png", { type: "image/png" });
    const paste = new Event("paste", { bubbles: true, cancelable: true });
    Object.defineProperty(paste, "clipboardData", {
      value: {
        items: [{ kind: "file", type: file.type, getAsFile: () => file }],
        files: [file],
      },
    });

    await waitFor(() => expect(uploadButton).toBeEnabled());
    fireEvent(screen.getByRole("textbox", { name: "学习问题" }), paste);

    expect(paste.defaultPrevented).toBe(true);
    await waitFor(() => expect(stream.uploadAttachment).toHaveBeenCalledWith("session_1", file));
    expect(screen.getByRole("img", { name: "first-image.png" })).toBeVisible();
    expect(stream.listTurns).not.toHaveBeenCalled();
  });

  it("keeps every available tool as a closable tab in the right workbench dock", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");
    expect(screen.getByRole("tab", { name: "文件" })).toBeVisible();

    for (const tool of ["打开学习记录工具"]) {
      fireEvent.click(screen.getByRole("button", { name: "显示工具列表" }));
      await act(async () => { fireEvent.click(screen.getByRole("menuitem", { name: tool })); });
    }

    expect(screen.getByRole("tab", { name: "文件" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "学习记录" })).toBeVisible();
    expect(screen.queryByRole("tab", { name: "知识教材" })).not.toBeInTheDocument();
    const panels = [...document.querySelectorAll<HTMLElement>(".tool-dock-panel")];
    expect(panels).toHaveLength(2);
    expect(panels.every((panel) => !panel.hasAttribute("hidden"))).toBe(true);
    expect(document.querySelector(".tool-dock-panels")?.getAttribute("style")).toContain("--tool-dock-panel-count: 2");
    const panelSeparators = screen.getAllByRole("separator").filter((separator) => separator.getAttribute("aria-orientation") === "vertical" && separator.getAttribute("aria-label") !== "调整工具侧栏宽度");
    expect(panelSeparators).toHaveLength(1);
  });

  it("reorders open tool tabs by dragging them horizontally", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");
    for (const tool of ["打开学习记录工具"]) {
      fireEvent.click(screen.getByRole("button", { name: "显示工具列表" }));
      await act(async () => { fireEvent.click(screen.getByRole("menuitem", { name: tool })); });
    }

    const order = () => [...document.querySelectorAll<HTMLElement>(".tool-dock-tab")].map((tab) => tab.querySelector('[role="tab"]')?.textContent?.trim());
    const draggedTab = screen.getByRole("tab", { name: "学习记录" }).closest(".tool-dock-tab") as HTMLElement;
    const targetTab = screen.getByRole("tab", { name: "文件" }).closest(".tool-dock-tab") as HTMLElement;
    const dataTransfer = { dropEffect: "move", effectAllowed: "move", setData: vi.fn(), getData: vi.fn() };

    expect(order()).toEqual(["文件", "学习记录"]);
    fireEvent.dragStart(draggedTab, { dataTransfer });
    fireEvent.dragOver(targetTab, { dataTransfer });
    expect(order()).toEqual(["学习记录", "文件"]);
    fireEvent.drop(targetTab, { dataTransfer });
    fireEvent.dragEnd(draggedTab, { dataTransfer });

    expect(order()).toEqual(["学习记录", "文件"]);

    const rightDraggedTab = screen.getByRole("tab", { name: "学习记录" }).closest(".tool-dock-tab") as HTMLElement;
    const rightTargetTab = screen.getByRole("tab", { name: "文件" }).closest(".tool-dock-tab") as HTMLElement;
    vi.spyOn(rightTargetTab, "getBoundingClientRect").mockReturnValue({ width: 100, height: 32, top: 0, right: 200, bottom: 32, left: 100, x: 100, y: 0, toJSON: () => ({}) });
    fireEvent.dragStart(rightDraggedTab, { dataTransfer });
    fireEvent.dragOver(rightTargetTab, { dataTransfer, clientX: 190 });
    expect(order()).toEqual(["文件", "学习记录"]);
    fireEvent.drop(rightTargetTab, { dataTransfer, clientX: 190 });
    fireEvent.dragEnd(rightDraggedTab, { dataTransfer });
  });

  it("keeps the docked layout when opening a second tool page", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开学习记录工具");
    fireEvent.click(screen.getByRole("button", { name: "显示工具列表" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "打开文件工具" }));

    expect(screen.getByRole("button", { name: "展开工具面板" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "还原工具面板" })).not.toBeInTheDocument();
    const panelSeparator = await screen.findByRole("separator", { name: "调整学习记录与文件面板宽度" });
    fireEvent.pointerDown(panelSeparator, { clientX: 500 });
    fireEvent.pointerMove(window, { clientX: 560 });
    fireEvent.pointerUp(window);
    expect(Number(panelSeparator.getAttribute("aria-valuenow"))).toBeGreaterThan(50);

    fireEvent.click(screen.getByRole("button", { name: "关闭工具侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: "打开工具侧栏" }));
    expect(screen.getByRole("button", { name: "展开工具面板" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "还原工具面板" })).not.toBeInTheDocument();
  });

  it("opens the tool picker from the plus trigger and closes it with the dock", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");
    fireEvent.click(screen.getByRole("button", { name: "显示工具列表" }));

    const menu = screen.getByRole("menu", { name: "工具列表" });
    expect(menu).toBeVisible();
    expect(document.querySelector(".tool-dock-tab-strip")).toBeInTheDocument();
    expect(menu.closest(".tool-dock-tab-strip")).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "打开浏览器工具" })).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "打开终端工具" })).not.toBeInTheDocument();
    expect(menu.querySelectorAll("kbd")).toHaveLength(0);
    expect(menu.querySelectorAll('[data-testid="tool-dock-decoration"]')).toHaveLength(2);
    expect([...menu.querySelectorAll<HTMLElement>('[data-testid="tool-dock-decoration"]')].every((mark) => mark.textContent === "·")).toBe(true);
    expect(menu).not.toHaveTextContent("Ctrl+Alt+F");
    expect(screen.queryByRole("menuitem", { name: "打开白板工具" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "文件" })).toBeVisible();
    expect(screen.getByRole("button", { name: "显示工具列表" }).parentElement).toContainElement(menu);

    fireEvent.click(screen.getByRole("button", { name: "关闭工具侧栏" }));
    expect(screen.queryByRole("menu", { name: "工具列表" })).not.toBeInTheDocument();
  });

  it("closes the tool picker when clicking outside the tab row", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");
    fireEvent.click(screen.getByRole("button", { name: "显示工具列表" }));
    expect(screen.getByRole("menu", { name: "工具列表" })).toBeVisible();

    fireEvent.pointerDown(document.body);

    expect(screen.queryByRole("menu", { name: "工具列表" })).not.toBeInTheDocument();
  });

  it("exposes a wide draggable dock separator and a full workbench mode", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    await openFirstTool("打开文件工具");

    const separator = screen.getByRole("separator", { name: "调整工具侧栏宽度" });
    expect(separator).toHaveAttribute("aria-valuenow", "420");
    const maxWidth = Number(separator.getAttribute("aria-valuemax"));
    expect(maxWidth).toBe(window.innerWidth - 320);
    fireEvent.pointerDown(separator, { clientX: 480 });
    fireEvent.pointerMove(window, { clientX: 180 });
    fireEvent.pointerUp(window);
    expect(Number(separator.getAttribute("aria-valuenow"))).toBe(maxWidth);

    fireEvent.click(screen.getByRole("button", { name: "展开工具面板" }));
    expect(document.querySelector(".app-shell")).toHaveClass("tool-dock-expanded");
    expect(screen.getByRole("button", { name: "还原工具面板" })).toBeVisible();
  });

  it("shows a teaching configuration error returned by the Gateway", async () => {
    render(<App />);
    const input = await screen.findByRole("textbox", { name: "学习问题" });
    fireEvent.change(input, { target: { value: "开始练习" } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));

    act(() => stream.emit({ ...event("command.error", { code: "teaching_configuration_error", message: "该主题尚未配置练习蓝图。" }), request_id: stream.lastRequestId() }));

    expect(await screen.findByRole("alert")).toHaveTextContent("该主题尚未配置练习蓝图。");
  });

  it("keeps the chat page mounted through real tool, worker and text stream events", async () => {
    render(<App />);
    expect(await screen.findByRole("button", { name: "选择模式" })).toBeVisible();
    const input = await screen.findByRole("textbox", { name: "学习问题" });
    fireEvent.change(input, { target: { value: "解释 Attention" } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(screen.getAllByText("解释 Attention").some((node) => node.classList.contains("user-message"))).toBe(true));

    act(() => {
      stream.emit(event("command.ack", { accepted: true }));
      stream.emit(event("chat.started"));
      stream.emit(event("tool.started", { name: "search" }, "2026-07-19T00:00:01Z"));
      stream.emit(event("tool.progress", { name: "search", detail: "query" }, "2026-07-19T00:00:02Z"));
      stream.emit(event("worker.progress", { status: "running" }));
      stream.emit(event("chat.delta", { delta: "Attention 会计算相关性。" }));
      stream.emit(event("tool.completed", { name: "search" }, "2026-07-19T00:00:03Z"));
      stream.emit(event("worker.completed", { status: "completed" }));
      stream.emit(event("chat.completed", { content: "Attention 会计算相关性。" }, "2026-07-19T00:00:05Z"));
    });

    expect((await screen.findAllByText("Attention 会计算相关性。")).length).toBeGreaterThan(0);
    const activityTrigger = screen.getByRole("button", { name: /已处理 5s/ });
    expect(activityTrigger).toBeVisible();
    fireEvent.click(activityTrigger);
    expect(await screen.findByText("工具调用完成")).toBeVisible();
    expect(screen.getByText("search")).toBeVisible();
    expect(screen.queryByText("页面未能正常显示")).not.toBeInTheDocument();
  });

  it("renders each text delta before the terminal event arrives", async () => {
    render(<App />);
    const input = await screen.findByRole("textbox", { name: "学习问题" });
    fireEvent.change(input, { target: { value: "逐段输出" } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(screen.getAllByText("逐段输出").some((node) => node.classList.contains("user-message"))).toBe(true));

    act(() => {
      stream.emit(event("command.ack", { accepted: true }));
      stream.emit(event("chat.started"));
      stream.emit(event("chat.delta", { delta: "第一段" }));
    });
    expect(await screen.findByText("第一段")).toBeVisible();
    expect(screen.queryByText("第二段")).not.toBeInTheDocument();

    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 40));
    });
    act(() => stream.emit(event("chat.delta", { delta: "第二段" })));
    expect(await screen.findByText("第一段第二段")).toBeVisible();
    expect(screen.queryByText("已复制")).not.toBeInTheDocument();

    act(() => stream.emit(event("chat.completed", { content: "第一段第二段" })));
    expect(await screen.findByText("第一段第二段")).toBeVisible();
  });
});
