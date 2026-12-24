// Talks to the Python backend (`canvas serve`) that the shell starts for us.
import { invoke } from "@tauri-apps/api/core";
import type { Mode } from "./appearance";
import type { LangPref } from "./i18n";
import { slots } from "./slots";
import type { Rendition } from "./stream";
import type { Placed, Shown, ViewName } from "./things";
import type { Watched } from "./watched";

export type Kind = "file" | "page" | "assignment" | "announcement" | "syllabus" | "post" | "recording"; // (post: on Ed; recording: on Kaltura)

export interface Hit {
  kind: Kind;
  course_id: number;
  course: string;
  title: string;
  path: string | null;
  url: string | null;
  date: string | null;
  snippet: { text: string; match: boolean }[];
  match: "name" | "content" | "meaning"; // name: title or folder matched; content: only the text inside; meaning: what it means (meaning.py)
  doc_id: string | null; // pages, assignments, announcements, syllabus: which one
  source: "canvas" | "ed" | "kaltura" | "gradescope"; // where it came from
}

export type DocKind = "announcement" | "assignment" | "page" | "syllabus" | "post" | "recording"; // (post: on Ed; recording: on Kaltura)

/** Where you are with an assignment. null: Canvas can't tell (handed in on Gradescope, on paper…). */
export type SubmissionStatus = "graded" | "submitted" | "missing" | "excused" | "unsubmitted" | null;

/** An announcement / assignment / page / syllabus, as listed. */
export interface ItemSummary {
  kind: DocKind;
  id: string;
  title: string;
  url: string | null; // on Canvas, relative to the site; from elsewhere (Ed), in full
  date: string | null; // posted / due / updated
  source?: "ed" | "kaltura" | "gradescope"; // from Ed, Kaltura or Gradescope, not Canvas
  new: boolean; // arrived since you last looked, and you haven't opened (or read / handed in on Canvas)
  author?: string | null;
  preview?: string;
  due_at?: string | null;
  unlock_at?: string | null;
  lock_at?: string | null;
  points?: number | null;
  submission_types?: string[];
  front_page?: boolean;
  // assignments: your submission, and its grade once posted
  grading_type?: string | null; // points / percent / letter_grade / gpa_scale / pass_fail / not_graded
  status?: SubmissionStatus;
  late?: boolean;
  submitted_at?: string | null;
  graded_at?: string | null;
  score?: number | null;
  grade?: string | null;
  tool?: { assignment_id: number; name: string | null }; // handed in on an external tool (Gradescope…)
  gradescope?: { url: string | null }; // Canvas's, and on Gradescope too: where it is there (what it knows is in the rest)
  graded?: string; // one opened, on Gradescope: how it was graded there, as HTML ("": not known, or nothing to say)
  ed?: EdInfo; // from Ed: where it is there, who wrote it, how it's going
  duration?: number | null; // a recording: how long it is, in seconds
  transcript?: boolean; // a recording: whether what's said in it is written down
  posters?: (string | null)[]; // a recording: the picture in its video's place until that's there, and in its second's
  pictures?: string[]; // a recording: its picture in a list, and its second video's (lib/pictures.ts)
  looks?: string[]; // a recording of two videos: more pictures of the first, which may have nothing in it
  watched?: Watched | null; // a recording: how far into it you are (null: not begun)
}

/** An announcement or post on Ed, as the app knows it (see ed.py: document). */
export interface EdInfo {
  number: number | null; // #12 in its course
  type: string; // post, question, announcement
  category: string;
  subcategory: string;
  pinned: boolean;
  megathread: boolean;
  private: boolean;
  answered: boolean;
  staff_answered: boolean;
  replies: number;
  watched: boolean;
  starred: boolean;
  staff: boolean; // written by the course's staff
  anonymous: boolean;
}

/** An answer or comment on Ed, and the comments on it. */
export interface Reply {
  id: number;
  answer: boolean;
  author: string | null; // null: anonymous
  staff: boolean;
  endorsed: boolean;
  date: string | null;
  html: string;
  replies: Reply[];
}

/** An external tool in the course's menu (Gradescope, Ed, Zoom…). */
export interface Tool {
  id: number;
  label: string | null;
  url: string | null; // its page on Canvas
}

/** Which tool to open, and from where. */
export type LaunchTarget =
  | { tool_id: number }
  | { module_item_id: number }
  | { assignment_id: number }
  | { url: string }; // a tool's launch URL

/** Your grade in a course as Canvas computes it. current: graded work only; final: the rest counts as 0. */
export interface Total {
  current_score: number;
  current_grade: string | null;
  final_score: number | null;
  final_grade: string | null;
}

