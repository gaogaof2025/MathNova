import { act, render, screen } from "@testing-library/react";

vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: vi.fn().mockResolvedValue({
    roles: ["developer"],
    workspace_ids: ["default"],
  }),
}));

import { App } from "./App";

describe("application routing", () => {
  it("shows a not-found page for an unknown browser URL", async () => {
    history.pushState({}, "", "/missing-page");

    render(<App />);

    expect(await screen.findByRole("heading", { name: "页面未找到" })).toBeVisible();
    expect(screen.getByRole("link", { name: "返回学生空间" })).toHaveAttribute("href", "/");
  });

  it.each(["/teacher", "/teacher/tutoring/messages", "/tutoring/assignments", "/developer/users/tutoring"])("returns not found for retired page %s", async (path) => {
    history.pushState({}, "", path);

    render(<App />);

    expect(await screen.findByRole("heading", { name: "页面未找到" })).toBeVisible();
  });
  it.each([
  "/developer/missing-page",
])("shows the global expired-login dialog on protected route %s", async (path) => {
  history.pushState({}, "", path);

  render(<App />);

  await screen.findByRole("heading");

  act(() => {
    window.dispatchEvent(new Event("nova:auth-expired"));
  });

  expect(
    await screen.findByText("登录状态已失效，请重新登录后继续使用。"),
  ).toBeVisible();
});
});
