import { useCallback, useEffect, useState } from "react";

import { setAppLanguage } from "@/shared/i18n";
import { normalizeLocale } from "@/shared/i18n/config";
import type { UserSettings } from "@/shared/types";

import { DEFAULT_SETTINGS } from "./constants";

export function useSettingsController() {
  const [settings, setSettings] = useState<UserSettings>(DEFAULT_SETTINGS);
  const initializeSettings = useCallback((loaded: UserSettings) => setSettings(loaded), []);

  useEffect(() => {
    const root = document.documentElement;
    void setAppLanguage(normalizeLocale(settings.locale));
    root.dataset.contentFontSize = settings.content_font_size;
    root.dataset.reduceMotion = String(settings.reduce_motion);
    const media = matchMedia("(prefers-color-scheme: dark)");
    const applyTheme = () => {
      const dark = settings.theme === "dark" || (settings.theme === "system" && media.matches);
      root.classList.toggle("dark", dark);
    };
    applyTheme();
    if (settings.theme !== "system") return;
    media.addEventListener("change", applyTheme);
    return () => media.removeEventListener("change", applyTheme);
  }, [settings.content_font_size, settings.locale, settings.reduce_motion, settings.theme]);

  const patchSettings = useCallback((patch: Partial<UserSettings>) => {
    setSettings((current) => ({ ...current, ...patch }));
  }, []);

  return { settings, initializeSettings, patchSettings };
}
