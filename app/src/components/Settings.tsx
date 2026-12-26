// Settings: the account, syncing, Ed, search, AI apps, how it looks, language. One page to scroll, left to
// right as a form: what a setting is called, then what it's changed with, all its choices in
// sight; its parts under headings, with a bar that stays at the top to go to each (and says where
// the page is). Preferences are this computer's (app.toml, via the backend); which courses sync
// is the sync folder's (its config.toml), shared with the CLI.
import { getVersion } from "@tauri-apps/api/app";
import { open } from "@tauri-apps/plugin-dialog";
import { Check, CheckCircle2, CircleAlert, Copy, FolderOpen, Monitor, Moon, RefreshCw, Sun } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as api from "../lib/api";
import type { AccountInfo, Prefs, SyncState } from "../lib/api";
import { chooseAppearance, useAppearance, type Mode } from "../lib/appearance";
import { shortDate } from "../lib/dates";
import { edSaying, friendly, gradescopeSaying } from "../lib/errors";
import { t, tn } from "../lib/i18n";
import { lineAt, partAt } from "../lib/parts";
import { chooseLauncherKeys, keysLabel, keysOf, restoreKeys, setKeys, turnLauncherKeys, useLauncherKeys, useLauncherOff } from "../lib/launcherKeys";
import { fileManager, isMac } from "../lib/keys";
import { SCHEMES, type Scheme } from "../lib/schemes";
import { termRank } from "../lib/terms";
import { settingsAreHere, settingsHere } from "../lib/settingsLoads";
import { checkForUpdate, installUpdate, useUpdate } from "../lib/update";
import { useRemembered } from "../lib/useLoaded";
import { BrandIcon, brandOf, type Brand } from "./BrandIcon";
import { AssistantButtons, AssistantLinked, AssistantNotes, CourseSwitches, PermissionSwitches, useAccess, useAssistants } from "./Assistants";
import { partName } from "../lib/changelog";
import { ChangelogDialog } from "./ChangelogDialog";
import { ChooseCourses } from "./ChooseCourses";
import { Button, Dialog } from "./Dialog";
import { LanguagePicker } from "./LanguagePicker";
import { updateSaying } from "./VersionLine";
import { switchAccount } from "./Setup";
import { SignInDialog } from "./SignIn";
import { Segmented, Toggle } from "./Controls";

const AUTO_SYNC: [number, string][] = [
  [0, t("Never")], [30, t("30 min")], [60, t("1 hour")], [180, t("3 hours")], [360, t("6 hours")], [1440, t("1 day")],
];
const MODES: [Mode, React.ReactNode][] = [
  ["system", <><Monitor className="size-3.5" />{t("Same as the system")}</>],
  ["light", <><Sun className="size-3.5" />{t("Light")}</>],
  ["dark", <><Moon className="size-3.5" />{t("Dark")}</>],
];
const BAR = 45; // the bar's height: a part gone to stops just under it

type Check = { ok: boolean; error?: string };
/** Whether the sign-in to Canvas worked when last asked, for the account as the window was told it:
 * told anew (signed in again), it's a new one, and nothing's known of it yet. */
const checks = new WeakMap<AccountInfo, Check>();

interface SettingsProps {
  account: AccountInfo | null; // the main window's (signing in again happens there too)
  sync: SyncState | null;
  onSync: () => void;
  onAccount: (a: AccountInfo) => void; // signed in or out
}

/** The page, once what it shows is here, so it's drawn whole and its parts don't come in one by
 * one, each moving the rest (lib/settingsLoads.ts: the window has usually loaded it already). */
export function Settings(props: SettingsProps) {
  const [here, setHere] = useState(settingsAreHere);
  useEffect(() => {
    let live = true;
    if (!here) void settingsHere().then(() => live && setHere(true));
    return () => void (live = false);
  }, [here]);
  return here ? <Page {...props} /> : <div className="min-h-0 flex-1" />;
}

