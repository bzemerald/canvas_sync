import { emitTo } from "@tauri-apps/api/event";
import { useEffect, useState } from "react";
import * as api from "../lib/api";
import { applyLanguage, t, type LangPref } from "../lib/i18n";
import { recall } from "../lib/useLoaded";
import { Segmented } from "./Controls";

/** Language, in Settings (`spread`: every one in sight) and on the sign-in page. Changing it
 * reloads the windows. */
export function LanguagePicker({ spread = false }: { spread?: boolean }) {
  const [value, setValue] = useState<LangPref | null>(() => recall<api.Prefs>("prefs")?.language ?? null);
  useEffect(() => void api.prefs().then((p) => setValue(p.language), () => setValue("system")), []);
  const choose = async (language: LangPref) => {
    setValue(language);
    await api.setPrefs({ language }).catch(() => {});
    await emitTo("launcher", "prefs-changed", { language }).catch(() => {});
    applyLanguage(language);
  };
  if (spread) {
    return (
      <Segmented value={value} disabled={value === null} onChange={(v) => void choose(v)}
        options={[["system", t("Same as the system")], ["zh", "简体中文"], ["en", "English"]]} /> // i18n-ignore: each language in its own words
    );
  }
  return (
    <select value={value ?? "system"} disabled={value === null} onChange={(e) => void choose(e.target.value as LangPref)}
      className="rounded-md border border-line bg-bg px-2 py-1 text-sm">
      <option value="system">{t("Same as the system")}</option>
      <option value="zh">简体中文</option> {/* i18n-ignore: each language in its own words */}
      <option value="en">English</option>
    </select>
  );
}
