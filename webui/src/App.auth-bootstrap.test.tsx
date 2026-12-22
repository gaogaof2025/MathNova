import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

const harness = vi.hoisted(() => {
  let authenticated = false;
  let releaseAuth!: () => void;
  const authGate = new Promise<void>((resolve) => { releaseAuth = resolve; });
  return {
    authenticate: async () => { await authGate; authenticated = true; return {}; },
    releaseAuth,
    getLearningCatalog: vi.fn(async () => {
      if (!authenticated) throw new Error("HTTP 401");
      return {
        catalog: {
          workspace_id: "default",
          topics: [{ id: "transformer", name: "Transformer", description: "学习自注意力机制", status: "enabled", knowledge_points: [{ id: "attention", name: "自注意力机制", status: "enabled", sort_order: 1 }] }],
          exercise_blueprints: [],
          review_blueprints: [],
          guided_blueprints: [],
        },
      };
    }),
  };
});

vi.mock("@/platform/realtime/client", () => ({ StudentSocket: class { connect() {} close() {} setSession() {} sendChat() {} resume() {} cancel() {} } }));
vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: harness.authenticate,
  api: {
    listSessions: vi.fn().mockResolvedValue({ items: [] }),
    createSession: vi.fn().mockResolvedValue({ session_id: "catalog-session", user_id: "user", workspace_id: "default", channel: "web" }),
    getSettings: vi.fn().mockResolvedValue({ preferences: { settings: {} }, runtime: { default_model_profile: "deepseek", model_profiles: {} } }),
    getLearningCatalog: harness.getLearningCatalog,
  },
}));

import { App } from "./App";
import { saveLearningPreferences } from "@/platform/storage/learning-preferences";

describe("student authentication bootstrap", () => {
  it("loads the learning catalogue after authentication completes", async () => {
    saveLearningPreferences({
      version: 2, sessions: {}, categories: [],
      context: { topic_id: "transformer", topic_name: "Transformer", level: "beginner", mode: "explain" },
    });
    render(<App />);
    await act(async () => { await new Promise((resolve) => window.setTimeout(resolve, 20)); });
    expect(harness.getLearningCatalog).not.toHaveBeenCalled();
    await act(async () => { harness.releaseAuth(); });

    await screen.findByText("MathNova");
    await waitFor(() => expect(harness.getLearningCatalog).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole("button", { name: "打开工具侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: "打开学习记录工具" }));
    expect(await screen.findByRole("button", { name: "标记为待复习：自注意力机制" })).toBeVisible();
  });
});