function Page({ account, sync, onSync, onAccount }: SettingsProps) {
  const [check, setCheck] = useState<Check | null>(() => (account && checks.get(account)) ?? null);
  const [prefs, setPrefs] = useRemembered<Prefs>("prefs");
  const [signingIn, setSigningIn] = useState(false); // again, to this account (SignInDialog)
  const [confirmSignOut, setConfirmSignOut] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [moving, setMoving] = useState(false);
  const [choosing, setChoosing] = useState(false);
  const [error, setError] = useState<{ at: string; text: string } | null>(null); // what went wrong, and the row it's said on
  const wrong = (at: string) => (error?.at === at ? error.text : undefined);
  const failed = (at: string) => (e: unknown) => setError({ at, text: friendly((e as Error).message) });

  const changed = onAccount;
  const saved = useRef(prefs); // (as the backend last said: what a look that wasn't kept goes back to)
  const keep = (p: Prefs) => (saved.current = p, setPrefs(p));
  useEffect(() => {
    void api.prefs().then(keep, () => {});
  }, []);
  // Again whenever the account is told anew: signed in again, here or from the sidebar.
  useEffect(() => {
    if (!account?.signed_in) return void setCheck(null);
    void api.checkAccount().then((c) => (checks.set(account, c), setCheck(c)), () => setCheck(null));
  }, [account]);

  /** `at`: the row it's changed on, where it's said if it couldn't be kept. Whether it was. */
  const update = async (at: string, changes: Partial<Prefs>) => {
    setError(null);
    try {
      keep(await api.setPrefs(changes));
      return true;
    } catch (e) {
      failed(at)(e);
      return false;
    }
  };
  /** Switching account or school: signed out, then the window goes to signing in (Setup.tsx),
   * from its first step, with no way back to this account but signing in to it. */
  const switchNow = async () => {
    setSwitching(false);
    if (!account) return;
    try {
      if (account.auth === "session") await api.canvasLogout();
      changed(await api.signOut());
      switchAccount(account);
    } catch (e) {
      failed("canvas")(e);
    }
  };
  const signOut = async () => {
    setConfirmSignOut(false);
    try {
      if (account?.auth === "session") await api.canvasLogout(); // (the next sign-in asks who you are)
      changed(await api.signOut());
    } catch (e) {
      failed("canvas")(e);
    }
  };

  const last = sync?.running ? null : sync?.last_synced ?? sync?.finished_at ?? null;
  const parts: [string, string][] = [
    ["account", t("Account")], ["sync", t("Sync")], ["search", t("Search")],
    ...(account?.set_up ? [["gradescope", "Gradescope"], ["ed", "Ed Discussion"], ["ai", t("AI assistants")]] as [string, string][] : []),
    ["appearance", t("Appearance")], ["general", t("General")],
  ];
  const { scroller, bar, at, go } = useParts(parts.map(([id]) => id));
  const look = useAppearance();
  /** How the app looks: shown at once, in every window, and kept; not kept, it goes back to what is. */
  const lookLike = async (at: string, change: { mode?: Mode; scheme?: string }) => {
    chooseAppearance(change);
    const ok = await update(at, { ...(change.mode && { appearance: change.mode }), ...(change.scheme && { color_scheme: change.scheme }) });
    if (!ok && saved.current) chooseAppearance({ mode: saved.current.appearance, scheme: saved.current.color_scheme });
  };
  return (
    <div ref={scroller} className="no-bounce min-h-0 flex-1 overflow-x-hidden overflow-y-auto">
      {/* (In a narrow window the bar scrolls sideways, and keeps the part the page is at in sight.) */}
      <nav ref={bar} className="no-scrollbar sticky top-0 z-10 flex gap-6 overflow-x-auto border-b border-line bg-bg px-8">
        {parts.map(([id, title]) => (
          <button key={id} onClick={() => go(id)} aria-current={id === at}
            className={`relative shrink-0 py-3 text-sm whitespace-nowrap ${id === at
              ? "font-medium text-fg after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:rounded-full after:bg-accent"
              : "text-muted hover:text-fg"}`}>
            {title}
          </button>
        ))}
      </nav>
      <div className="max-w-4xl px-8 pb-24">

        <Section id="account" title={t("Account")}>
          {account && (
            <>
              <Row label="Canvas" brand="canvas" error={wrong("canvas")}>
                <Who name={account.user ?? t("Canvas user")} where={account.base_url?.replace(/^https?:\/\//, "")}>
                  <AccountStatus account={account} check={check} />
                </Who>
                <Button onClick={() => setSigningIn(true)}>{account.signed_in ? t("Sign in again…") : t("Sign in…")}</Button>
                {account.signed_in && <Button onClick={() => setConfirmSignOut(true)}>{t("Sign out…")}</Button>}
                <Button onClick={() => setSwitching(true)} disabled={!!sync?.running}>{t("Switch account or school…")}</Button>
              </Row>
              <Row label={t("Sync folder")} hint={t("Where your course files are.")}>
                <code className="min-w-0 truncate rounded-md bg-chip px-2 py-1 text-xs" title={account.root ?? ""}>{account.root}</code>
                <button title={t("Open in {app}", { app: fileManager })} onClick={() => void api.openPath("")}
                  className="shrink-0 rounded p-1 text-muted hover:bg-chip hover:text-fg">
                  <FolderOpen className="size-4" />
                </button>
                <Button onClick={() => setMoving(true)} disabled={!!sync?.running}>{t("Move…")}</Button>
              </Row>
            </>
          )}
        </Section>

        <Section id="sync" title={t("Sync")}>
          {prefs && (
            <>
              <Row label={t("Sync automatically")} hint={t("While the app is running or in background, it syncs from Canvas this often.")} error={wrong("auto")}>
                <Segmented value={prefs.auto_sync} options={AUTO_SYNC} onChange={(m) => void update("auto", { auto_sync: m })} />
              </Row>
              <Row label={t("Sync when the app starts")} error={wrong("launch")}>
                <Toggle on={prefs.sync_on_launch} onChange={(v) => void update("launch", { sync_on_launch: v })} />
              </Row>
              <Row label={t("Courses to sync")}>
                <Button onClick={() => setChoosing(true)} disabled={!account?.signed_in}>{t("Choose Courses…")}</Button>
              </Row>
              <Row label={t("Last synced")}>
                <span className="text-sm text-fg-soft">{sync?.running ? t("Syncing…") : last ? shortDate(last) : t("Never@@synced")}</span>
                <Button onClick={onSync} disabled={!!sync?.running || !account?.signed_in} className="flex items-center gap-1.5">
                  <RefreshCw className="size-3.5" />{t("Sync now")}
                </Button>
              </Row>
            </>
          )}
        </Section>

        <Section id="search" title={t("Search")}>
          <LauncherKeysRow />
          <MeaningRow />
        </Section>

        {account?.set_up && <GradescopeSection syncing={!!sync?.running} onSync={account.signed_in ? onSync : undefined} />}
        {account?.set_up && <EdSection syncing={!!sync?.running} onSync={account.signed_in ? onSync : undefined} />}
        {account?.set_up && <AssistantSection />}

        <Section id="appearance" title={t("Appearance")}>
          <Row label={t("Theme")} error={wrong("theme")}>
            <Segmented value={look.mode} options={MODES} onChange={(mode) => void lookLike("theme", { mode })} />
          </Row>
          <Row label={t("Color scheme")} error={wrong("scheme")}>
            <div role="radiogroup" className="grid w-full grid-cols-[repeat(auto-fill,minmax(11.5rem,1fr))] gap-3">
              {SCHEMES.map((s) => (
                <SchemeCard key={s.id} scheme={s} dark={look.dark} chosen={s.id === look.scheme} onChoose={() => void lookLike("scheme", { scheme: s.id })} />
              ))}
            </div>
          </Row>
        </Section>

        <Section id="general" title={t("General")}>
          <Row label={t("Language")}>
            <LanguagePicker spread />
          </Row>
          <Row label={t("Advanced")} hint={t("Edit advanced sync rules")} error={wrong("advanced")}>
            <Button onClick={() => (setError(null), void api.openConfig().catch(failed("advanced")))}>{t("Open config file")}</Button>
          </Row>
          <VersionRow />
        </Section>
      </div>

      {confirmSignOut && (
        <Dialog
          title={t("Sign out?")}
          onClose={() => setConfirmSignOut(false)}
          footer={
            <>
              <Button onClick={() => setConfirmSignOut(false)}>{t("Cancel")}</Button>
              <Button danger autoFocus onClick={() => void signOut()}>{t("Sign out")}</Button>
            </>
          }
        >
          <p className="text-fg-soft">{account?.auth === "session"
            ? t("Your Canvas sign-in saved on this computer will be deleted, and syncing and external tools will stop working. Downloaded files, favorites and settings stay, and pick up where they left off when you sign in again.")
            : t("The token saved on this computer is deleted, so nothing syncs and external tools won't open. Downloaded files, favorites and settings stay, ready for when you sign in again.")}</p>
        </Dialog>
      )}
      {choosing && (
        <Dialog title={t("Courses to sync")} onClose={() => setChoosing(false)}>
          <div className="pb-3">
            <ChooseCourses
              submitLabel={t("Save")}
              onCancel={() => setChoosing(false)}
              onDone={(_, added) => {
                setChoosing(false);
                if (added.length && !sync?.running) onSync(); // (what was ticked comes now)
              }}
            />
          </div>
        </Dialog>
      )}
      {moving && account?.root && <MoveFolderDialog root={account.root} onClose={() => setMoving(false)} />}
      {signingIn && account && (
        <SignInDialog account={account} onClose={() => setSigningIn(false)}
          onDone={(a) => (setSigningIn(false), changed(a), setCheck({ ok: true }))} />
      )}
      {switching && (
        <Dialog
          title={t("Switch account or school?")}
          onClose={() => setSwitching(false)}
          footer={
            <>
              <Button onClick={() => setSwitching(false)}>{t("Cancel")}</Button>
              <Button primary autoFocus onClick={() => void switchNow()}>{t("Switch")}</Button>
            </>
          }
        >
          <p className="text-fg-soft">{t("You'll be signed out of this account. Downloaded files and settings stay in the current sync folder.")}</p>
        </Dialog>
      )}
    </div>
  );
}

function AccountStatus({ account, check }: { account: AccountInfo; check: Check | null }) {
  if (!account.signed_in) {
    return <span className="flex shrink-0 items-center gap-1 text-xs text-muted"><CircleAlert className="size-3.5" />{t("Signed out@@none")}</span>;
  }
  if (!check) return <span className="shrink-0 text-xs text-muted">{t("Checking…")}</span>;
  if (check.ok) return <span className="flex shrink-0 items-center gap-1 text-xs text-ok"><CheckCircle2 className="size-3.5" />{account.auth === "session" ? t("Signed in with SSO") : t("Signed in with an access token")}</span>;
  return (
    <span className="flex shrink-0 items-center gap-1 text-xs text-danger" title={friendly(check.error ?? "")}>
      <CircleAlert className="size-3.5" />
      {/sign-in rejected/.test(check.error ?? "") ? t("Signed out") : /token/.test(check.error ?? "") ? t("Token expired") : t("Can't reach Canvas")}
    </span>
  );
}

/** Ed: reading it when syncing (signed in to through Canvas: nothing to type), how that's going,
 * and which course each Ed course is. */
function EdSection({ syncing, onSync }: { syncing: boolean; onSync?: () => void }) {
  const [state, setState] = useRemembered<api.EdState>("ed");
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    void api.ed().then(setState, () => {}); // (again after a sync: how it went)
  }, [syncing, setState]);
  if (!state) return null;
  const act = (call: Promise<api.EdState>) => {
    setError(null);
    void call.then(setState, (e) => setError(friendly((e as Error).message)));
  };
  /** Turned on, it's read at once: a sync, which the window follows (the backend has started it;
   * `onSync` is there only signed in to Canvas: signed out there's none to follow). */
  const turn = (on: boolean) => act(api.setEd(on).then((s) => (on && onSync?.(), s)));
  // Newest term first; of those not matched, ones still going on first.
  const courses = [...state.courses].sort((a, b) => termRank(b.term) - termRank(a.term));
  const linked = courses.filter((c) => c.course !== null);
  const others = courses.filter((c) => c.course === null).sort((a, b) => Number(a.archived) - Number(b.archived));
  const canvas = [...state.canvas].sort((a, b) => termRank(b.term) - termRank(a.term));
  const wrong = error ?? (state.on && state.error ? edSaying(state.error) : null);

  return (
    <Section id="ed" title="Ed Discussion" brand="ed">
      <Row label={t("Enable Ed Discussion")}
        hint={
          <>
            {t("Integrate each course's announcements and posts on Ed Discussion into the course.")}
            {wrong ? <span className="mt-1 block text-danger">{wrong}</span>
              : state.on && !syncing && state.ok_at && <span className="mt-1 block text-fg-soft">{t("Last read {when}", { when: shortDate(state.ok_at) })}</span>}
          </>
        }>
        {/* (While a sync runs it can't be turned off, nor on to any effect: dimmed.) */}
        <Toggle on={state.on} onChange={turn} disabled={syncing} />
        {state.on && syncing && <span className="text-xs text-muted">{t("Syncing…")}</span>}
      </Row>
      {state.on && state.courses.length > 0 && (
        <Row label={t("Courses")} hint={others.length > 0 && (
          <button onClick={() => setShowAll(!showAll)} className="text-accent hover:underline">
            {showAll ? t("Only the matched ones") : tn("1 more Ed course that isn't one of your courses", "{n} more Ed courses that aren't any of your courses", { n: others.length })}
          </button>
        )}>
          <div className="w-full">
            <p className="mb-2 text-xs leading-relaxed text-muted">{t("Select which Canvas course each Ed course links to.")}</p>
            <div className="space-y-2">
              {[...linked, ...(showAll ? others : [])].map((c) => (
                <div key={c.id} className={`flex items-center gap-4 ${c.archived && c.course === null ? "opacity-60" : ""}`}>
                  <div className="w-64 min-w-0 shrink-0">
                    <p className="truncate text-sm">{c.code || c.name}</p>
                    <p className="truncate text-xs text-muted">{[c.code && c.name !== c.code ? c.name : "", c.term].filter(Boolean).join(" · ")}</p>
                  </div>
                  <select value={c.course ?? ""} onChange={(e) => act(api.linkEd(c.id, e.target.value ? Number(e.target.value) : null))}
                    className="max-w-56 min-w-0 shrink rounded-md border border-line bg-bg px-2 py-1 text-sm">
                    <option value="">{t("None of your courses")}</option>
                    {canvas.map((x) => <option key={x.id} value={x.id}>{x.term ? `${x.label} · ${x.term}` : x.label}</option>)}
                  </select>
                </div>
              ))}
            </div>
          </div>
        </Row>
      )}
    </Section>
  );
}

