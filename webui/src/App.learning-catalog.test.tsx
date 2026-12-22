import { act, render, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({
  listSessions: vi.fn().mockResolvedValue({ items: [] }),
  getSettings: vi.fn().mockResolvedValue({ preferences: { settings: {} }, runtime: { default_model_profile: "deepseek", model_profiles: {} } }),
  getLearningCatalog: vi.fn(),
}));

vi.mock("@/platform/realtime/client", () => ({ StudentSocket: class { connect() {} close() {} setSession() {} sendChat() {} resume() {} cancel() {} } }));
vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: vi.fn().mockResolvedValue({}),
  api,
}));

import { App } from "./App";
import { loadLearningPreferences } from "@/platform/storage/learning-preferences";

describe("student learning catalogue refresh", () => {
  it("clears a selected topic when a foreground refresh shows it is no longer available", async () => {
    localStorage.setItem("nlp-agent.learning-preferences.v1", JSON.stringify({
      version: 2,
      context: { topic_id: "transformer", topic_name: "Transformer", level: "beginner", mode: "explain" },
      sessions: {}, categories: [],
    }));
    api.getLearningCatalog.mockResolvedValue({ catalog: { topics: [{ id: "transformer", name: "Transformer", description: "", status: "enabled", knowledge_points: [] }] } });

    render(<App />);
    await waitFor(() => expect(api.getLearningCatalog).toHaveBeenCalled());
    expect(loadLearningPreferences().context.topic_id).toBe("transformer");

    api.getLearningCatalog.mockResolvedValue({ catalog: { topics: [] } });
    act(() => window.dispatchEvent(new Event("focus")));

    await waitFor(() => expect(loadLearningPreferences().context.topic_id).toBeNull());
  });
});