export interface Grades {
  total: Total | null; // null: the course doesn't show one
  assignments: ItemSummary[];
}

export interface NewCounts {
  announcements: number;
  assignments: number;
  pages: number;
  files: number;
  ed: number; // (its announcements too, so they count in two views)
  recordings: number;
  total: number; // everything new in the course, once each
}

/** One in full: its HTML, and local copies of the Canvas files it refers to. */
export interface Item extends ItemSummary {
  html: string;
  cues: [number, string][] | null; // a recording's transcript: seconds in, what's said (null: not a recording)
  replies: Reply[] | null; // on Ed: its answers and comments (null: not fetched yet)
  files: Record<string, { path: string; name: string }>;
  attachments: { id: number; name: string; path: string | null }[];
}

/** One entry in a module, and where clicking it leads. */
export interface ModuleItem {
  id: number | null;
  type: "File" | "Page" | "Assignment" | "Quiz" | "Discussion" | "ExternalUrl" | "ExternalTool" | "SubHeader" | string;
  title: string;
  indent: number;
  done: boolean; // a completion requirement you've met
  new: boolean;
  file?: string; // the local copy
  doc?: { kind: DocKind; id: string }; // shown in the app
  external?: string; // a web link
  tool?: { module_item_id: number; name: string | null }; // an external tool
  url?: string; // on Canvas
  deleted?: boolean; // a file you deleted
  due_at?: string | null;
}

export interface Module {
  id: number;
  name: string;
  position: number;
  unlock_at: string | null;
  state: string | null; // Canvas's: locked / unlocked / started / completed
  folder: string | null; // its folder in Files, if there is one
  current: boolean; // has the newest upload or the next deadline
  items: ModuleItem[];
}

export interface Overview {
  upcoming: ItemSummary[];
  announcements: ItemSummary[];
  ed: ItemSummary[]; // on Ed: what's pinned, then announcements and what staff posted
  new_files: { file_id: number; path: string; name: string; date: string | null; new: boolean; updated: boolean }[];
  grades: { total: Total | null; recent: ItemSummary[] };
  tools: Tool[];
  current_modules: Module[]; // this week's (newest upload, next deadline)
  new: NewCounts;
  counts: {
    modules: number; announcements: number; assignments: number; pages: number; ed: number; recordings: number; files: number;
    syllabus: boolean;
    grades: boolean;
  };
}

export interface Course {
  id: number;
  name: string;
  code: string;
  display_code: string;
  term: string | null;
  dir: string; // where its files are (an implementation detail the UI mostly keeps to itself)
  label: string; // what to call it: the name you gave it, else its course code
  renamed: boolean;
  term_label: string | null; // the term, as you named it
  source_dirs: Partial<Record<"files" | "modules" | "attachments", string>>; // where what's from each part of Canvas goes
  new: number; // things in it you haven't opened yet
  new_in: NewCounts; // and in each of its views
  icon: { icon?: string; color?: string; emoji?: string } | null; // chosen; null: the app picks one
  hidden: boolean; // you hid it: not in the sidebar's terms, search or what's new
  excluded: boolean; // not synced
}

export interface Entry {
  name: string;
  path: string;
  type: "dir" | "file";
  size: number | null;
  mtime: number | null;
  file_id: number | null;
  course_id: number | null;
  url: string | null;
  link: string | null;
  states: string[];
  deleted: boolean;
  changes: number; // dirs: files below that restore can undo
  modified_inside: number; // dirs: files below you changed
  deleted_inside: number; // dirs: files below you deleted
  skipped: boolean; // in (dirs: or is) a folder you deleted or stopped syncing; Canvas's new files don't come here
  new: "new" | "updated" | null; // files: arrived (or came in a new version) since you last opened it
  new_inside: number; // dirs: new files below
  renamed_from: string | null; // dirs: its name on disk, if `name` is one you gave it
}

export interface FileStatus {
  path: string | null;
  file_id: number;
  course_id: number;
  states: string[];
}

/** A course's places: its tabs, its overview's cards, its Tools and links (links); each with all it
 * holds, in order. `own`: arranged for the course (else it follows the default). */
export type Place = "tabs" | "overview" | "links";
export interface CourseLayout {
  tabs: Placed[];
  overview: Placed[];
  links: Placed[];
  own: Record<Place, boolean>;
}

export const courseLayout = (course: number) => api<CourseLayout>(`/courses/${course}/layout`);
/** One of a course's places as it should be (its own things it leaves out come back). */
export const arrangeCourse = (course: number, place: Place, entries: Shown[]) =>
  put<CourseLayout>(`/courses/${course}/layout/${place}`, { entries });
