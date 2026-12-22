import { fireEvent, render, screen } from "@testing-library/react";

import { LearningModePicker } from "./LearningModePicker";

describe("LearningModePicker", () => {
  it("offers only explanation and guided modes", () => {
    render(<LearningModePicker value="explain" onChange={vi.fn()} />);

    fireEvent.pointerDown(screen.getByRole("button", { name: "选择模式" }), { button: 0, ctrlKey: false });

    expect(screen.getAllByRole("menuitemradio").map((option) => option.textContent)).toEqual(["讲解模式", "引导模式"]);
    expect(screen.getByRole("menuitemradio", { name: "讲解模式" })).toHaveAttribute("aria-checked", "true");
  });

  it("reports the selected mode and closes the menu", () => {
    const onChange = vi.fn();
    const { rerender } = render(<LearningModePicker value="explain" onChange={onChange} />);

    fireEvent.keyDown(screen.getByRole("button", { name: "选择模式" }), { key: "Enter" });
    fireEvent.click(screen.getByRole("menuitemradio", { name: "引导模式" }));

    expect(onChange).toHaveBeenCalledWith("socratic");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    rerender(<LearningModePicker value="socratic" onChange={onChange} />);
    expect(screen.getByRole("button", { name: "选择模式" })).toHaveTextContent("引导模式");
  });
});