/** Gradescope: reading it when syncing (off until turned on: it isn't something Gradescope allows),
 * how that's going, and which course each course is there. */
function GradescopeSection({ syncing, onSync }: { syncing: boolean; onSync?: () => void }) {
  const [state, setState] = useRemembered<api.GradescopeState>("gradescope");
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    void api.gradescope().then(setState, () => {}); // (again after a sync: how it went)
  }, [syncing, setState]);
  if (!state) return null;
  const act = (call: Promise<api.GradescopeState>) => {
    setError(null);
    void call.then(setState, (e) => setError(friendly((e as Error).message)));
  };
  /** Turned on, it's read at once: a sync, which the window follows (as Ed's). */
  const turn = (on: boolean) => act(api.setGradescope(on).then((s) => (on && onSync?.(), s)));
  // As Gradescope lists them (the newest term first): those that are courses of yours (or on whose staff you are), then the rest.
  const linked = state.courses.filter((c) => c.course !== null || (c.staff && !c.old));
  const others = state.courses.filter((c) => !linked.includes(c));
  const canvas = [...state.canvas].sort((a, b) => termRank(b.term) - termRank(a.term));
  const wrong = error
    ?? (!state.on ? null
      : state.resting_until ? t("Gradescope refused to answer, so it's left alone until {when}.", { when: shortDate(state.resting_until) })
      : state.error ? gradescopeSaying(state.error) : null);
  return (
    <Section id="gradescope" title="Gradescope" brand="gradescope">
      <Row label={t("Enable Gradescope")}
        hint={
          <>
            {t("Integrate your grades on Gradescope into the “Grades” tab.")}
            {wrong ? <span className="mt-1 block text-danger">{wrong}</span>
              : state.on && !syncing && state.ok_at && <span className="mt-1 block text-fg-soft">{t("Last read {when}", { when: shortDate(state.ok_at) })}</span>}
          </>
        }>
        {/* (While a sync runs it can't be turned off, nor on to any effect: dimmed.) */}
        <Toggle on={state.on} onChange={turn} disabled={syncing} />
        {state.on && syncing && <span className="text-xs text-muted">{t("Syncing…")}</span>}
      </Row>
      {state.on && state.courses.length > 0 && (
        <Row label={t("Courses")} hint={others.length > 0 && (
          <button onClick={() => setShowAll(!showAll)} className="text-accent hover:underline">
            {showAll ? t("Only the matched ones") : tn("1 more Gradescope course that isn't one of your courses", "{n} more Gradescope courses that aren't any of your courses", { n: others.length })}
          </button>
        )}>
          <div className="w-full">
            <p className="mb-2 text-xs leading-relaxed text-muted">{t("Select which Canvas course each Gradescope course links to.")}</p>
            <div className="space-y-2">
              {[...linked, ...(showAll ? others : [])].map((c) => (
                <div key={c.id} className={`flex items-center gap-4 ${c.old && c.course === null ? "opacity-60" : ""}`}>
                  <div className="w-64 min-w-0 shrink-0">
                    <p className="truncate text-sm">{c.name || c.title}</p>
                    <p className={`text-xs text-muted ${c.staff ? "" : "truncate"}`}>
                      {c.staff ? t("You're on its staff there: nothing of yours to read") : [c.name && c.title !== c.name ? c.title : "", c.term].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  <select value={c.course ?? ""} disabled={syncing} onChange={(e) => act(api.linkGradescope(c.id, e.target.value ? Number(e.target.value) : null))}
                    className="max-w-56 min-w-0 shrink rounded-md border border-line bg-bg px-2 py-1 text-sm">
                    <option value="">{t("None of your courses")}</option>
                    {canvas.map((x) => <option key={x.id} value={x.id}>{x.term ? `${x.label} · ${x.term}` : x.label}</option>)}
                  </select>
                </div>
              ))}
            </div>
          </div>
        </Row>
      )}
    </Section>
  );
}