export const note = (course: number, id: string) => api<{ text: string }>(`/courses/${course}/notes/${id}`);
export const saveNote = (course: number, id: string, text: string) => put<{ text: string }>(`/courses/${course}/notes/${id}`, { text });

/** A term, course, folder or file: what a sync or restore applies to. */
export interface Scope {
  paths?: string[];
  file_ids?: number[];
}

export interface SyncState {
  phase: "idle" | "checking" | "downloading" | "indexing" | "done" | "failed";
  scope: string[];
  running: boolean;
  total: number;
  done: number;
  current: string;
  changes: Record<string, number>;
  errors: string[]; // why it failed (phase "failed"), as the backend says it
  failed?: { path: string; error: string }[]; // files that didn't sync (the rest did)
  warnings: string[]; // what couldn't be read this time (tried again next time)
  finished_at: string | null;
  last_synced?: string | null; // when a sync last finished, this run of the app or before
  ed_error: EdError | null; // Ed went wrong (the rest synced anyway)
  gradescope_error: string | null; // Gradescope did, or is being left alone (errors.ts: gradescopeSaying)
  expired?: boolean; // Canvas no longer takes the token or the browser sign-in
}

/** The app's preferences (this computer's), and which courses the sync folder syncs. */
export interface Prefs {
  language: LangPref;
  appearance: Mode; // light, dark, or as the system is
  color_scheme: string; // a scheme's id (schemes.ts)
  auto_sync: number; // minutes between automatic syncs; 0: off
  sync_on_launch: boolean;
  launcher_key: string; // what opens the search window (launcherKeys.ts); "": the usual
  launcher_off: boolean; // those keys aren't taken from the system
  select?: "active" | "favorites"; // (once an account is set up)
}

export interface AccountInfo {
  set_up: boolean; // false: show the sign-in
  signed_in: boolean; // a token or a browser sign-in is saved
  auth: "token" | "session" | null; // which (session: signed in in the app's Canvas window)
  base_url: string | null;
  root: string | null; // the sync folder
  user: string | null; // your name on Canvas
}

interface Backend {
  port: number;
  token: string;
}

let backend: Promise<Backend> | null = null;

function getBackend(): Promise<Backend> {
  if (!backend) {
    backend = invoke<Backend>("backend").catch((e) => {
      backend = null; // let the next call try again
      throw new Error(String(e));
    });
  }
  return backend;
}

/** What the backend said no with, and its HTTP status (404: not there). */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

// The sync folder went missing (moved, renamed or deleted while the app runs): any call can be
// the first to find out. The window then asks where it went (App.tsx).
const MISSING = "sync folder missing";
const folderGone = new Set<() => void>();
export const onFolderMissing = (f: () => void) => (folderGone.add(f), () => void folderGone.delete(f));
export const isFolderMissing = (e: unknown) => e instanceof ApiError && e.message === MISSING;

// What the backend goes to the network for before it answers (a recording's videos, from Kaltura;
// an Ed thread's replies; an image on another site) can take a long time. A few of those at once
// used to hold every connection the web view keeps to the backend, and everything else waited
// behind them: a course's page said Loading… for as long, though all it needed was here. So they
// go two at a time (with the pictures of files, components/Thumb.tsx, that leaves the rest a
// connection, always), and take a `signal`: left behind (the page moved on), they're let go of.
// A page's pictures are a sort of their own (`PICTURES`): a document takes its turn with them,
// and isn't behind every picture of a page that has many.
const afar = slots(2);
const PICTURES = "pictures";

/** A request to the backend, as this app (it takes no one else's). */
async function request(path: string, init?: RequestInit): Promise<Response> {
  const { port, token } = await getBackend();
  return fetch(`http://127.0.0.1:${port}/api${path}`, { ...init, headers: { Authorization: `Bearer ${token}`, ...init?.headers } });
}

/** What the backend answers (JSON); an ApiError if it says no. */
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await request(path, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    if (res.status === 409 && body.detail === MISSING) folderGone.forEach((f) => f());
    throw new ApiError(body.detail ?? `${res.status} ${res.statusText}`, res.status);
  }
  return res.json();
}
function post<T>(path: string, body: unknown) {
  return api<T>(path, { method: "POST", body: JSON.stringify(body) });
}
function put<T>(path: string, body: unknown) {
  return api<T>(path, { method: "PUT", body: JSON.stringify(body) });
}
/** What a path answers with (an image), as an object URL; null if it has none. */
async function blob(path: string, signal?: AbortSignal): Promise<string | null> {
  const res = await request(path, { signal });
  return res.ok ? URL.createObjectURL(await res.blob()) : null;
}

