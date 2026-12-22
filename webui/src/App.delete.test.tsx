import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({
  listSessions: vi.fn().mockResolvedValue({ items: [{ session_id: "session_1", user_id: "student", workspace_id: "default", channel: "web" }] }),
  getSettings: vi.fn().mockResolvedValue({ preferences: { settings: {} }, runtime: { default_model_profile: "deepseek", model_profiles: {} } }),
  getLearningCatalog: vi.fn().mockResolvedValue({ catalog: { topics: [] } }),
  listTurns: vi.fn().mockResolvedValue({ items: [] }),
  deleteSession: vi.fn().mockResolvedValue(undefined),
  listLearningDocuments: vi.fn().mockResolvedValue({ items: [] }),
}));

vi.mock("@/platform/realtime/client", () => ({ StudentSocket: class { connect() {} close() {} setSession() {} sendChat() {} resume() {} cancel() {} } }));
vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: vi.fn().mockResolvedValue({}),
  api,
}));

import { App } from "./App";

describe("student deletion", () => {
  it("deletes the chat only after confirmation and preserves shared imported files", async () => {
    const key = "nlp-agent.imported-files.v1:guest:default";
    localStorage.setItem(key, JSON.stringify([{
      id: "probe", name: "学习笔记.txt", content: "笔记内容", importedAt: 1, bytes: 12, language: "text",
    }]));
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "打开工具侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: "打开文件工具" }));
    fireEvent.click(await screen.findByRole("button", { name: "打开侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: "新的学习对话" }));
    fireEvent.click(await screen.findByRole("button", { name: "删除" }));

    expect(screen.getByRole("alertdialog", { name: "删除“新的学习对话”对话？" })).toBeVisible();
    expect(api.deleteSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
    await waitFor(() => expect(api.deleteSession).toHaveBeenCalledWith("session_1"));
    expect(await screen.findByRole("button", { name: "预览 学习笔记.txt" })).toBeVisible();
    localStorage.removeItem(key);
  });
});
