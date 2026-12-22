import { fireEvent, render, screen, within } from "@testing-library/react";

import type { UserSettings } from "@/shared/types";

import { SettingsDialog } from "./SettingsDialog";

const settings: UserSettings = {
  theme: "system",
  content_font_size: "medium",
  reduce_motion: false,
  locale: "zh-CN",
  show_reasoning: true,
  stream_render_interval_ms: 30,
  model_profile: "deepseek",
  default_workspace_id: "default",
};

const baseProps = { open: true, settings, onClose: vi.fn(), onChange: vi.fn() };

describe("SettingsDialog", () => {
  it("only shows appearance and chat settings, with appearance selected first", () => {
    render(<SettingsDialog {...baseProps} />);

    const tabs = within(screen.getByRole("navigation")).getAllByRole("button");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["外观", "对话与流式"]);
    expect(screen.getByRole("heading", { name: "主题" })).toBeVisible();
  });

  it("updates the answer content font size", () => {
    const onChange = vi.fn();
    render(<SettingsDialog {...baseProps} onChange={onChange} />);

    fireEvent.change(screen.getByRole("combobox", { name: /回答内容字号/ }), { target: { value: "large" } });

    expect(onChange).toHaveBeenCalledWith({ content_font_size: "large" });
  });

  it("updates the reduce motion preference", () => {
    const onChange = vi.fn();
    render(<SettingsDialog {...baseProps} onChange={onChange} />);

    fireEvent.click(screen.getByRole("checkbox", { name: /减少动态效果/ }));

    expect(onChange).toHaveBeenCalledWith({ reduce_motion: true });
  });

  it("updates reasoning and stream rendering in chat settings", () => {
    const onChange = vi.fn();
    render(<SettingsDialog {...baseProps} onChange={onChange} />);

    fireEvent.click(screen.getByRole("button", { name: "对话与流式" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /启用思考过程/ }));
    fireEvent.change(screen.getByRole("combobox", { name: /流式渲染节奏/ }), { target: { value: "80" } });

    expect(onChange).toHaveBeenNthCalledWith(1, { show_reasoning: false });
    expect(onChange).toHaveBeenNthCalledWith(2, { stream_render_interval_ms: 80 });
  });
});