export function search(
  q: string,
  opts: { limit?: number; courses?: number[]; kinds?: Kind[]; namesOnly?: boolean; under?: string } = {},
): Promise<Hit[]> {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 50) });
  if (opts.namesOnly) params.set("names_only", "true");
  if (opts.under) params.set("under", opts.under); // only files in this folder
  for (const c of opts.courses ?? []) params.append("course", String(c));
  for (const k of opts.kinds ?? []) params.append("kind", k);
  return api(`/search?${params}`);
}

/** Something search can go to by name (src/canvas_sync/catalog.py): a thing, what Canvas or the
 * sync folder calls it (`name`; null: what the app names), a name you gave it (`title`), the
 * other names it answers to, the course it's in; when it's from, and for an assignment when it's
 * due and where you are with it. `canvas_url`: where it is on Canvas. */
export type CatalogEntry = Shown & {
  name: string | null;
  title: string;
  aliases: string[];
  in_course: number | null;
  term?: string; // a course's
  keys?: string[]; // a course's words: what it is as one word in a query ("cs70", "53"; see query.ts)
  date?: string | null;
  due?: string | null;
  status?: SubmissionStatus;
  text?: string; // a note's first line
  canvas_url?: string; // where it is on Canvas, if anywhere (a link, a note, a smart folder: nowhere); in full when it's elsewhere: Ed
  source?: "ed" | "kaltura" | "gradescope"; // a document from Ed, Kaltura or Gradescope
};
/** What you open: how often and when last, by thingKey; and what you'd typed in search for what. */
export interface Usage {
  opened: Record<string, { count: number; last: string }>;
  picks: { query: string; key: string; count: number; last: string }[];
}
/** Everything search can go to by name, what words stand for ("mt": midterm; the index's, and
 * yours), and what you open. */
export const catalog = () => api<{ things: CatalogEntry[]; abbreviations: Record<string, string[]>; folder_titles: Record<string, string> } & Usage>("/catalog");
/** Search as you type, in the index: `q` only words to find (the app read the courses, kinds and
 * times out of what was typed: lib/query.ts), narrowed to `courses`, `kinds`, `since` up to `until`,
 * files `under` a folder. */
export interface FoundInText {
  hits: Hit[];
  corrected: Record<string, string>; // words taken for others, misspelled ("midtrem": midterm)
}
export function find(q: string, opts: { courses?: number[]; kinds?: Kind[]; source?: "ed"; since?: string; until?: string; under?: string; limit?: number } = {}): Promise<FoundInText> {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 40) });
  if (opts.under !== undefined) params.set("under", opts.under); // only files in this folder ("": any)
  for (const c of opts.courses ?? []) params.append("course", String(c));
  for (const k of opts.kinds ?? []) params.append("kind", k);
  if (opts.source) params.set("source", opts.source);
  if (opts.since) params.set("since", opts.since);
  if (opts.until) params.set("until", opts.until);
  return api<FoundInText>(`/find?${params}`);
}
/** It was opened (having typed `query` in search): what you open most, and lately, comes first. */
export const noteOpened = (key: string, query = "") => void post("/opened", { key, query }).catch(() => {});

export const courses = () => api<Course[]>("/courses");
export const overview = (course: number) => api<Overview>(`/courses/${course}/overview`);
export const modules = (course: number) => api<Module[]>(`/courses/${course}/modules`);
export const items = (course: number, kind: DocKind) => api<ItemSummary[]>(`/courses/${course}/items?kind=${kind}`);
/** Everything a course has on Ed, as Ed lists it, each the kind it is. */
export const edItems = (course: number) => api<ItemSummary[]>(`/courses/${course}/ed`);
/** One in full. Opening it marks it seen. */
export const item = (course: number, kind: DocKind, id: string, signal?: AbortSignal) => {
  const ask = () => api<Item>(`/courses/${course}/items/${kind}/${encodeURIComponent(id)}`, { signal });
  // (One on Ed comes with its replies, fetched; an assignment may come with how it was graded on Gradescope.)
  return id.startsWith("ed-") || kind === "assignment" ? afar(ask, signal) : ask();
};
/** What playing a recording takes (lib/recordings.ts keeps it a while: the addresses last a day).
 * `videos`: its video, then its second's, if it has one (the screen beside the camera); `previews`:
 * for the seek bar. */
