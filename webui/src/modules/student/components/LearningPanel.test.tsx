import { fireEvent, render, screen } from "@testing-library/react";

import type { ChatMessage } from "@/shared/types";

import { LearningPanel } from "./LearningPanel";

describe("LearningPanel", () => {
  it("omits goals and progress and keeps unresolved and support conversations out of the Markdown export", async () => {
    const createObjectUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:learning-report");
    const revokeObjectUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    try {
      const createdAt = "2026-12-15T00:00:00Z";
      const messages: ChatMessage[] = [
        { id: "study:user", turnId: "study", role: "user", content: "怎么通分？", createdAt },
        { id: "study:assistant", turnId: "study", role: "assistant", content: "先找公共分母。", status: "completed", createdAt },
        { id: "support:user", turnId: "support", role: "user", content: "陪伴问题标记", learningReportEligible: false, createdAt },
        { id: "support:assistant", turnId: "support", role: "assistant", content: "陪伴答复标记", status: "completed", learningReportEligible: false, createdAt },
        { id: "pending:user", turnId: "pending", role: "user", content: "待路由问题标记", learningReportEligible: null, createdAt },
      ];
      const onPrompt = vi.fn();
      const summary = "已学习通分，也谈过考试紧张。";
      render(<LearningPanel
        open
        title="分数课"
        context={{ topic_id: null, topic_name: "分数", level: "beginner", mode: "socratic" }}
        meta={{}}
        summary={summary}
        messages={messages}
        onClose={vi.fn()}
        onPrompt={onPrompt}
        onMeta={vi.fn()}
      />);

      expect(screen.queryByText("学习进度")).toBeNull();
      expect(screen.queryByText("学习目标")).toBeNull();
      expect(screen.queryByText(/本次会话估算完成度|次提问|次讲解/)).toBeNull();
      expect(screen.getByRole("button", { name: "生成练习" })).toBeEnabled();
      expect(screen.getByText(summary)).toBeVisible();
      fireEvent.click(screen.getByRole("button", { name: "生成练习" }));
      expect(onPrompt).toHaveBeenCalledWith(expect.stringContaining(summary));
      fireEvent.click(screen.getByRole("button", { name: "导出 Markdown 学习报告" }));
      const exportedBlob = createObjectUrl.mock.calls[0][0] as Blob;
      const exportedText = await exportedBlob.text();
      expect(exportedText).toContain("先找公共分母。");
      expect(exportedText).toContain(summary);
      expect(exportedText).not.toContain("## 学习目标");
      expect(exportedText).not.toMatch(/陪伴问题标记|陪伴答复标记|待路由问题标记/);
    } finally {
      createObjectUrl.mockRestore();
      revokeObjectUrl.mockRestore();
      click.mockRestore();
    }
  });
});
