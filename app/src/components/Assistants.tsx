// The AI apps on this computer that can read the courses (src/canvas_sync/assistants.py), and
// handing each what's installed in it: a file Canvas Sync makes, which you install there yourself.
// Settings has them, and the last step of getting to the app (Setup.tsx). And what they may read
// (`AssistantPermissions`): the same for every one of them.
import { useEffect, useState } from "react";
import * as api from "../lib/api";
import { friendly } from "../lib/errors";
import { t } from "../lib/i18n";
import { VIEWS } from "../lib/kinds";
import type { ViewName } from "../lib/things";
import { Button, Dialog } from "./Dialog";
import { Toggle } from "./Toggle";

export function useAssistants() {
  const [apps, setApps] = useState<api.Assistant[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [given, setGiven] = useState<Record<string, boolean>>({}); // handed over just now: opened in the app, or not
  useEffect(() => void api.assistants().then(setApps, () => setApps([])), []);
  // What it does is said on the app's row (an error too, and then nothing opens).
  const act = async (a: api.Assistant, what: () => Promise<void>) => {
    setBusy(a.id);
    setErrors(({ [a.id]: _, ...rest }) => rest);
    try {
      await what();
    } catch (e) {
      setErrors((x) => ({ ...x, [a.id]: friendly((e as Error).message) }));
    } finally {
      setBusy(null);
    }
  };
  const give = (a: api.Assistant) => act(a, async () => {
    const { opened } = await api.assistantPackage(a.id);
    setGiven((x) => ({ ...x, [a.id]: opened }));
  });
  return { apps, setApps, busy, errors, given, act, give };
}
export type Assistants = ReturnType<typeof useAssistants>;

/** An AI app: the button that hands it over, and what to do next once it has. `onOld`: also says
 * when an older version's entry is still in the app's config file, with the way to take it out. */
export function AssistantRow({ app: a, of, onOld, className = "" }: {
  app: api.Assistant;
  of: Assistants;
  onOld?: (a: api.Assistant) => void;
  className?: string;
}) {
  const { busy, errors, given, give } = of;
  const done = !(a.id in given) ? null
    : given[a.id] ? t("{app} is asking whether to install it. Afterwards, ask it about your courses: “What's due this week?”", { app: a.name })
    : a.opens ? t("Saved to Downloads as {file}. Open it to install it in {app}.", { file: a.package, app: a.name })
    : t("Saved to Downloads as {file}. In ChatGPT, open Plugins and add this file. Afterwards, ask about your courses: “What's due this week?”", { file: a.package });
  const old = onOld && a.old;
  return (
    <div className={`flex items-center gap-4 py-3 ${className}`}>
      <div className="min-w-0 flex-1">
        <p className="text-sm">{a.name}</p>
        {(errors[a.id] || done || old) && (
          <p className="mt-0.5 text-xs leading-relaxed text-muted">
            {errors[a.id] && <span className="block text-danger">{errors[a.id]}</span>}
            {done && <span className="block">{done}</span>}
            {old && (
              <span className="block">
                {t("An older Canvas Sync added itself to {app}'s settings file. Remove that once this is installed, or every tool is there twice.", { app: a.name })}
              </span>
            )}
          </p>
        )}
      </div>
      <div className="flex min-w-0 shrink-0 justify-end gap-2">
        {old && <Button disabled={busy !== null} onClick={() => onOld(a)}>{t("Remove Old Link…")}</Button>}
        <Button disabled={busy !== null} onClick={() => void give(a)}>
          {a.opens ? t("Install in {app}…", { app: a.name }) : t("Get the Plugin")}
        </Button>
      </div>
    </div>
  );
}

/** The last step of getting to the app: the AI apps found here, to link now or not. */
export function LinkAssistants({ onDone }: { onDone: () => void }) {
  const of = useAssistants();
  const linked = Object.keys(of.given).length > 0;
  return (
    <div>
      <p className="text-sm leading-relaxed text-fg-soft">
        {t("Allow external AI apps (such as ChatGPT or Claude) to search and read your synced course content.")}{" "}
        {t("You install it in the AI app yourself, from a file Canvas Sync gives you. It reads what's synced here, and can't change anything.")}
      </p>
      <div className="mt-3 divide-y divide-line border-y border-line">
        {(of.apps ?? []).filter((a) => a.installed).map((a) => <AssistantRow key={a.id} app={a} of={of} />)}
      </div>
      <div className="flex items-center justify-end gap-3 pt-4">
        <p className="min-w-0 flex-1 text-xs text-muted">{t("You can do this any time in Settings.")}</p>
        <Button primary={linked} disabled={of.busy !== null} onClick={onDone}>{linked ? t("Done@@button") : t("Skip")}</Button>
      </div>
    </div>
  );
}

/** What AI apps may read, every one of them alike: a row that says what isn't shared, and the
 * switches, one for each of a course's views that can be withheld. A switch takes effect at once
 * (an AI app's next question). */
export function AssistantPermissions({ className = "" }: { className?: string }) {
  const [access, setAccess] = useState<api.AssistantAccess | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => void api.assistantAccess().then(setAccess, () => {}), []);
  if (!access) return null;
  const off = new Set(access.withheld);
  const turn = (view: ViewName, on: boolean) => {
    const withheld = access.views.filter((v) => (v === view ? !on : off.has(v)));
    setError(null);
    setAccess({ ...access, withheld }); // (at once; as it was, if it couldn't be kept)
    api.setAssistantAccess(withheld).then(setAccess, (e) => {
      setAccess(access);
      setError(friendly((e as Error).message));
    });
  };
  return (
    <div className={`flex items-center gap-4 py-3 ${className}`}>
      <div className="min-w-0 flex-1">
        <p className="text-sm">{t("Permissions")}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-muted">
          {off.size === 0 ? t("AI apps can read everything.")
            : t("Not shared: {what}", { what: access.withheld.map((v) => VIEWS[v].tab).join(t(", ")) })}
        </p>
      </div>
      <Button onClick={() => setOpen(true)}>{t("Manage…")}</Button>
      {open && (
        <Dialog title={t("What AI apps can read")} width="max-w-xs" onClose={() => setOpen(false)}
          footer={<Button primary autoFocus onClick={() => setOpen(false)}>{t("Done@@button")}</Button>}>
          <div className="mb-3 divide-y divide-line">
            {access.views.map((v) => {
              const Icon = VIEWS[v].icon;
              return (
                <label key={v} className="flex items-center gap-3 py-2">
                  <Icon className={`size-4 shrink-0 ${off.has(v) ? "text-muted" : "text-fg-soft"}`} />
                  <span className={`min-w-0 flex-1 text-sm ${off.has(v) ? "text-muted" : ""}`}>{VIEWS[v].tab}</span>
                  <Toggle on={!off.has(v)} onChange={(on) => turn(v, on)} />
                </label>
              );
            })}
          </div>
          {error && <p className="mb-2 text-xs text-danger">{error}</p>}
        </Dialog>
      )}
    </div>
  );
}