/** The parts of the page, for the bar at its top: which one the page is at as it scrolls (lib/parts.ts),
 * and going to one: it's then the one whatever the page says (the last ones can't reach the top),
 * until the page is scrolled again once it has got there. */
function useParts(ids: string[]) {
  const scroller = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLElement>(null);
  const [at, setAt] = useState(ids[0]);
  const gone = useRef(false); // going to one from the bar: scrolling there doesn't say otherwise
  const there = useRef<ReturnType<typeof setTimeout>>(undefined); // (no scrolling for a moment: it has got there)
  const going = () => {
    clearTimeout(there.current);
    there.current = setTimeout(() => (gone.current = false), 150);
  };
  const key = ids.join();
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const find = () => {
      if (gone.current) return going();
      const top = el.getBoundingClientRect().top;
      const parts = ids.flatMap((id) => {
        const part = el.querySelector(`#settings-${id}`);
        return part ? [{ id, top: part.getBoundingClientRect().top - top }] : [];
      });
      if (parts.length) setAt(parts[partAt(parts.map((p) => p.top), lineAt(el, BAR + 32))].id);
    };
    const byHand = () => (gone.current = false);
    find();
    el.addEventListener("scroll", find, { passive: true });
    for (const how of ["wheel", "touchmove", "keydown", "pointerdown"]) el.addEventListener(how, byHand, { passive: true });
    return () => {
      clearTimeout(there.current);
      el.removeEventListener("scroll", find);
      for (const how of ["wheel", "touchmove", "keydown", "pointerdown"]) el.removeEventListener(how, byHand);
    };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  // The part it's at, in sight in the bar (which scrolls sideways when the window is narrow).
  useLayoutEffect(() => {
    const nav = bar.current;
    const now = nav?.querySelector<HTMLElement>("[aria-current=true]");
    if (!nav || !now) return;
    const [box, it] = [nav.getBoundingClientRect(), now.getBoundingClientRect()];
    const by = it.left < box.left + 16 ? it.left - box.left - 32 : it.right > box.right - 16 ? it.right - box.right + 32 : 0;
    if (by) nav.scrollBy({ left: by });
  }, [at]);
  const go = (id: string) => {
    const el = scroller.current;
    const part = el?.querySelector(`#settings-${id}`);
    if (!el || !part) return;
    gone.current = true;
    going(); // (already there: nothing scrolls to say so)
    setAt(id);
    el.scrollTo({ top: el.scrollTop + part.getBoundingClientRect().top - el.getBoundingClientRect().top - BAR, behavior: "smooth" });
  };
  return { scroller, bar, at, go };
}

