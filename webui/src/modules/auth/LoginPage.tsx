import { FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/platform/auth/AuthContext";
import { RegisterForm } from "@/modules/auth/RegisterForm";
import { ConsentNotice, LegalDocumentModal } from "./LegalConsent";
import type { LegalDocumentKind } from "./legalDocuments";

type Tab = "login" | "register";

function safeReturnPath(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return "/";
  return value;
}

export function LoginPage() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();
  const [tab, setTab] = useState<Tab>("login");
  const from = safeReturnPath((location.state as { from?: unknown } | null)?.from);

  if (!isLoading && isAuthenticated) {
    return <Navigate to={from} replace />;
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gray-50">
      <div className="w-full max-w-sm rounded-lg bg-white p-8 shadow-md">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold text-gray-900">MathNova</h1>
          <p className="mt-1 text-sm text-gray-500">
            {tab === "login" ? "登录后可开始学习" : "注册新账户"}
          </p>
        </div>

        {tab === "login" ? (
          <LoginForm returnPath={from} />
        ) : (
          <RegisterForm onSuccess={() => setTab("login")} />
        )}

        {/* Tab switcher at bottom */}
        <div className="mt-6 flex items-center justify-center gap-3 border-t border-gray-100 pt-4">
          <span className="text-sm text-gray-500">
            {tab === "login" ? "还没有账号？" : "已有账号？"}
          </span>
          <button
            type="button"
            onClick={() => setTab(tab === "login" ? "register" : "login")}
            className="text-sm font-medium text-blue-600 hover:text-blue-700"
          >
            {tab === "login" ? "立即注册" : "去登录"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// LoginForm
// ---------------------------------------------------------------------------

function LoginForm({ returnPath }: { returnPath: string }) {
  const { login, error, isLoading } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [hasAgreed, setHasAgreed] = useState(false);
  const [legalDocument, setLegalDocument] = useState<LegalDocumentKind | null>(null);
  const [consentError, setConsentError] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!hasAgreed) {
      setConsentError("请先阅读并同意用户协议和隐私政策");
      return;
    }
    setSubmitting(true);
    try {
      await login(username, password);
      navigate(returnPath, { replace: true });
    } catch {
      // error is set by AuthContext
    } finally {
      setSubmitting(false);
    }
  };

  const inputCls = "mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:bg-gray-50";

  return (
    <>
      <form onSubmit={handleSubmit} className="space-y-4">
      {error && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}
      {consentError && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700" role="alert">
          {consentError}
        </div>
      )}

      <div>
        <label htmlFor="login-username" className="block text-sm font-medium text-gray-700">学生 ID</label>
        <input id="login-username" type="text" required autoComplete="username" autoFocus
          value={username} onChange={(e) => setUsername(e.target.value)}
          disabled={submitting} placeholder="请输入学生 ID" className={inputCls} />
      </div>

      <div>
        <label htmlFor="login-password" className="block text-sm font-medium text-gray-700">密码</label>
        <input id="login-password" type="password" required autoComplete="current-password"
          value={password} onChange={(e) => setPassword(e.target.value)}
          disabled={submitting} className={inputCls} />
      </div>

      <button type="submit" disabled={submitting || isLoading || !hasAgreed}
        className="w-full rounded-md bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors">
        {submitting ? "登录中..." : "登录"}
      </button>
      <ConsentNotice
        id="login-consent"
        checked={hasAgreed}
        disabled={submitting}
        onChange={(checked) => { setHasAgreed(checked); setConsentError(""); }}
        onOpen={setLegalDocument}
      />
      </form>
      <LegalDocumentModal document={legalDocument} onClose={() => setLegalDocument(null)} />
    </>
  );
}
