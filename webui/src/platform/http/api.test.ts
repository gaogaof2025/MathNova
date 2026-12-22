import { api, AUTH_EXPIRED_EVENT, ensureAuth, learningDocumentContentUrl, uploadAttachment } from "./api";

describe("FastAPI client", () => {
  it("deduplicates concurrent authentication restores", async () => {
    let resolveAuth!: (response: Response) => void;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementationOnce(
      () => new Promise<Response>((resolve) => { resolveAuth = resolve; }),
    );

    const first = ensureAuth();
    const second = ensureAuth();

    expect(second).toBe(first);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    resolveAuth(new Response(JSON.stringify({
      user_id: "local",
      workspace_ids: ["default"],
      roles: ["student"],
      csrf_token: "stable-csrf-token",
      expires_at: 123,
    }), { status: 200, headers: { "Content-Type": "application/json" } }));

    await expect(Promise.all([first, second])).resolves.toHaveLength(2);
    fetchMock.mockRestore();
  });

  it("uses the authenticated session and attaches CSRF to mutations", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({
        user_id: "local",
        workspace_ids: ["default"],
        roles: ["student"],
        csrf_token: "csrf-token",
        expires_at: 123,
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ session_id: "session_1" }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }));

    await ensureAuth();
    await api.createSession();

    const mutation = fetchMock.mock.calls[1][1];
    expect(new Headers(mutation?.headers).get("X-CSRF-Token")).toBe("csrf-token");
    expect(mutation?.credentials).toBe("include");
    fetchMock.mockRestore();
  });
  it("refreshes CSRF once and retries a rejected mutation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({
        user_id: "local",
        workspace_ids: ["default"],
        roles: ["student"],
        csrf_token: "stale-token",
        expires_at: 123,
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        code: "csrf_rejected",
        title: "CSRF validation failed",
      }), { status: 403, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        user_id: "local",
        workspace_ids: ["default"],
        roles: ["student"],
        csrf_token: "restored-token",
        expires_at: 123,
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ session_id: "session_1" }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }));

    await ensureAuth();
    await api.createSession();

    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get("X-CSRF-Token")).toBe("stale-token");
    expect(fetchMock.mock.calls[2][0]).toBe("/api/v1/auth/session");
    expect(new Headers(fetchMock.mock.calls[3][1]?.headers).get("X-CSRF-Token")).toBe("restored-token");
    fetchMock.mockRestore();
  });
  it("dispatches auth-expired when an authenticated business request returns 401", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify({
      user_id: "local",
      workspace_ids: ["default"],
      roles: ["student"],
      csrf_token: "csrf-token",
      expires_at: 123,
    }), { status: 200, headers: { "Content-Type": "application/json" } }))
    .mockResolvedValueOnce(new Response(JSON.stringify({
      detail: "Authentication required",
    }), { status: 401, headers: { "Content-Type": "application/json" } }));

  const onAuthExpired = vi.fn();
  window.addEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);

  try {
    await ensureAuth();

    await expect(api.listSessions()).rejects.toMatchObject({
      status: 401,
    });

    expect(onAuthExpired).toHaveBeenCalledTimes(1);
  } finally {
    window.removeEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);
    fetchMock.mockRestore();
  }
});
it("dispatches auth-expired only once when concurrent requests return 401", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify({
      user_id: "local",
      workspace_ids: ["default"],
      roles: ["student"],
      csrf_token: "csrf-token",
      expires_at: 123,
    }), { status: 200, headers: { "Content-Type": "application/json" } }))
    .mockResolvedValueOnce(new Response(JSON.stringify({
      detail: "Authentication required",
    }), { status: 401, headers: { "Content-Type": "application/json" } }))
    .mockResolvedValueOnce(new Response(JSON.stringify({
      detail: "Authentication required",
    }), { status: 401, headers: { "Content-Type": "application/json" } }));

  const onAuthExpired = vi.fn();
  window.addEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);

  try {
    await ensureAuth();

    const results = await Promise.allSettled([
      api.listSessions(),
      api.getSettings(),
    ]);

    expect(results[0].status).toBe("rejected");
    expect(results[1].status).toBe("rejected");
    expect(onAuthExpired).toHaveBeenCalledTimes(1);
  } finally {
    window.removeEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);
    fetchMock.mockRestore();
  }
});

  it("does not dispatch auth-expired when ignoreAuthExpired is set (wrong-password 401)", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({
        user_id: "local",
        workspace_ids: ["default"],
        roles: ["student"],
        csrf_token: "csrf-token",
        expires_at: 123,
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        detail: "密码错误",
      }), { status: 401, headers: { "Content-Type": "application/json" } }));

    const onAuthExpired = vi.fn();
    window.addEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);

    try {
      await ensureAuth();

      await expect(api.verifyPassword("wrong-password")).rejects.toMatchObject({
        status: 401,
      });

      expect(onAuthExpired).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(AUTH_EXPIRED_EVENT, onAuthExpired);
      fetchMock.mockRestore();
    }
  });

  it("uploads an attachment using FormData without forcing application/json Content-Type", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          file_name: "abc.png",
          url: "/api/v1/uploads/s1/abc.png",
          media_type: "image/png",
          size_bytes: 1234,
          width: 100,
          height: 100,
          sha256: "0".repeat(64),
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      )
    );

    const file = new File(["test-content"], "test.png", { type: "image/png" });
    const res = await uploadAttachment("s1", file);

    expect(res.file_name).toBe("abc.png");
    const call = fetchMock.mock.calls[0];
    expect(call[0]).toBe("/api/v1/uploads");
    const init = call[1];
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeInstanceOf(FormData);
    expect(new Headers(init?.headers).get("Content-Type")).toBeNull();
    fetchMock.mockRestore();
  });

  it("sends the complete original and workspace to storage in one multipart request", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(Response.json({ id: "123", status: "stored" }));
    try {
      const file = new File(["# 英语教材\n"], "lesson.MD", { type: "text/markdown" });
      await expect(api.uploadLearningDocument("w", file)).resolves.toMatchObject({ id: "123", status: "stored" });
      const [url, options] = fetchMock.mock.calls[0];
      expect(url).toBe("/api/v1/learning/documents");
      expect((options?.body as FormData).get("workspace_id")).toBe("w");
      expect(options).toMatchObject({ method: "POST", credentials: "include" });
      const uploaded = (options?.body as FormData).get("file") as File;
      expect(uploaded.name).toBe(file.name);
      expect(await uploaded.text()).toBe(await file.text());
    } finally {
      fetchMock.mockRestore();
    }
  });

  it("accepts an empty 202 deletion response and passes the workspace scope", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 202 }));
    try {
      await expect(api.deleteLearningDocument("a b", "123")).resolves.toBeUndefined();
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/learning/documents/123?workspace_id=a%20b",
        expect.objectContaining({ method: "DELETE", credentials: "include" }));
    } finally { fetchMock.mockRestore(); }
  });
  it("opens PDF originals using the scoped content endpoint", () => {
    expect(learningDocumentContentUrl("课 本", "123")).toBe("/api/v1/learning/documents/123/content?workspace_id=" + encodeURIComponent("课 本"));
  });
});