/** A part of the page: its heading, and a line between it and the one before. (`brand`: it's
 * another site's or app's, whose mark goes before its name.) */
function Section({ id, title, brand, children }: { id: string; title: string; brand?: Brand | null; children: React.ReactNode }) {
  return (
    <section id={`settings-${id}`} className="border-t border-line py-7 first:border-t-0">
      <h2 className="mb-2 flex items-center gap-2 text-base font-semibold">{brand && <BrandIcon brand={brand} />}{title}</h2>
      {children}
    </section>
  );
}

/** A setting: what it's called, then what changes it (side by side, as fits), a note under that,
 * and under it what went wrong changing it. */
function Row({ label, brand, hint, error, children }: {
  label: React.ReactNode;
  brand?: Brand | null;
  hint?: React.ReactNode;
  error?: string; // what went wrong changing it
  children: React.ReactNode;
}) {
  return (
    <div className="grid grid-cols-[11.5rem_minmax(0,1fr)] items-start gap-x-6 py-2.5">
      <p className="flex items-start gap-2 pt-1.5 text-sm text-fg-soft">{brand && <BrandIcon brand={brand} />}{label}</p>
      <div className="min-w-0">
        <div className="flex min-h-8 flex-wrap items-center gap-x-3 gap-y-2">{children}</div>
        {hint && <p className="mt-1.5 text-xs leading-relaxed text-muted">{hint}</p>}
        {error && <p className="mt-1.5 text-xs leading-relaxed text-danger">{error}</p>}
      </div>
    </div>
  );
}

/** Whose account, as a card: an initial, the name, where it is; how it's going, at its end. On a
 * line of its own. */
function Who({ name, where, children }: { name: string; where: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex w-full max-w-md items-center gap-3 rounded-lg border border-line bg-sidebar px-3.5 py-3">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-selected text-sm font-semibold text-accent">
        {name.slice(0, 1).toUpperCase()}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{name}</p>
        <p className="truncate text-xs text-muted">{where}</p>
      </div>
      {children}
    </div>
  );
}

