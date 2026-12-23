// Getting to the app: signing in, finding a sync folder that went missing, choosing the courses,
// then Ed and Gradescope if a course that syncs uses one, and last, when setting up for the first
// time, linking an AI app (or not) and what it may read.
// One flow, a stack of screens: going on pushes the next, Back pops back to the one before (there
// is one only if the stack has one). Where it starts comes from the backend (`firstScreen`), or
// from switching account in Settings (`switchAccount`: signed out first, so there's no way back);
// after that the flow knows where it's been.
import { useEffect, useState } from "react";
import * as api from "../lib/api";
import { t } from "../lib/i18n";
import { ChoosePermissions, LinkAssistants } from "./Assistants";
import { ChooseCourses } from "./ChooseCourses";
import { MissingFolderPage } from "./MissingFolder";
import { OtherSites } from "./OtherSites";
import { SignInForm, type Progress } from "./SignIn";
import { Welcome } from "./Welcome";

export type Screen =
  | { kind: "sign in"; progress?: Partial<Progress>; another?: boolean } // (as far as it got; switching account)
  | { kind: "missing"; root: string } // the sync folder isn't where it was
  | { kind: "courses" } // a folder that never synced: which courses sync
  | { kind: "sites"; ed: string[]; gradescope: string[] } // the courses whose menus have Ed, Gradescope: read them too?
  | { kind: "assistants"; linked?: boolean } // the AI apps here, to link now or skip (one was: on coming back)
  | { kind: "permissions" }; // one was linked: what AI apps may read

/** Where to start, as the backend has it; null: nothing to do, on to the app. */
export function firstScreen(h: { set_up: boolean; folder_missing: boolean; choosing: boolean; root: string | null }): Screen | null {
  if (!h.set_up) return { kind: "sign in" };
  if (h.folder_missing) return { kind: "missing", root: h.root ?? "" };
  if (h.choosing) return { kind: "courses" };
  return null;
}

// Switching account: Settings signs out, then the window shows the flow (App.tsx listens). An event on
// the window, not a list here: a module reloaded while developing would start a list of its own.
const SWITCH = "switch-account";
export function onSwitchAccount(f: (start: Screen[]) => void) {
  const listener = (e: Event) => f((e as CustomEvent<Screen[]>).detail);
  window.addEventListener(SWITCH, listener);
  return () => window.removeEventListener(SWITCH, listener);
}
export function switchAccount(account: { root: string | null; base_url: string | null }) {
  const start: Screen[] = [{
    kind: "sign in", another: true,
    progress: { root: account.root ?? undefined, url: account.base_url?.replace(/^https:\/\//, "") },
  }];
  window.dispatchEvent(new CustomEvent(SWITCH, { detail: start }));
}

// A flow in the window is kept until it's done: changing the language reloads the page.
const KEPT = "setup";
export function keptFlow(): Screen[] | null {
  try {
    const got = JSON.parse(sessionStorage.getItem(KEPT) ?? "null") as Screen[] | null;
    return Array.isArray(got) && got.length ? got : null;
  } catch {
    return null;
  }
}
function keep(stack: Screen[] | null) {
  try {
    if (stack) sessionStorage.setItem(KEPT, JSON.stringify(stack));
    else sessionStorage.removeItem(KEPT);
  } catch { /* (then a reload starts it over) */ }
}

export function Setup({ start, onFinish }: {
  start: Screen[];
  onFinish: () => void; // set up: on to the app
}) {
  const [stack, setStack] = useState(start);
  const here = stack[stack.length - 1];
  useEffect(() => keep(stack), [stack]);

  const finish = () => {
    keep(null);
    onFinish();
  };
  const back = stack.length > 1 ? () => setStack((s) => s.slice(0, -1)) : undefined;
  // Signed in, or the folder found or started over: the courses next if it never synced.
  const next = () =>
    void api.health().then((h) => (h.choosing ? setStack((s) => [...s, { kind: "courses" }]) : finish()), finish);
  // Last, the AI apps found here, if any. Not when switching account: they read whatever's synced
  // here, whose ever it is.
  const switching = stack[0].kind === "sign in" && stack[0].another;
  const last = () =>
    void api.assistants().then(
      (apps) => (!switching && apps.some((a) => a.installed) ? setStack((s) => [...s, { kind: "assistants" }]) : finish()),
      finish,
    );
  // The courses chosen (their first sync is under way): Canvas is asked whether any has Ed or
  // Gradescope in its menu, and one that isn't read yet is offered. (Can't tell: not offered.)
  const sites = () =>
    void api.courseMenus().then((m) => {
      const [ed, gradescope] = [m.ed, m.gradescope].map((x) => (x.on ? [] : x.courses.map((c) => c.label)));
      if (ed.length || gradescope.length) setStack((s) => [...s, { kind: "sites", ed, gradescope }]);
      else last();
    }, last);
  const progress = (p: Progress) =>
    setStack((s) => s.map((x, i) => (i === s.length - 1 && x.kind === "sign in" ? { ...x, progress: p } : x)));

  if (here.kind === "missing") return <MissingFolderPage root={here.root} onDone={next} />;
  const another = here.kind === "sign in" && here.another;
  const title = here.kind === "permissions" ? t("What can AI apps read?")
    : here.kind === "assistants" ? t("Link an AI app?")
    : here.kind === "sites" ? (!here.gradescope.length ? t("Bring in Ed Discussion?") : !here.ed.length ? t("Bring in Gradescope?") : t("Bring in Ed and Gradescope?"))
    : here.kind === "courses" ? t("Choose the courses to sync") : another ? t("Switch account or school") : t("Connect to Canvas");
  const body = here.kind === "permissions" ? <ChoosePermissions onDone={finish} onBack={back} />
    // (No way back from linking: the courses are syncing. Linked one: what it may read is next.)
    : here.kind === "assistants"
      ? <LinkAssistants was={here.linked} onDone={(linked) => (linked
          ? setStack((s) => [...s.slice(0, -1), { kind: "assistants", linked: true }, { kind: "permissions" }])
          : finish())} />
    // (No way back from this one either.)
    : here.kind === "sites" ? <OtherSites ed={here.ed} gradescope={here.gradescope} onDone={last} />
    : here.kind === "courses" ? <ChooseCourses submitLabel={t("Start syncing")} onDone={sites} onBack={back} />
    : <SignInForm another={another} seed={here.progress} onProgress={progress} onDone={next} />;
  // (One Welcome for all of them: going from one to the next, its box glides.)
  return <Welcome title={title}>{body}</Welcome>;
}
