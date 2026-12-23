import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { api, ensureAuth } from "@/platform/http/api";
import type { AuthSession } from "@/shared/types";

import { AuthProvider } from "@/platform/auth/AuthContext";
import { LoginPage } from "./LoginPage";

vi.mock("@/platform/http/api", () => ({
  AUTH_EXPIRED_EVENT: "nova:auth-expired",
  ensureAuth: vi.fn(),
  api: {
    login: vi.fn(),
    register: vi.fn(),
  },
}));

const session: AuthSession = {
  user_id: "new-user",
  workspace_ids: ["personal-workspace"],
  roles: ["guest"],
  csrf_token: "csrf-1",
  expires_at: 1_900_000_000,
};

describe("LoginPage", () => {
  beforeEach(() => {
    vi.mocked(ensureAuth).mockRejectedValue(new Error("HTTP 401"));
    vi.mocked(api.login).mockReset();
  });

  it("logs in with the database account and returns to the protected destination", async () => {
    vi.mocked(api.login).mockResolvedValue(session);

    render(
      <MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/developer/users" } }]}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/developer/users" element={<p>用户管理页</p>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText("学生 ID"), { target: { value: "new-user" } });
    fireEvent.change(screen.getByLabelText("密码"), { target: { value: "password" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "我已阅读并同意用户协议和隐私政策" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "登录" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "登录" }));

    await waitFor(() => expect(screen.getByText("用户管理页")).toBeVisible());
    expect(api.login).toHaveBeenCalledWith("new-user", "password");
  });

  it("opens legal documents in an in-page modal before login", async () => {
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <AuthProvider><LoginPage /></AuthProvider>
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole("button", { name: "《用户协议》" }));
    expect(screen.getByRole("dialog", { name: "用户协议" })).toBeVisible();
    expect(screen.getByText(/账号与安全/)).toBeVisible();
    expect(screen.queryByRole("heading", { name: "MathNova" })).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "我已阅读" }));
    expect(screen.queryByRole("dialog", { name: "用户协议" })).not.toBeInTheDocument();
  });

  it("does not show a second login form when the session is already valid", async () => {
    vi.mocked(ensureAuth).mockResolvedValue(session);

    render(
      <MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/developer/users" } }] }>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/developer/users" element={<p>用户管理页</p>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    await waitFor(() => expect(screen.getByText("用户管理页")).toBeVisible());
    expect(screen.queryByRole("heading", { name: "MathNova" })).not.toBeInTheDocument();
  });

  it("registers with an ID and returns to login", async () => {
    render(<MemoryRouter><AuthProvider><LoginPage /></AuthProvider></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "立即注册" }));
    fireEvent.change(screen.getByLabelText("学生 ID"), { target: { value: "Student001" } });
    fireEvent.change(screen.getByLabelText("密码"), { target: { value: "Example123" } });
    fireEvent.change(screen.getByLabelText("确认密码"), { target: { value: "Example123" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "注册" }));
    await waitFor(() => expect(api.register).toHaveBeenCalledWith({
      username: "Student001", password: "Example123", display_name: undefined,
    }));
    expect(await screen.findByRole("button", { name: "立即注册" })).toBeVisible();
  });
});