export type RecordingMedia = {
  videos: Rendition[][]; // each in the qualities it comes in, the smallest first (size: bytes; 0: not said)
  auto: (string | null)[]; // for each of `videos`: where it's streamed in all of them (null: it isn't)
  previews: (string | null)[]; // for each of `videos`: an image of `slices` pictures of it, start to end, side by side
  slices: number;
  posters: (string | null)[]; // for each of `videos`: the picture in its place until it's there
};
/** `fresh`: what it last said didn't play. */
export const recordingVideo = (course: number, id: string, { signal, fresh = false }: { signal?: AbortSignal; fresh?: boolean } = {}) =>
  afar(() => api<RecordingMedia>(`/courses/${course}/recordings/${encodeURIComponent(id)}/video${fresh ? "?fresh=true" : ""}`, { signal }), signal);
/** A recording's captions, line by line: [from, to (seconds in), what's said] (none: it has none). */
export const recordingCaptions = (course: number, id: string, signal?: AbortSignal) =>
  afar(() => api<[number, number, string][]>(`/courses/${course}/recordings/${encodeURIComponent(id)}/captions`, { signal }), signal);
export const recordingWatched = (course: number, id: string, w: Watched) => put(`/courses/${course}/recordings/${encodeURIComponent(id)}/watched`, w);
/** A recording's videos on their way to files. */
export type DownloadState = { state: "running" | "done" | "failed" | "stopped"; done: number; total: number; error: string | null; paths: string[] };
/** Start fetching a recording's videos (`videos`: 0 its own, 1 its other stream) at a quality to
 * the file you chose (the second goes beside it, " (2)"). */
export const downloadRecording = (course: number, id: string, path: string, height: number, videos: number[]) =>
  post<{ id: string; paths: string[] }>(`/courses/${course}/recordings/${encodeURIComponent(id)}/download`, { path, height, videos });
/** A recording's downloads the backend has running (or that ended since it was last asked). */
export const recordingDownloads = (course: number, recording: string) =>
  api<(DownloadState & { id: string })[]>(`/courses/${course}/recordings/${encodeURIComponent(recording)}/downloads`);
export const downloadState = (id: string) => api<DownloadState>(`/downloads/${id}`);
export const stopDownload = (id: string) => api<{ ok: boolean }>(`/downloads/${id}`, { method: "DELETE" });
/** Write a recording's transcript to a file you chose: as text, or as SRT (with its times). */
export const saveTranscript = (course: number, id: string, path: string, format: "txt" | "srt", signal?: AbortSignal) => {
  const ask = () => api<{ path: string }>(`/courses/${course}/recordings/${encodeURIComponent(id)}/transcript`, { method: "POST", body: JSON.stringify({ path, format }), signal });
  return format === "srt" ? afar(ask, signal) : ask(); // (with its times, it's asked of Kaltura)
};
export const grades = (course: number) => api<Grades>(`/courses/${course}/grades`);
/** Mark new files seen: these, and those in these folders ("": all of them). */
export const markPathsSeen = (files: string[], folders: string[] = []) => post("/seen/paths", { files, folders });
/** Where the files not opened yet are. */
export const newFiles = () => api<string[]>("/new/files");
/** The views that count what's new in them. */
export type NewsView = Exclude<keyof NewCounts, "total">;
/** Mark everything new in a course as seen (or only what's in one of its views). */
export const markSeen = (course: number, of?: NewsView) => post<NewCounts>(`/courses/${course}/seen`, { views: of ? [of] : null });

/** An image in a page (needs the Canvas login, or is on another site), as an object URL. */
export const media = (url: string, signal?: AbortSignal) => afar(() => blob(`/media?${new URLSearchParams({ url })}`, signal), signal, PICTURES);
/** `choosing`: signed in to a folder that has never synced, so which courses sync is asked first.
 * `folder_missing`: the sync folder isn't where it was (`root`). */
export const health = () =>
  api<{ root: string | null; canvas: string | null; set_up: boolean; choosing: boolean; folder_missing: boolean; version: string }>("/health");
export const status = () => api<FileStatus[]>("/status");
/** A folder's contents. Asked for again at the same moment (React runs effects twice in
 * development), it's one request. */
export function tree(path: string): Promise<Entry[]> {
  let p = listing.get(path);
  if (!p) {
    listing.set(path, (p = api<Entry[]>(`/tree?${new URLSearchParams({ path })}`)));
    setTimeout(() => listing.delete(path)); // (later asks, after a change, go to the backend)
  }
  return p;
}
const listing = new Map<string, Promise<Entry[]>>();

export const syncState = () => api<SyncState>("/sync");
export const startSync = (scope: Scope = {}) => post<SyncState>("/sync", scope);

export const restorePreview = (scope: Scope) => post<{ files: FileStatus[] }>("/restore", { ...scope, dry_run: true });
export const restore = (scope: Scope) => post<{ restored: string[] }>("/restore", scope);

