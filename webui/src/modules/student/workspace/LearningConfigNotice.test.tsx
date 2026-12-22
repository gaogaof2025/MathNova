import { fireEvent, render, screen } from "@testing-library/react";

import { LearningConfigNotice } from "./LearningConfigNotice";

describe("LearningConfigNotice", () => {
  it("does not offer a teacher navigation action for a generic turn error", () => {
    render(<LearningConfigNotice
      requestError={{ code: "turn_conflict", message: "3cee3f82-03fd-4c58-b523-370d21c175c4" }}
      onClose={vi.fn()}
    />);

    expect(screen.getByRole("alert")).toHaveTextContent("请求未完成");
    expect(screen.getByRole("alert")).toHaveTextContent("上一条请求仍在处理中");
    expect(screen.getByRole("alert")).not.toHaveTextContent("3cee3f82-03fd-4c58-b523-370d21c175c4");
    expect(screen.queryByRole("button", { name: "去配置" })).not.toBeInTheDocument();
  });

  it("shows a dismissible teaching configuration error", () => {
    const onClose = vi.fn();
    render(<LearningConfigNotice
      requestError={{ code: "teaching_configuration_error", message: "该主题尚未配置复习蓝图。" }}
      onClose={onClose}
    />);

    expect(screen.getByRole("alert")).toHaveTextContent("该主题尚未配置复习蓝图。");
    fireEvent.click(screen.getByRole("button", { name: "关闭提示" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("uses the safety notice heading and leaves the fixed help text intact", () => {
    const message = "请现在找一位你信任的大人，请对方陪你。";
    render(<LearningConfigNotice requestError={{ code: "emotion_safety_notice", message }} onClose={vi.fn()} />);

    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent("请先找人帮忙");
    expect(notice.querySelector("p")?.textContent).toBe(message);
  });
});
