import * as Dialog from "@radix-ui/react-dialog";
import { LockKeyhole, X } from "lucide-react";
import { FormEvent, useCallback, useState } from "react";
import { RegisterForm } from "@/modules/auth/RegisterForm";
import { ConsentNotice, LegalDocumentModal } from "@/modules/auth/LegalConsent";
import type { LegalDocumentKind } from "@/modules/auth/legalDocuments";

type Tab = "login" | "register";

interface LoginDialogProps {
  open: boolean;
  expired?: boolean;
  onClose: () => void;
  onAuthenticate: (username: string, password: string) => Promise<void>;
}

export function LoginDialog({ open, expired = false, onClose, onAuthenticate }: LoginDialogProps) {
  const [tab, setTab] = useState<Tab>("login");

  const close = useCallback(() => {
    setTab("login");
    onClose();
  }, [onClose]);
  const dismiss = useCallback(() => {
  if (expired) return;
  close();
}, [close, expired]);

  return (
    <Dialog.Root open={open} onOpenChange={(nextOpen: boolean) => { if (!nextOpen) dismiss(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="login-dialog-overlay" />
        <Dialog.Content className="login-dialog-content" aria-describedby="login-dialog-description">
          {!expired && (
  <button
    className="login-dialog-close"
    type="button"
    onClick={dismiss}
    aria-label="关闭"
  >
    <X size={18} />
  </button>
)}

          <Dialog.Description id="login-dialog-description">
            {tab === "login"
              ? "登录后可创建学习会话并使用实时对话功能。"
              : "创建学生 ID，设置登录密码。"}
          </Dialog.Description>
          {expired && (
  <p className="login-dialog-error login-dialog-expired-message" role="alert">
    登录状态已失效，请重新登录后继续使用。
  </p>
)}

          {tab === "login" ? (
            <LoginForm onAuthenticate={onAuthenticate} onSuccess={close} onSwitchToRegister={() => setTab("register")} />
          ) : (
            <>
              <Dialog.Title>注册新账户</Dialog.Title>
              <RegisterForm dialog onSuccess={() => setTab("login")} />
              <button type="button" className="mt-3 w-full text-sm text-blue-600" onClick={() => setTab("login")}>
                去登录
              </button>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

// ---------------------------------------------------------------------------
// LoginForm
// ---------------------------------------------------------------------------

function LoginForm({
  onAuthenticate,
  onSuccess,
  onSwitchToRegister,
}: {
  onAuthenticate: (username: string, password: string) => Promise<void>;
  onSuccess: () => void;
  onSwitchToRegister: () => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [hasAgreed, setHasAgreed] = useState(false);
  const [legalDocument, setLegalDocument] = useState<LegalDocumentKind | null>(null);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!username.trim() || !password || submitting) return;
    if (!hasAgreed) {
      setError("请先阅读并同意用户协议和隐私政策");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await onAuthenticate(username.trim(), password);
      onSuccess();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "登录失败，请稍后重试。");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={(event) => void submit(event)}>
      <Dialog.Title>登录 MathNova</Dialog.Title>
      <label>
        <span>学生 ID</span>
        <input
          autoComplete="username"
          autoFocus
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          disabled={submitting}
          placeholder="请输入学生 ID"
          maxLength={254}
          required
        />
      </label>
      <label>
        <span>密码</span>
        <input
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          disabled={submitting}
          maxLength={512}
          required
        />
      </label>
      {error && <p className="login-dialog-error" role="alert">{error}</p>}
      <button
        className="login-dialog-submit"
        type="submit"
        disabled={submitting || !username.trim() || !password || !hasAgreed}
      >
        <LockKeyhole size={16} />
        {submitting ? "正在验证" : "登录并继续"}
      </button>
      <ConsentNotice
        id="dialog-login-consent"
        checked={hasAgreed}
        disabled={submitting}
        onChange={(checked) => { setHasAgreed(checked); setError(""); }}
        onOpen={setLegalDocument}
      />
      <LegalDocumentModal document={legalDocument} onClose={() => setLegalDocument(null)} />
      <div style={{ marginTop: 12, textAlign: "center", fontSize: 13, color: "var(--text-secondary, #6b7280)" }}>
        <span>还没有账号？</span>{" "}
        <button
          type="button"
          onClick={onSwitchToRegister}
          style={{ background: "none", border: "none", color: "var(--accent, #3b82f6)", cursor: "pointer", fontWeight: 500, padding: 0 }}
        >
          立即注册
        </button>
      </div>
    </form>
  );
}
