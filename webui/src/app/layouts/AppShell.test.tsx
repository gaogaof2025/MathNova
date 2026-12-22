import { MemoryRouter, Route, Routes } from "react-router-dom";
import { render, screen } from "@testing-library/react";

import { AppShell } from "./AppShell";

vi.mock("@/platform/auth/AuthContext", () => ({
  useAuth: () => ({
    isAuthExpired: false,
    login: async () => undefined,
  }),
}));

describe("AppShell", () => {
  it("renders developer content without the student composer branding", () => {
    render(
      <MemoryRouter initialEntries={["/developer"]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="developer" element={<button type="button">开发者页面</button>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByRole("button", { name: "开发者页面" })).toBeVisible();
    expect(screen.queryByText("打造专属你的AI数学导师")).not.toBeInTheDocument();
  });
});
