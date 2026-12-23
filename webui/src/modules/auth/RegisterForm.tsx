import { useId, useState, type FormEvent } from "react";
import { api } from "@/platform/http/api";
import { ConsentNotice, LegalDocumentModal } from "./LegalConsent";
import type { LegalDocumentKind } from "./legalDocuments";

interface RegisterFormProps {
  dialog?: boolean;
  onSuccess: () => void;
}

export function RegisterForm({ dialog = false, onSuccess }: RegisterFormProps) {
  const consentId = useId();
  const [hasAgreed, setHasAgreed] = useState(false);
  const [legalDocument, setLegalDocument] = useState<LegalDocumentKind | null>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!hasAgreed || submitting) return;
    const data = new FormData(event.currentTarget);
    const username = String(data.get("username")).trim();
    const password = String(data.get("password"));
    if (!/^[\p{L}\p{N}]{3,64}$/u.test(username)) {
      setError("学生 ID 需为 3 至 64 位字母或数字");
      return;
    }
    if (password !== data.get("confirmation")) {
      setError("两次输入的密码不一致");
      return;
    }
    setError("");
    setSubmitting(true);
    try {
      await api.register({
        username,
        password,
        display_name: String(data.get("display_name")).trim() || undefined,
      });
      onSuccess();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "注册失败，请稍后重试。");
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass = dialog ? undefined : "mt-1 w-full rounded-md border border-gray-300 px-3 py-2";
  return (
    <form onSubmit={submit} className="flex flex-col gap-4 text-sm">
      <label>
        <span>学生 ID</span>
        <input name="username" autoComplete="username" autoFocus required minLength={3} maxLength={64}
          title="请输入 3 至 64 位字母或数字"
          placeholder="3 至 64 位字母或数字" className={inputClass} disabled={submitting} />
      </label>
      <label>
        <span>密码</span>
        <input name="password" type="password" autoComplete="new-password" required minLength={8}
          maxLength={128} placeholder="8 至 128 位" className={inputClass} disabled={submitting} />
      </label>
      <label>
        <span>确认密码</span>
        <input name="confirmation" type="password" autoComplete="new-password" required
          maxLength={128} placeholder="再次输入密码" className={inputClass} disabled={submitting} />
      </label>
      <label>
        <span>昵称（选填）</span>
        <input name="display_name" maxLength={128} placeholder="默认为学生 ID"
          className={inputClass} disabled={submitting} />
      </label>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      <button type="submit" disabled={submitting || !hasAgreed}
        className={dialog ? "login-dialog-submit" : "rounded-md bg-blue-600 py-2.5 text-white disabled:opacity-50"}>
        {submitting ? "注册中..." : "注册"}
      </button>
      <ConsentNotice id={consentId} checked={hasAgreed} disabled={submitting}
        onChange={setHasAgreed} onOpen={setLegalDocument} />
      <LegalDocumentModal document={legalDocument} onClose={() => setLegalDocument(null)} />
    </form>
  );
}