/** A color scheme, to choose: its name, a word on it, and its colors as they'd be now (light or
 * dark): the page, a chip on it, the accent, what's selected. Made as the app makes them
 * (index.css, `data-scheme`). */
function SchemeCard({ scheme, dark, chosen, onChoose }: { scheme: Scheme; dark: boolean; chosen: boolean; onChoose: () => void }) {
  const { base, ink, accent } = dark ? scheme.dark : scheme.light;
  return (
    <button role="radio" aria-checked={chosen} onClick={onChoose}
      className={`rounded-lg border bg-sidebar px-3.5 py-3 text-left transition-colors ${chosen ? "border-accent ring-1 ring-accent" : "border-line hover:border-muted"}`}>
      <span className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{scheme.name}</span>
        {chosen && <CheckCircle2 className="size-4 shrink-0 text-accent" />}
      </span>
      <span className="mt-0.5 block truncate text-xs text-muted">{scheme.about}</span>
      <span data-scheme={scheme.id} style={{ "--base": base, "--ink": ink, "--accent": accent } as React.CSSProperties}
        className="mt-3 flex h-4 overflow-hidden rounded border border-line">
        {["bg-bg", "bg-chip", "bg-accent", "bg-selected"].map((c) => <span key={c} className={`flex-1 ${c}`} />)}
      </span>
    </button>
  );
}

/** Version: this one, and Check for updates (which the app also does by itself now and then). */
function VersionRow() {
  const [version, setVersion] = useRemembered<string>("version");
  const update = useUpdate();
  useEffect(() => void getVersion().then(setVersion, () => {}), [setVersion]);
  const status = update.phase === "failed" ? null : updateSaying(update);
  const available = update.phase === "available" && update.notes.length ? update : null;
  const [changelog, setChangelog] = useState(false);
  // (The hint is a <p>: what's new is in spans, a line each.)
  return (
    <Row label={t("Version")} hint={version ? (
      <>
        <span className="tabular-nums">{version}</span>
        {" · "}
        <button onClick={() => setChangelog(true)} className="text-accent hover:underline">{t("Changelog")}</button>
        {available && (
          <span className="mt-1.5 block text-fg-soft">
            {t("What's new in {v}:", { v: available.version })}
            {available.notes.map((p) => (
              <span key={p.name} className="block">
                {p.name && <span className="mt-1.5 block font-medium">{partName(p.name)}</span>}
                {p.items.map((n, i) => <span key={i} className="mt-0.5 flex gap-1.5"><span>•</span><span>{n}</span></span>)}
              </span>
            ))}
          </span>
        )}
      </>
    ) : undefined}>
      <span className="flex items-center gap-3 text-sm">
        {update.phase === "failed"
          ? <span className="flex items-center gap-1 text-xs text-danger" title={update.error}><CircleAlert className="size-3.5" />{updateSaying(update)}</span>
          : status && <span className={update.phase === "available" ? "text-accent" : "text-muted"}>{status}</span>}
        {update.phase === "available" || (update.phase === "failed" && update.version)
          ? <Button onClick={() => void installUpdate()}>{t("Update and restart")}</Button>
          : <Button onClick={() => void checkForUpdate()} disabled={update.phase === "checking" || update.phase === "downloading" || update.phase === "installing"}>{t("Check for updates")}</Button>}
      </span>
      {changelog && <ChangelogDialog onClose={() => setChangelog(false)} />}
    </Row>
  );
}

/** Searching by meaning (English, a model downloaded when it's turned on): on or off, and how
 * getting it ready is going (shown as it goes). */