/** Favorites, in order (smart folders are searches there). */
export const favorites = () => api<Placed[]>("/favorites");
export const arrangeFavorites = (entries: Shown[]) => put<Placed[]>("/favorites", { entries });
/** What's pinned to the top of its lists, in every course; and a course's, as they should be. */
export const pins = () => api<Placed[]>("/pins");
export const arrangePins = (course: number, entries: Shown[]) => put<unknown>(`/courses/${course}/layout/pins`, { entries });

/** How the sidebar is arranged: terms (by Canvas's name for them) and courses, in order. */
export interface SidebarOrder {
  terms: string[];
  courses: number[];
}
export const sidebarOrder = () => api<SidebarOrder>("/sidebar");
/** What the app calls a course, or a term (by its name on Canvas); "": its own name. The folder stays as it is. */
export const setCourseTitle = (course: number, title: string) => put<void>(`/courses/${course}/title`, { title });
export const setTermTitle = (term: string, title: string) => put<void>("/terms/title", { term, title });
/** A course's icon: {icon, color}, {emoji}, {icon: "none"}; null: the app's pick. */
export const setCourseIcon = (course: number, icon: { icon?: string; color?: string; emoji?: string } | null) =>
  post<{ icon: Course["icon"] }>(`/courses/${course}/icon`, icon ?? {});
/** The same for several courses (a whole term). */
export const hideCourses = (courses: number[], hidden: boolean, syncing?: boolean) =>
  post<{ hidden: number[]; excluded: number[] }>("/courses/hide", { courses, hidden, syncing: syncing ?? null });
/** Hide a course (syncing: false also stops syncing it), or show it again (syncing: true resumes). */
export const hideCourse = (course: number, hidden: boolean, syncing?: boolean) =>
  post<{ hidden: boolean; excluded: boolean }>(`/courses/${course}/hide`, { hidden, syncing: syncing ?? null });
/** One of your courses on Canvas, to choose whether it syncs (dates are ISO, or null). */
export interface CourseChoice {
  id: number;
  code: string;
  name: string;
  label: string;
  term: string | null;
  term_start: string | null;
  term_end: string | null;
  start_at: string | null;
  end_at: string | null;
  favorite: boolean;
  syncing: boolean; // syncs now
}
/** Your courses on Canvas (asks it). `chosen`: which sync was chosen before (not just `select`). */
export const courseChoice = () =>
  api<{ select: Prefs["select"]; chosen: boolean; courses: CourseChoice[] }>("/courses/choice");
/** Ed or Gradescope: whether it's read already, and the courses that sync whose menu has it. */
export interface InMenus { on: boolean; courses: { id: number; label: string }[] }
/** Both, asked of Canvas now (while setting up, before anything has synced). */
export const courseMenus = (signal?: AbortSignal) =>
  afar(() => api<{ ed: InMenus; gradescope: InMenus }>("/courses/menus", { signal }), signal);
/** Which courses sync; the first choice starts the first sync. */
export const chooseCourses = (sync: number[], skip: number[]) => put<SyncState>("/courses/choice", { sync, skip });
export const arrangeSidebar = (order: Partial<SidebarOrder>) => post<SidebarOrder>("/sidebar", order);

export interface DeletePreview {
  canvas_files: number;
  own_files: number;
  folders: string[];
  canvas_folders: string[];
}

export const deletePreview = (paths: string[]) => post<DeletePreview>("/delete", { paths, dry_run: true });
/** To the Trash; files from Canvas aren't downloaded again (and can be restored). */
export const deletePaths = (paths: string[], stopSyncingFolders: boolean) =>
  post<{ deleted: string[] }>("/delete", { paths, stop_syncing_folders: stopSyncingFolders });
/** Keep the files, as your own; stop syncing them (and new files in the folders). */
export const untrack = (paths: string[]) => post<{ files: number }>("/untrack", { paths });
export const track = (paths: string[]) => post<{ files: number }>("/track", { paths });

/** What the app calls a folder (on disk it keeps its name); "": its own name. */
export const rename = (path: string, name: string) => post<{ ok: boolean }>("/rename", { path, name });
export const folderTitles = () => api<Record<string, string>>("/folder-titles");

/** A JPEG preview as an object URL, or null if the file has none. */
export const thumb = (path: string, size: number) => blob(`/thumb?${new URLSearchParams({ path, size: String(size) })}`);

export function openPath(path: string, how: { reveal?: boolean; preview?: boolean } = {}) {
  return post<unknown>("/open", { path, ...how });
}

