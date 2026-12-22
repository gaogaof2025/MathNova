import { X } from "lucide-react";

import type { RealtimeRequestError } from "@/shared/types";

interface LearningConfigNoticeProps {
  requestError: RealtimeRequestError | null;
  onClose: () => void;
}

export function LearningConfigNotice({ requestError, onClose }: LearningConfigNoticeProps) {
  if (!requestError) return null;

  let title = "请求未完成";
  if (requestError.code === "teaching_configuration_error") title = "学习配置不可用";
  if (requestError.code === "emotion_safety_notice") title = "请先找人帮忙";
  const message = requestError.code === "turn_conflict"
    ? "上一条请求仍在处理中，请稍候；如果长时间没有响应，请先取消上一条请求后再重试。"
    : requestError.message;

  return <section className="learning-config-notice" role="alert">
    <div>
      <strong>{title}</strong>
      <p>{message}</p>
    </div>
    <div>
      <button type="button" className="learning-notice-close" aria-label="关闭提示" onClick={onClose}><X size={16} /></button>
    </div>
  </section>;
}