function MeaningRow() {
  const [state, setState] = useRemembered<api.MeaningState>("meaning");
  const [error, setError] = useState<string | null>(null);
  const busy = state?.phase === "downloading" || state?.phase === "indexing";
  useEffect(() => {
    let live = true;
    const load = () => void api.meaning().then((s) => live && setState(s), () => {});
    load();
    const timer = busy ? setInterval(load, 1000) : undefined;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [busy, setState]);
  if (!state) return null;
  const turn = (on: boolean) => {
    setError(null);
    void api.setMeaning(on).then(setState, (e) => setError(friendly((e as Error).message)));
  };
  const pct = state.total ? Math.floor((100 * state.done) / state.total) : 0;
  // (Only while something's happening: the row keeps its height otherwise, and the switch its place.)
  const status = error
    ?? (state.phase === "downloading" ? t("Downloading the model… {pct}%", { pct })
      : state.phase === "indexing" && state.total ? t("Going through the text… {done}/{total}", { done: state.done, total: state.total })
      : state.phase === "failed" ? t("Couldn't get it ready: {error}", { error: friendly(state.error) })
      : null);
  return (
    <Row
      label={t("Search text by meaning")}
      hint={
        <>
          {t("Makes searching smarter by using a small language model (125 MB, downloaded when you turn this on).")}
          {status && <span className={`mt-1 block ${state.phase === "failed" || error ? "text-danger" : "text-fg-soft"}`}>{status}</span>}
        </>
      }
    >
      <Toggle on={state.on} onChange={turn} />
    </Row>
  );
}

/** Everything in the sync folder, moved to an empty folder of your choice. */
function MoveFolderDialog({ root, onClose }: { root: string; onClose: () => void }) {
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [leftBehind, setLeftBehind] = useState<string | null>(null);
  const choose = async () => {
    const picked = await open({ directory: true, title: t("Choose a sync folder") });
    if (typeof picked === "string") {
      setTarget(picked);
      setError(null);
    }
  };
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      const { left_behind } = await api.moveWorkspace(target);
      if (left_behind) setLeftBehind(left_behind);
      else location.reload(); // every path is somewhere else now
    } catch (e) {
      setError(friendly((e as Error).message));
      setBusy(false);
    }
  };
  if (leftBehind) {
    return (
      <Dialog title={t("Move sync folder")} onClose={stay}
        footer={<Button primary onClick={() => location.reload()}>{t("Done@@button")}</Button>}>
        <p className="mb-2 text-fg-soft [overflow-wrap:anywhere] select-text">
          {t("Your files have moved, but the old folder couldn't be fully deleted. You can delete it yourself: {path}", { path: leftBehind })}
        </p>
      </Dialog>
    );
  }
  return (
    <Dialog title={t("Move sync folder")} onClose={busy ? stay : onClose}
      footer={
        <>
          <Button disabled={busy} onClick={onClose}>{t("Cancel")}</Button>
          <Button primary disabled={busy || !target} onClick={() => void go()}>
            {busy ? t("Moving…") : t("Move")}
          </Button>
        </>
      }>
      <p className="mb-1 font-medium">{t("Current location")}</p>
      <code className="mb-3 block truncate rounded-md border border-line bg-chip px-2.5 py-1.5" title={root}>{root}</code>
      <p className="mb-1 font-medium">{t("Move to")}</p>
      <div className="flex gap-2">
        <code className={`min-w-0 flex-1 truncate rounded-md border border-line bg-chip px-2.5 py-1.5 ${target ? "" : "font-sans text-muted"}`} title={target}>
          {target || t("None chosen yet")}
        </code>
        <Button disabled={busy} onClick={() => void choose()}>{t("Choose…")}</Button>
      </div>
      <p className="mt-1.5 mb-3 text-xs text-muted">{t("Choose an empty folder. All your course files and settings move there, with nothing to download again.")}</p>
      {error && <p className="mb-3 text-danger [overflow-wrap:anywhere] select-text">{error}</p>}
    </Dialog>
  );
}

/** AI assistants (MCP): what's installed in an AI app to use `canvas mcp` (agent.py), handed over
 * as a file to install there yourself (Assistants.tsx); by hand, for other apps. Nothing of an AI
 * app's is written from here, but for taking out what an older version added, when asked. And
 * what they may read, its switches in sight: each sort of thing, each course. */
function AssistantSection() {
  const of = useAssistants();
  const access = useAccess();
  const [how, setHow] = useRemembered<{ command: string; args: string[] }>("mcp-command");
  const [asking, setAsking] = useState<{ app: api.Assistant; preview: api.AssistantPreview } | null>(null);
  useEffect(() => void api.mcpCommand().then(setHow, () => {}), [setHow]);
  const ask = (a: api.Assistant) => void of.act(a, async () => setAsking({ app: a, preview: await api.assistantPreview(a.id) }));
  const installed = (of.apps ?? []).filter((a) => a.installed || a.old);
  const servers = how && { "canvas-sync": { command: how.command, args: how.args } };
  return (
    <>
    <Section id="ai" title={t("AI assistants")}>
      <p className="mb-1 text-xs leading-relaxed text-muted">
        {t("Allow external AI apps (such as ChatGPT or Claude) to search and read your synced course content.")}
      </p>
      {of.apps && installed.length === 0 && <Row label={t("Link an external AI app")}><span className="text-sm text-muted">{t("No supported AI app found on this computer.")}</span></Row>}
      {installed.map((a) => (
        <Row key={a.id} label={a.name} brand={brandOf(a.id)} hint={<AssistantNotes app={a} of={of} old />}>
          <AssistantButtons app={a} of={of} onOld={ask} />
          <AssistantLinked link={of.links?.apps[a.id]} />
        </Row>
      ))}
      {how && servers && (
        <Row label={t("Other apps")}>
          {/* (Ones linked by hand: each as it said it's called.) */}
          {of.links?.others.map((o) => (
            <span key={o.client} className="flex basis-full items-center gap-2.5 text-sm">
              {brandOf(o.client) && <BrandIcon brand={brandOf(o.client)!} />}{o.client}<AssistantLinked link={o} />
            </span>
          ))}
          <details className="w-full">
            <summary className="cursor-default py-1.5 text-sm text-fg-soft select-none hover:text-fg">{t("Add to another app by hand")}</summary>
            <div className="mt-2 max-w-xl space-y-4">
              <Copyable label={t("Config")} hint={t("Most apps' MCP settings take this:")}
                text={JSON.stringify({ mcpServers: servers }, null, 2)} />
              <Copyable label={t("Command")} hint={t("For apps that ask only for a command:")} text={`"${how.command}" ${how.args.join(" ")}`} />
            </div>
          </details>
        </Row>
      )}
      <Row label={t("Permissions")}>
        <div className="w-full"><PermissionSwitches of={access} /></div>
      </Row>
      <Row label={t("Courses to share")}>
        <div className="w-full pt-1"><CourseSwitches of={access} /></div>
      </Row>
    </Section>
    {asking && (
      <OldLinkDialog app={asking.app} preview={asking.preview} onClose={() => setAsking(null)}
        onDone={(now) => {
          of.setApps(now);
          setAsking(null);
        }} />
    )}
    </>
  );
}

const stay = () => {};

/** Before another app's config file is changed (what an older version added to it, taken out):
 * which file, and what in it. */
