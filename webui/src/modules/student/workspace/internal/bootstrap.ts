import { useEffect, type Dispatch, type SetStateAction } from "react";

import { ApiError, api, ensureAuth } from "@/platform/http/api";
import type { AuthSession, UserSettings } from "@/shared/types";
import { resolveWorkspaceId } from "@/shared/utils/workspace";

import { DEFAULT_SETTINGS } from "./constants";

interface BootstrapOptions {
  authRevision: number;
  authProviderPresent?: boolean;
  initialSession?: AuthSession;
  loadSessions: () => Promise<unknown>;
  initializeSettings: (settings: UserSettings) => void;
  setEmotionalSupportEnabled: Dispatch<SetStateAction<boolean>>;
  setWorkspaceId: Dispatch<SetStateAction<string>>;
  setAuthSession: Dispatch<SetStateAction<AuthSession | null>>;
  setBootStatus: Dispatch<SetStateAction<"loading" | "ready" | "unauthenticated" | "error">>;
  setError: Dispatch<SetStateAction<string>>;
}

export function useWorkspaceBootstrap({
  authRevision,
  authProviderPresent = false,
  initialSession,
  loadSessions,
  initializeSettings,
  setEmotionalSupportEnabled,
  setWorkspaceId,
  setAuthSession,
  setBootStatus,
  setError,
}: BootstrapOptions) {
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        if (authProviderPresent && !initialSession) {
          initializeSettings(DEFAULT_SETTINGS);
          setEmotionalSupportEnabled(false);
          setAuthSession(null);
          setBootStatus("unauthenticated");
          return;
        }
        const auth = authProviderPresent ? initialSession! : await ensureAuth();
        const [, settingsResponse] = await Promise.all([loadSessions(), api.getSettings()]);
        if (cancelled) return;
        const loadedSettings = {
          ...DEFAULT_SETTINGS,
          default_workspace_id: settingsResponse.preferences.settings?.default_workspace_id,
        };
        initializeSettings(loadedSettings);
        setEmotionalSupportEnabled(settingsResponse.runtime.emotional_support_enabled === true);
        setWorkspaceId(resolveWorkspaceId(auth, loadedSettings));
        setAuthSession(auth);
        setBootStatus("ready");
      } catch (reason) {
        if (cancelled) return;
        if (reason instanceof ApiError && reason.status === 401) {
          setBootStatus("unauthenticated");
          return;
        }
        setError(reason instanceof Error ? reason.message : String(reason));
        setBootStatus("error");
      }
    })();
    return () => { cancelled = true; };
  }, [authProviderPresent, authRevision, initialSession, initializeSettings, loadSessions, setAuthSession, setBootStatus, setEmotionalSupportEnabled, setError, setWorkspaceId]);
}