/** A file was seen in the app itself (in Quick Look): mark it seen. */
export const sawFile = (path: string) => post("/open", { path, seen: true });

/** A page on Canvas (relative to the site), or anywhere on the web (in full: Ed's). */
export function openUrl(url: string) {
  if (/^https?:\/\//.test(url)) return openExternal(url);
  return post<unknown>("/open", { url });
}

/** Open an external tool in the browser, signed in where Canvas allows (else its page on Canvas). */
export const launch = (course: number, target: LaunchTarget) =>
  post<{ opened: string; signed_in: boolean }>("/launch", { course_id: course, ...target });

/** A link to anywhere on the web, in the browser. */
export function openExternal(url: string) {
  return post<unknown>("/open", { external: url });
}

let canvasBase: Promise<string | null> | null = null;
/** The Canvas site's address, e.g. https://bcourses.berkeley.edu */
export const canvasSite = () => (canvasBase ??= health().then((h) => h.canvas));

/** Searching by meaning (src/canvas_sync/meaning.py): on or not, its model downloaded or not, what's
 * being done to get it ready, and how much of the index it has (items, covered). */
export interface MeaningState {
  on: boolean;
  model: boolean;
  phase: "idle" | "downloading" | "indexing" | "failed";
  done: number; // bytes downloaded, or items done
  total: number;
  error: string;
  items?: number;
  covered?: number;
}
/** How an AI assistant starts `canvas mcp` (src/canvas_sync/agent.py): this app's backend. */
export const mcpCommand = () => api<{ command: string; args: string[] }>("/mcp");
/** An AI app that can use `canvas mcp` (src/canvas_sync/assistants.py), by what's installed in it:
 * `package`, a file Canvas Sync hands over. `opens`: opening the file is the app asking whether to
 * install it; otherwise it's added in the app. `old`: an older version added itself to the app's
 * config file, and that entry is still there. */
export interface Assistant {
  id: string;
  name: string;
  installed: boolean;
  package: string;
  opens: boolean;
  old: boolean;
}
/** What taking the old entry out would change in the app's config file: our entry, as the file has it. */
export interface AssistantPreview {
  path: string;
  key: string; // where servers are in the file
  removed: string | null;
  backup: string | null; // where the file is kept first
}
export const assistants = () => api<Assistant[]>("/assistants");
/** An AI app that has started `canvas mcp`, as the server noted itself (nothing of the AI app's is
 * read): what it said it's called, when it connected and last asked for something, whether it's
 * running now, and whether it's this copy of Canvas Sync it started (`here`). */
export interface AssistantLink {
  client: string;
  version: string | null;
  connected_at: string | null;
  used_at: string | null;
  running: boolean;
  here: boolean;
}
/** Who's linked: of the apps `assistants` lists (by id; one that never started it isn't there),
 * and others. */
export const assistantLinks = () => api<{ apps: Record<string, AssistantLink>; others: AssistantLink[] }>("/assistants/links");
/** What AI apps may read (src/canvas_sync/access.py), every one of them alike: the views that can
 * be withheld, in the order to list them, and those that are; the courses that aren't shared, all
 * of each (withheld; or hidden, and not shared all the same). */
export interface AssistantAccess {
  views: ViewName[];
  withheld: ViewName[];
  courses: number[];
  folder: boolean; // they're told where the sync folder is on this computer
}
export const assistantAccess = () => api<AssistantAccess>("/assistants/access");
/** (What's left out stays as it is.) */
export const setAssistantAccess = (changes: { withheld?: ViewName[]; courses?: number[]; folder?: boolean }) =>
  put<AssistantAccess>("/assistants/access", changes);
/** Puts the app's package in Downloads. `opened`: in the app, which asks; else it's shown there. */
export const assistantPackage = (id: string) =>
  api<{ path: string; opened: boolean }>(`/assistants/${id}/package`, { method: "POST" });
export const assistantPreview = (id: string) => api<AssistantPreview>(`/assistants/${id}/preview`);
export const removeAssistant = (id: string) => api<Assistant[]>(`/assistants/${id}`, { method: "DELETE" });
export const meaning = () => api<MeaningState>("/meaning");
export const setMeaning = (on: boolean) => post<MeaningState>("/meaning", { on });
export const prefs = () => api<Prefs>("/prefs");
export const setPrefs = (changes: Partial<Prefs>) => post<Prefs>("/prefs", changes);
export const account = () => api<AccountInfo>("/account");
/** Whether the saved token still works (asks Canvas). */
export const checkAccount = () => api<{ ok: boolean; user?: string; error?: string }>("/account/check");
/** What signs in to Canvas: an access token, or the cookies of signing in in the app's Canvas window. */
export type Credentials = { token: string } | { cookies: Record<string, string> };
/** Where the Canvas typed is (`url`), before signing in there: that address, where it sends you,
 * or (`linked`) the Canvas a page about it links to; an address that asks for a sign-in before it
 * says anything comes back as typed (signing in there tells). Errors: "not a Canvas site", "can't reach the site". */
export const findCanvas = (url: string, signal?: AbortSignal) => // (the address is asked, and maybe a page it links to)
  afar(() => api<{ url: string; linked: boolean }>("/account/site", { method: "POST", body: JSON.stringify({ url }), signal }), signal);
/** Sign in (or switch account / school): checks the sign-in, then starts a sync (a folder that has never synced: once its courses are chosen). */
export const setUp = (url: string, cred: Credentials, root?: string) => post<AccountInfo>("/account/setup", { url, ...cred, root });
/** The sync folder went missing: where it is now (`isNew` false), or an empty one to sync into anew. */
export const moveFolder = (root: string, isNew: boolean) => post<AccountInfo>("/account/folder", { root, new: isNew });
/** Everything in the sync folder, moved to an empty folder. `left_behind`: the old folder, if it
 * couldn't all be deleted. */
export const moveWorkspace = (root: string) =>
  post<AccountInfo & { left_behind: string | null }>("/account/move", { root });
/** A new token or browser sign-in for the same account. */
export const replaceCredentials = (cred: Credentials) => post<AccountInfo>("/account/credentials", cred);
/** Sign in to Canvas (`site`: its address) in a window of its own: the cookies it set.
 * `silent`: in a hidden window, only if nothing needs typing (else "needs sign-in"); closing the
 * window: "cancelled". */
export const canvasLogin = (site: string, title: string, silent = false) =>
  invoke<Record<string, string>>("canvas_login", { site, title, silent }).catch((e) => {
    throw new Error(String(e));
  });
/** Forget what the Canvas window kept (signing out). */
export const canvasLogout = () => invoke("canvas_logout").catch(() => {});
export const signOut = () => post<AccountInfo>("/account/signout", {});
/** What went wrong with Ed (see errors.ts: edSaying). */
export type EdError = "token rejected" | "can't reach Ed" | "Ed changed" | "signed out of Canvas" | "no course opens Ed" | "Ed asks for a second step";

/** Ed: whether it's read when syncing, how that went, and which course each Ed course is. */
export interface EdState {
  on: boolean;
  ok_at: string | null; // when it last worked
  error: EdError | null; // what went wrong since
  courses: { id: number; code: string; name: string; term: string; archived: boolean; course: number | null }[];
  canvas: { id: number; label: string; term: string | null }[]; // the courses one can be
}
export const ed = () => api<EdState>("/ed");
/** On: a sync signs in to Ed (through Canvas) and brings what's there. Off: what came from it goes. */
export const setEd = (on: boolean) => put<EdState>("/ed", { on });
/** Which course an Ed course is (null: none). */
export const linkEd = (edCourse: number, course: number | null) => put<EdState>("/ed/link", { ed: edCourse, course });
/** Gradescope: whether it's read when syncing, how that went, and which course each course there is. */
export interface GradescopeState {
  on: boolean;
  ok_at: string | null; // when it last worked
  error: string | null; // what went wrong since (errors.ts: gradescopeSaying)
  resting_until: string | null; // Gradescope objected: it's left alone until then
  // Your courses there, as its first page lists them (staff: you're on its staff, and nothing there is yours;
  // old: under its "older courses"), each with the course it is.
  courses: { id: number; name: string; title: string; term: string | null; staff: boolean; old: boolean; course: number | null }[];
  canvas: { id: number; label: string; term: string | null }[]; // the courses one can be
}
export const gradescope = () => api<GradescopeState>("/gradescope");
/** On: a sync brings it. Off: what came from it goes. */
export const setGradescope = (on: boolean) => put<GradescopeState>("/gradescope", { on });
/** Which course a course on Gradescope is (null: none). The next sync reads it. */
export const linkGradescope = (there: number, course: number | null) => put<GradescopeState>("/gradescope/link", { gradescope: there, course });
/** The sync folder's config.toml, in a text editor. */
export const openConfig = () => post<{ opened: string }>("/open/config", {});

/** Open a result: the local file if we have one, else its Canvas page in the browser. */
export function openHit(hit: Hit, reveal = false) {
  return hit.path ? openPath(hit.path, { reveal }) : openUrl(hit.url ?? "/");
}

export function openCanvas(hit: Hit) {
  return openUrl(hit.url ?? "/");
}