function OldLinkDialog({ app, preview, onClose, onDone }: {
  app: api.Assistant;
  preview: api.AssistantPreview;
  onClose: () => void;
  onDone: (apps: api.Assistant[]) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await api.removeAssistant(app.id));
    } catch (e) {
      setError(friendly((e as Error).message));
      setBusy(false);
    }
  };
  return (
    <Dialog
      title={t("Remove the old link from {app}?", { app: app.name })}
      onClose={busy ? stay : onClose}
      footer={
        <>
          <Button disabled={busy} onClick={onClose}>{t("Cancel")}</Button>
          <Button primary autoFocus disabled={busy} onClick={() => void go()}>{t("Remove@@link")}</Button>
        </>
      }
    >
      <div className="mb-3 space-y-2 text-fg-soft">
        <p>{t("An older version of Canvas Sync linked {app} by adding itself to its settings file. What you install in {app} now does that instead, so this isn't needed. Your courses and files aren't affected.", { app: app.name })}</p>
        <p>{t("Canvas Sync will delete the connection details from {app}'s settings file. Your other settings stay the same, and the file is backed up first.", { app: app.name })}</p>
      </div>
      <details className="mb-3">
        <summary className="cursor-default text-xs text-muted select-none hover:text-fg">{t("See the exact changes")}</summary>
        <div className="mt-3">
          <p className="mb-1.5 text-xs font-medium">{t("Config file to change:")}</p>
          <pre className="mb-3 rounded-md border border-line bg-chip px-3 py-2 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap select-text">
            {preview.path}
          </pre>
          <p className="mb-1.5 text-xs font-medium">{t("Deletes this entry from {key}:", { key: preview.key })}</p>
          <pre className="mb-3 rounded-md border border-line bg-chip px-3 py-2 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap select-text">
            {preview.removed?.split("\n").map((line, i) => <div key={i} className="text-danger">- {line}</div>)}
          </pre>
          {preview.backup && (
            <p className="text-xs text-muted [overflow-wrap:anywhere] select-text">
              {t("The file is first backed up to {path} (only the latest backup is kept).", { path: preview.backup })}
            </p>
          )}
        </div>
      </details>
      {error && <p className="mb-2 text-xs text-danger">{error}</p>}
    </Dialog>
  );
}

/** Text to paste somewhere else, under what it's for, with a button that copies it. */
function Copyable({ label, hint, text }: { label: string; hint: string; text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => void navigator.clipboard.writeText(text).then(() => {
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }, () => {});
  return (
    <div>
      <div className="mb-1.5 flex items-end gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium">{label}</p>
          <p className="mt-0.5 text-xs text-muted">{hint}</p>
        </div>
        <Button onClick={copy} className="flex shrink-0 items-center gap-1.5 px-2.5! py-1! text-xs!">
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          {copied ? t("Copied") : t("Copy")}
        </Button>
      </div>
      {/* (Long lines wrap: copying gives the text as it is.) */}
      <pre className="rounded-md border border-line bg-chip px-3 py-2 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap select-text">
        {text}
      </pre>
    </div>
  );
}

/** The keys that open the search window: click, then press new ones (Esc: keep these). And a
 * switch beside them: off, the keys aren't taken from the system (other apps have them). */
function LauncherKeysRow() {
  const keys = useLauncherKeys();
  const off = useLauncherOff();
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!listening) return;
    // The current keys let go of, so pressing them again is heard here too.
    void setKeys(null).catch(() => {});
    let chose = false;
    const stop = () => setListening(false);
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopImmediatePropagation(); // not the window's own keys (⌘F, ⌘,...)
      if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.metaKey) return stop();
      const got = keysOf(e);
      if (got === null) return;
      if (got === "no modifier") return setError(isMac ? t("Include ⌘, ⌃ or ⌥.") : t("Include Ctrl, Alt or Win."));
      chose = true;
      setListening(false);
      void chooseLauncherKeys(got).then(() => setError(null), (err) => {
        setError(t("These keys can't be used (another app may have them): {why}", { why: friendly(String((err as Error)?.message ?? err)) }));
        void restoreKeys().catch(() => {});
      });
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("blur", stop);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("blur", stop);
      if (!chose) void restoreKeys().catch(() => {}); // stopped without new keys: the old ones again
    };
  }, [listening, keys]);
  return (
    <Row
      label={t("Quick search shortcut")}
      hint={
        <>
          {off ? t("Turned off: the keys are left to other apps. The sidebar's Search still opens the search window.")
            : t("Press this in any app to open the search window. Click it, then press new keys to change it.")}
          {error && <span className="mt-1 block text-danger">{error}</span>}
        </>
      }
    >
      <span className="flex items-center gap-3">
        {keys && !listening && !off && (
          <button onClick={() => void chooseLauncherKeys("").then(() => setError(null), () => {})} className="text-xs text-accent hover:underline">
            {t("Reset")}
          </button>
        )}
        <button
          disabled={off}
          onClick={() => (setError(null), setListening(!listening))}
          className={`min-w-24 rounded border px-2 py-0.5 text-xs disabled:opacity-40 ${listening ? "border-accent bg-selected text-accent" : "border-line bg-chip hover:border-fg-soft"}`}
        >
          {listening ? t("Press keys…") : keysLabel(keys)}
        </button>
        <Toggle on={!off} disabled={listening} onChange={(on) => void turnLauncherKeys(on).then(() => setError(null), (err) =>
          setError(t("These keys can't be used (another app may have them): {why}", { why: friendly(String((err as Error)?.message ?? err)) })))} />
      </span>
    </Row>
  );
}
