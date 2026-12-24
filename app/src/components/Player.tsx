// A recording's player: its video, or its two (a lecture's camera and its screen, which Kaltura
// keeps as two videos), played together. The first is the one heard and followed; the second is
// silent and keeps up with it (lib/follow.ts). The controls are its own (the system's would take
// one video full screen), with layouts for two and keys.
import { TauriEvent } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { ArrowLeftRight, Captions, CaptionsOff, Check, Columns2, LoaderCircle, Maximize, Maximize2, Minimize, Pause, PictureInPicture2, Play, Square, Volume2, VolumeX, X } from "lucide-react";
import { type CSSProperties, type KeyboardEvent as KeyEvent, type PointerEvent, type RefObject, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { clock } from "../lib/dates";
import { FIRST, SETTLE, STUCK, follow, learn, stuck } from "../lib/follow";
import { t } from "../lib/i18n";
import { isMac } from "../lib/keys";
import { usePref } from "../lib/prefs";
import { AUTO, STARTS, attach, rendition, sourceOf, type Rendition, type Source, uncaptioned } from "../lib/stream";

export type PlayerHandle = { playFrom(seconds: number): void; goTo(seconds: number): void; time(): number }; // (goTo: playing or not, as it was)

const byHls = !isMac; // whether hls.js plays the streams here (the Mac's web view does it itself)

type Layout = "side" | "inset" | "one"; // two videos: side by side, one in a corner of the other, only one
const LAYOUTS: Layout[] = ["side", "inset", "one"];
const RATES = [0.75, 1, 1.25, 1.5, 1.75, 2];
const STEP = 5; // seconds an arrow key goes; J and L go twice that
const IDLE = 2500; // ms without the pointer moving until the controls hide, while it plays
const EDGE = 12, BAR = 56; // px the small video keeps from the player's edges, and from its bottom (the controls)

export type CaptionLine = [number, number, string]; // from, to (seconds in), what's said

/** The line being said at `now` (null: none). `pause`: how long after a line it still counts,
 * with nothing said since (pointing at the seek bar, a pause between lines is the line before). */
function saidAt(lines: CaptionLine[], now: number, pause = 0): string | null {
  let lo = 0, hi = lines.length - 1, i = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid]![0] <= now) (i = mid, lo = mid + 1);
    else hi = mid - 1;
  }
  const line = lines[i];
  if (!line) return null;
  const until = Math.min(Math.max(line[1], line[0] + 1) + pause, lines[i + 1]?.[0] ?? Infinity); // (some say no end)
  return now < until ? line[2] : null;
}
const within = (n: number) => Math.max(0, Math.min(1, n));

// Going from one layout to another, and into and out of full screen, is shown: things grow and
// shrink to where they'll be, as a window does going full screen.
const MOVE = { duration: 320, easing: "cubic-bezier(0.32, 0.72, 0, 1)" };
const AWAY = { ...MOVE, duration: 450, easing: "cubic-bezier(0.4, 0, 0.2, 1)" }; // a video put away into the layout button, or back out of it: further to go
const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
type Box = { left: number; top: number; width: number; height: number };
const boxOf = (r: Box) => ({ left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
const WINDOW = { left: "0px", top: "0px", width: "100vw", height: "100vh" };
/** Where a picture of that shape (width to height) is, in the place it's fitted into. */
function fitted(place: Box, ratio: number): Box {
  const width = Math.min(place.width, place.height * ratio), height = width / ratio;
  return { left: place.left + (place.width - width) / 2, top: place.top + (place.height - height) / 2, width, height };
}

const layoutIcon = (l: Layout) => (l === "side" ? Columns2 : l === "inset" ? PictureInPicture2 : Square);
const layoutName = (l: Layout) => (l === "side" ? t("Side by side") : l === "inset" ? t("Picture in picture") : t("One video"));
const HELD = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "KeyJ", "KeyL"]); // the keys that go on while held (the rest do it once)
const typingIn = (el: EventTarget | null) => el instanceof HTMLElement && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));

/** Over a video's place while it's on its way: a turning circle in the middle. */
export function Spinning({ large = false }: { large?: boolean }) {
  return (
    <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
      <span className={`rounded-full bg-black/50 text-white ${large ? "p-3" : "p-2"}`}>
        <LoaderCircle className={`animate-spin ${large ? "size-10" : "size-6"}`} />
      </span>
    </div>
  );
}

/** A video's stream, played where the web view can't by itself, and given up when it won't start
 * (`giveUp`). (Its own captions are kept off, whatever it plays.) */
function useStreamed(video: RefObject<HTMLVideoElement | null>, source: Source | undefined, giveUp: (source: Source) => void) {
  const streamed = source?.streamed ? source.url : null, url = source?.url;
  const over = useRef(giveUp);
  over.current = giveUp;
  useEffect(() => {
    const v = video.current;
    if (!v || !url) return;
    const captions = uncaptioned(v);
    if (!streamed) return captions;
    const fail = () => over.current({ url: streamed, streamed: true });
    const stop = byHls ? attach(v, streamed, fail) : undefined;
    const late = window.setTimeout(() => v.readyState < 1 && fail(), STARTS);
    return () => (captions(), clearTimeout(late), stop?.());
  }, [video, streamed, url]);
}

export function Player({ videos, auto, captions, captioned, previews, slices, posters, secondFirst, handle, onTime, onReady, onError, onShown }: {
  videos: Rendition[][]; // the video, then its second (if it has one), each in the qualities it comes in
  auto: (string | null)[]; // for each of `videos`: where it's streamed in all its qualities (null: it isn't)
  captions: CaptionLine[];
  captioned: boolean; // whether it has any (they may come after the video)
  previews: (string | null)[]; // for each of `videos`: an image of `slices` pictures of it, start to end, side by side
  slices: number;
  posters: (string | null)[]; // for each of `videos`: the picture in its place until it's there
  secondFirst: boolean; // there's nothing in the first: the second is the large one, till you say otherwise
  handle: RefObject<PlayerHandle | null>;
  onTime: (seconds: number, playing: boolean, length: number) => void; // (`length`: 0 until it's known)
  onReady: () => void; // the first can be played from anywhere
  onShown?: (videos: number[]) => void; // which are what's watched: both side by side (the left first), else the main one
  onError: () => void; // the first can't be played (its address didn't last)
}) {
  const main = useRef<HTMLVideoElement>(null);
  const second = useRef<HTMLVideoElement>(null);
  const [quality, setQuality] = usePref("recording.quality", AUTO); // the height chosen, for both videos
  const [failed, setFailed] = useState<string[]>([]); // the streams that wouldn't play: their MP4s do
  const sources = useMemo(() => videos.map((v, i) => sourceOf(v, auto[i], quality, failed)).filter((s) => s !== undefined), [videos, auto, quality, failed]);
  const urls = useMemo(() => sources.map((s) => s.url), [sources]);
  const [lost, setLost] = useState<string | null>(null); // the second's address, if it wouldn't play
  const two = urls.length > 1 && lost !== urls[1];
  const [begun, setBegun] = useState(false); // the first has enough to play: what else there is to load no longer holds it up
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(true); // nothing to show yet, or it stopped to load (not: paused)
  const [time, setTime] = useState(0);
  const [length, setLength] = useState(0);
  const [loaded, setLoaded] = useState(0); // how far it's buffered, from where it is
  const [volume, setVolume] = usePref("recording.volume", 1);
  const [muted, setMuted] = usePref("recording.muted", false);
  const [rate, setRate] = usePref("recording.rate", 1);
  const [layout, setLayout] = useState<Layout>("inset"); // (the same full screen and not; not remembered: a recording opens with one inside the other)
  const [inset, setInset] = usePref("recording.inset", { x: 1, y: 1 }); // where the small one is in the large: 0 left / top, 1 right / bottom
  const [cc, setCc] = usePref("recording.captions", false);
  const [menu, setMenu] = useState<"speed" | "layout" | "quality" | null>(null); // which menu is open
  const [ratios, setRatios] = useState([16 / 9, 16 / 9]); // each video's picture, width to height
  const [swapped, setSwapped] = useState(secondFirst); // the second is the large one (the left one, the only one)
  const arranged = useRef(false); // you put them where they are
  const swap = (to: boolean) => ((arranged.current = true), setSwapped(to));
  const [full, setFull] = useState(false);
  const [awake, setAwake] = useState(true); // the pointer moved lately
  const [flash, setFlash] = useState(""); // what a key just did
  const [hover, setHover] = useState<{ x: number; at: number; width: number } | null>(null); // over the seek bar (`width`: the bar's)

  useEffect(() => {
    const v = main.current;
    if (!v) return;
    v.volume = volume;
    v.muted = muted;
    v.defaultPlaybackRate = v.playbackRate = rate; // (a new address would go back to the default)
  }, [volume, muted, rate, urls]);

  const watched = !two ? "0" : layout === "side" ? (swapped ? "1,0" : "0,1") : swapped ? "1" : "0";
  useEffect(() => onShown?.(watched.split(",").map(Number)), [watched]); // eslint-disable-line react-hooks/exhaustive-deps

  // Gone from the page, they stop loading: the web view would go on for a while, and the next
  // recording's video would wait behind them. (Looked at a moment later: they're also taken off
  // and put back, full screen and by StrictMode.)
  useEffect(() => {
    const all = [main.current, second.current];
    return () => void setTimeout(() => {
      for (const v of all) if (v && !v.isConnected) (v.removeAttribute("src"), v.load());
    });
  }, [two]);

  // The previews are loaded ahead (after the video's start), so they're there when the bar is pointed at. Kaltura makes one
  // the first time it's asked for, which can take longer than it waits: asked again, a few times.
  const [drawn, setDrawn] = useState<string[]>([]); // the previews that have loaded
  useEffect(() => {
    if (!begun) return;
    let over = false;
    const timers: number[] = [];
    const load = (url: string, tries: number) => {
      const image = new Image();
      image.onload = () => !over && setDrawn((was) => (was.includes(url) ? was : [...was, url]));
      image.onerror = () => !over && tries > 0 && timers.push(window.setTimeout(() => load(url, tries - 1), 8000));
      image.src = url;
    };
    for (const url of previews) if (url) load(url, 6);
    return () => ((over = true), timers.forEach(clearTimeout));
  }, [previews, begun]);

  // The Mac's web view may never end a seek made in a stream before it could play (as its length
  // comes, say: one in seven, in 2026). So in one that's still early, where to go waits (`carried`):
  // till it can play, or has stopped loading by itself (which it does with a second video).
  const there = useRef([false, false]); // for each video: it could be sent anywhere, since its address was given
  const early = (i: number) =>
    !!sources[i]?.streamed && !byHls && !there.current[i] && [main, second][i]!.current?.networkState !== HTMLMediaElement.NETWORK_IDLE;

  // The second, kept with the first (lib/follow.ts): whenever the first says anything of itself.
  // Not while the window is out of sight (the web view stops a silent video itself then, and a
  // seek made then may never end): when it's back.
  const lead = useRef(FIRST); // the seconds a jump of the second's takes, as they've been seen to
  const jumped = useRef(false); // it jumped while playing, and where it landed hasn't been seen
  const moving = useRef(0); // when the second last started moving (a jump over, playing again, another speed)
  const moves = () => void (moving.current = performance.now());
  const sought = useRef(0); // when the second began the seek it's in
  const keep = () => {
    const m = main.current, s = second.current;
    if (!m || !s || !two || document.hidden || s.readyState < 1 || early(0) || early(1)) return;
    // (A seek that won't end: loaded again, it's put where the first is as anything just loaded is.)
    if (s.seeking) return void (stuck((performance.now() - sought.current) / 1000, s.readyState, sources[1]?.streamed) && s.load());
    const now = m.currentTime; // (read once: while it plays, no two readings are the same)
    const at = Math.min(now, (s.duration || Infinity) - 0.25); // (it may be a moment shorter)
    const going = !m.paused && !m.ended && m.readyState >= 3 && at === now;
    const rate = m.playbackRate;
    if (s.playbackRate !== rate) s.playbackRate = rate;
    if (going && s.paused) (moves(), void s.play().catch(() => {}));
    else if (!going && !s.paused) s.pause();
    const settled = !s.paused && s.readyState >= 3 && performance.now() - moving.current >= SETTLE * 1000;
    if (!going) jumped.current = false;
    else if (jumped.current && settled) (jumped.current = false, (lead.current = learn(lead.current, at - s.currentTime, rate)));
    const to = follow(at, s.currentTime, rate, going, lead.current, settled);
    if (to === null) return;
    jumped.current = going;
    sought.current = performance.now();
    s.currentTime = Math.min(to, (s.duration || Infinity) - 0.25);
  };
  const kept = useRef(keep);
  kept.current = keep;
  // A seek of the second's is looked at again while it lasts: the first, not playing, says nothing.
  const watch = useRef(0);
  const seeks = () => {
    sought.current = performance.now();
    const look = () => (kept.current(), second.current?.seeking && (watch.current = window.setTimeout(look, STUCK * 1000)));
    clearTimeout(watch.current);
    watch.current = window.setTimeout(look, STUCK * 1000 + 50);
  };
  useEffect(() => () => clearTimeout(watch.current), []);
  useEffect(() => {
    const back = () => void (!document.hidden && kept.current());
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  const told = () => {
    const m = main.current;
    if (!m) return;
    setPlaying(!m.paused && !m.ended);
    setLoading(m.readyState < 1 || (m.readyState < 3 && (m.seeking || (!m.paused && !m.ended))));
    setTime(carried.current?.at ?? m.currentTime);
    setLength(Number.isFinite(m.duration) ? m.duration : 0);
    let end = m.currentTime;
    for (let i = 0; i < m.buffered.length; i++) if (m.buffered.start(i) <= m.currentTime + 0.5 && m.buffered.end(i) > end) end = m.buffered.end(i);
    setLoaded(end);
    // (Between one address and another, where it's going on from.)
    onTime(carried.current?.at ?? m.currentTime, !m.paused && !m.ended, Number.isFinite(m.duration) ? m.duration : 0);
    keep();
  };

  const say = (text: string) => setFlash(text);
  useEffect(() => {
    if (!flash) return;
    const id = setTimeout(() => setFlash(""), 700);
    return () => clearTimeout(id);
  }, [flash]);

  const toggle = () => {
    const m = main.current;
    if (!m) return;
    if (m.paused) void m.play().catch(() => {});
    else m.pause();
  };
  const seek = (to: number) => {
    const m = main.current;
    if (!m) return;
    const at = Math.max(0, Math.min(to, (Number.isFinite(m.duration) ? m.duration : to) - 0.1));
    if (early(0)) carried.current = { at, playing: carried.current?.playing ?? !m.paused };
    else m.currentTime = at;
    setTime(at);
  };
  const skip = (by: number) => {
    seek((carried.current?.at ?? main.current?.currentTime ?? 0) + by);
    say(`${by > 0 ? "+" : "−"}${Math.abs(by)}s`);
  };
  const louder = (by: number) => {
    const v = Math.round(Math.max(0, Math.min(1, (muted ? 0 : volume) + by)) * 20) / 20;
    setVolume(v);
    setMuted(v === 0);
    say(`${Math.round(v * 100)}%`);
  };
  const faster = (by: number) => {
    const i = RATES.reduce((best, r, j) => (Math.abs(r - rate) < Math.abs(RATES[best]! - rate) ? j : best), 0);
    const next = RATES[(i + by + RATES.length) % RATES.length]!;
    setRate(next);
    say(`${next}×`);
  };
  // Another quality is another address, which starts over: it goes on from where this one was.
  const carried = useRef<{ at: number; playing: boolean } | null>(null);
  const sharpen = (height: number) => {
    const m = main.current;
    // (Only when it is another address: the quality kept may be one this video doesn't come in.)
    const address = (h: number) => sourceOf(videos[0] ?? [], auto[0], h, failed)?.url;
    if (m && address(height) !== address(quality)) carried.current ??= { at: m.currentTime, playing: !m.paused && !m.ended };
    setQuality(height);
  };
  // A stream that won't play, or stopped: the MP4, from where it was.
  const instead = (i: number, source: Source) => {
    const m = main.current;
    if (i === 0 && m) carried.current ??= { at: m.currentTime, playing: !m.paused && !m.ended };
    setFailed((was) => (was.includes(source.url) ? was : [...was, source.url]));
  };
  const insteadRef = useRef(instead);
  insteadRef.current = instead;
  const wrong = (i: number) => {
    const source = sources[i];
    if (source?.streamed) instead(i, source);
    else if (i === 0) onError();
    else if (source) setLost(source.url);
  };
  useStreamed(main, sources[0], (s) => insteadRef.current(0, s));
  useStreamed(second, two ? sources[1] : undefined, (s) => insteadRef.current(1, s));
  const carry = () => {
    const was = carried.current, m = main.current;
    carried.current = null;
    if (!was || !m) return;
    m.currentTime = was.at;
    if (was.playing) void m.play().catch(() => {});
  };
  /** The first can be sent anywhere: to where it was, or where it's asked to go on from. */
  const ready = () => (carry(), told(), onReady());
  const arrived = () => {
    if (there.current[0]) return told();
    there.current[0] = true;
    ready();
  };
  const caption = () => {
    if (!captioned) return;
    setCc(!cc);
    say(cc ? t("Captions off") : t("Captions on"));
  };
  const nextLayout = () => {
    if (!two) return;
    const next = LAYOUTS[(LAYOUTS.indexOf(layout) + 1) % LAYOUTS.length]!;
    setLayout(next);
    say(layoutName(next));
  };

  useImperativeHandle(handle, () => ({
    playFrom(seconds) {
      seek(seconds);
      void main.current?.play().catch(() => {});
    },
    goTo: seek,
    time: () => carried.current?.at ?? main.current?.currentTime ?? 0, // (where it's going on from, if the new address never got there)
  }));

  // Full screen: the window's, with the player over all of it. (Not the web view's own, which a
  // window's web view may not have.) The window stays full screen after, if it was before.
  // The player is drawn in an element of its own, which is in its place on the page or, full
  // screen, in the body (inside the page, what scrolls the page would clip it): the element is
  // moved, so the videos stay the ones playing.
  const slot = useRef<HTMLDivElement>(null);
  const [host] = useState(() => document.createElement("div"));
  const wasFull = useRef(false);
  useLayoutEffect(() => {
    const from = full && !wasFull.current && !still() ? slot.current?.getBoundingClientRect() : null;
    wasFull.current = full;
    host.className = full ? "fixed inset-0 z-[100] overflow-hidden" : "absolute inset-0";
    (full ? document.body : slot.current)?.appendChild(host);
    if (!full) (host.getAnimations().forEach((a) => a.cancel()), (leaving.current = false)); // (the one that shrank it there)
    if (from) host.animate([{ ...boxOf(from), borderRadius: "8px" }, { ...WINDOW, borderRadius: "0px" }], MOVE); // (out of its place on the page)
  }, [full, host]);
  useEffect(() => () => host.remove(), [host]);
  const ours = useRef(false); // the window went full screen for this
  const leaving = useRef(false);
  const unmounted = useRef(false); // the player isn't there any more
  const quit = () => {
    setFull(false);
    if (ours.current) void getCurrentWindow().setFullscreen(false).catch(() => {});
    ours.current = false;
  };
  const leave = () => {
    // Back into its place on the page first, then the window out of full screen.
    const to = slot.current?.getBoundingClientRect();
    if (leaving.current) return;
    if (!full || !to || still()) return quit();
    leaving.current = true;
    // (It stays as it ends until it's back in its place: let go, it would be over the whole window again for a moment.)
    const shrink = host.animate([{ ...WINDOW, borderRadius: "0px" }, { ...boxOf(to), borderRadius: "8px" }], { ...MOVE, fill: "forwards" });
    shrink.onfinish = () => ((leaving.current = false), quit());
    shrink.oncancel = () => void (leaving.current = false); // (the window left full screen by itself meanwhile)
  };
  const enter = async () => {
    const w = getCurrentWindow();
    let took = false;
    try {
      if (!(await w.isFullscreen())) {
        const resized = new Promise<void>((done) => {
          window.addEventListener("resize", () => done(), { once: true });
          setTimeout(done, 400);
        });
        await w.setFullscreen(true);
        took = true;
        if (unmounted.current) throw new Error("left");
        ours.current = true;
        await resized; // (so the player grows from where the page has it in the larger window)
        const frame = () => new Promise((done) => requestAnimationFrame(done));
        await frame(); // (and once the window is drawing again: it isn't while it's on its way)
        await frame();
      }
    } catch { /* over the window as it is, then */ }
    // (Left while the window was on its way: the window goes back, and there's no player to fill it.)
    if (unmounted.current) return void (took && void w.setFullscreen(false).catch(() => {}));
    setFull(true);
  };
  const leaveRef = useRef(quit);
  leaveRef.current = quit;
  useEffect(() => {
    if (!full) return;
    // The window left full screen by itself (its green button, the menu): so does the player.
    const w = getCurrentWindow();
    let seen = false; // (it isn't full screen yet while it's on its way there)
    const off = w.onResized(() => void w.isFullscreen().then((is) => {
      if (is) seen = true;
      else if (seen && ours.current) (ours.current = false, setFull(false));
    }, () => {}));
    return () => void off.then((f) => f());
  }, [full]);
  useEffect(() => {
    unmounted.current = false;
    return () => ((unmounted.current = true), leaveRef.current()); // (gone elsewhere while full screen)
  }, []);
  // The window closed: the app goes on without it (lib.rs hides it), and so would what's
  // playing, heard with nothing to show where from. It stops. (Not for a window only behind
  // others: a lecture can be listened to.) Listened to as it is: `onCloseRequested` would close the window.
  useEffect(() => {
    const off = getCurrentWindow().listen(TauriEvent.WINDOW_CLOSE_REQUESTED, () => main.current?.pause());
    return () => void off.then((f) => f());
  }, []);

  // Keys, while a recording is open and nothing is being typed.
  const onKey = useRef((_: KeyboardEvent) => {});
  onKey.current = (e) => {
    if (e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    const el = e.target instanceof HTMLElement ? e.target : null;
    const slider = el instanceof HTMLInputElement && el.type === "range"; // (the volume's: only the keys that move it are its own)
    if (slider ? /^(Arrow|Home|End|Page)/.test(e.code) : typingIn(el)) return;
    if (document.querySelector("[role=menu], [role=dialog]")) return;
    // A button the keys got to is pressed by Space, as anywhere. (One the pointer pressed isn't: Space plays.)
    if (e.code === "Space" && el?.closest("button, a[href], [role=button]")?.matches(":focus-visible")) return;
    const does: Record<string, () => void> = {
      Space: toggle, KeyK: toggle,
      ArrowLeft: () => skip(-STEP), ArrowRight: () => skip(STEP),
      KeyJ: () => skip(-2 * STEP), KeyL: () => skip(2 * STEP),
      ArrowUp: () => louder(0.1), ArrowDown: () => louder(-0.1),
      KeyM: () => setMuted(!muted),
      Comma: () => faster(-1), Period: () => faster(1),
      KeyF: () => (full ? leave() : void enter()),
      KeyS: nextLayout,
      KeyX: () => two && swap(!swapped),
      KeyC: caption,
      ...(full ? { Escape: leave } : {}),
    };
    const run = does[e.code];
    if (!run) return;
    e.preventDefault();
    if (e.repeat && !HELD.has(e.code)) return; // (held, it would go in and out of full screen, play and pause)
    // (Or Space presses the button too. One of the player's gives the focus to the player, which keeps the keys.)
    if (el?.tagName === "BUTTON") root.current?.contains(el) ? root.current.focus({ preventScroll: true }) : el.blur();
    run();
    wake();
  };
  useEffect(() => {
    const key = (e: KeyboardEvent) => onKey.current(e);
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const sleep = useRef(0);
  const wake = () => {
    setAwake(true);
    clearTimeout(sleep.current);
    sleep.current = window.setTimeout(() => setAwake(false), IDLE);
  };
  useEffect(() => () => clearTimeout(sleep.current), []);
  useEffect(() => {
    if (playing) wake(); // (started from elsewhere, a time in the transcript: the controls go once it's been left alone)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing]);
  const shown = awake || !playing || !!menu;

  // Full screen, the keys are the player's: it takes the focus, Tab stays inside it, and what had
  // the focus has it back after.
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!full) return;
    const was = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    root.current?.focus({ preventScroll: true });
    return () => void (was?.isConnected && was.focus({ preventScroll: true }));
  }, [full]);
  const tabbing = (e: KeyEvent<HTMLDivElement>) => {
    if (e.key !== "Tab" || !full) return;
    const all = [...e.currentTarget.querySelectorAll<HTMLElement>("button, input, [tabindex='0']")].filter((el) => el.offsetParent !== null);
    const first = all[0], last = all.at(-1), at = document.activeElement;
    if (!first || !last) return e.preventDefault();
    if (e.shiftKey ? at === first || at === e.currentTarget : at === last) (e.preventDefault(), (e.shiftKey ? last : first).focus());
  };

  // The menus (speed, layout): closed by a press anywhere else, Esc or Tab. Open, one has the
  // focus (on what's chosen), ↑ ↓ go through it, and its button has the focus back after.
  useEffect(() => {
    if (!menu) return;
    const items = () => [...host.querySelectorAll<HTMLElement>("[role=menu] button")];
    const opener = host.querySelector<HTMLElement>("[aria-expanded=true]");
    (host.querySelector<HTMLElement>("[role=menu] [aria-checked=true]") ?? items()[0])?.focus({ preventScroll: true });
    const press = (e: Event) => !(e.target as Element).closest?.("[data-menu]") && setMenu(null);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "Tab") return void (e.preventDefault(), setMenu(null));
      const all = items(), i = all.indexOf(document.activeElement as HTMLElement), n = all.length;
      const to = e.key === "ArrowDown" ? (i + 1) % n : e.key === "ArrowUp" ? (Math.max(i, 0) - 1 + n) % n : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : null;
      if (to === null) return;
      e.preventDefault();
      all[to]?.focus({ preventScroll: true });
    };
    window.addEventListener("pointerdown", press, true);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pointerdown", press, true), window.removeEventListener("keydown", key, true);
      if (!document.activeElement || document.activeElement === document.body) opener?.focus({ preventScroll: true }); // (what had it is gone)
    };
  }, [menu, host]);

  // The small video: dragged, it goes anywhere in the large one; pressed, they swap.
  const drag = useRef<{ x: number; y: number; from: { x: number; y: number } } | null>(null);
  const dragged = useRef(false);
  const smallOne = {
    onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      dragged.current = false;
      drag.current = { x: e.clientX, y: e.clientY, from: inset };
    },
    onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
      const d = drag.current;
      if (!d || !(e.buttons & 1)) return;
      const dx = e.clientX - d.x, dy = e.clientY - d.y;
      if (!dragged.current && Math.hypot(dx, dy) < 4) return;
      dragged.current = true;
      const all = host.getBoundingClientRect(), me = e.currentTarget.getBoundingClientRect();
      const roomX = all.width - 2 * EDGE - me.width, roomY = all.height - EDGE - BAR - me.height;
      setInset({ x: within(d.from.x + dx / Math.max(1, roomX)), y: within(d.from.y + dy / Math.max(1, roomY)) });
    },
    onPointerUp: () => void (drag.current = null),
    onPointerCancel: () => void (drag.current = null),
  };
  const smallAt: CSSProperties = {
    left: `calc(${EDGE}px + (100% - ${2 * EDGE}px) * ${inset.x})`,
    top: `calc(${EDGE}px + (100% - ${EDGE + BAR}px) * ${inset.y})`,
    transform: `translate(${-inset.x * 100}%, ${-inset.y * 100}%)`,
  };

  // The seek bar: press or drag to go there.
  const fraction = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
  };
  const bar = {
    onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
      e.currentTarget.setPointerCapture(e.pointerId);
      seek(fraction(e) * length);
    },
    onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
      setHover({ x: fraction(e), at: fraction(e) * length, width: e.currentTarget.getBoundingClientRect().width });
      if (e.buttons & 1 && e.currentTarget.hasPointerCapture(e.pointerId)) seek(fraction(e) * length);
    },
    onPointerLeave: () => setHover(null),
  };

  // Over the bar, what's said there is over the pictures, as wide as it is: kept inside the bar's ends.
  const saidThere = useRef<HTMLSpanElement>(null);
  const [nudge, setNudge] = useState(0); // px it's moved from over the pictures' middle, to stay inside
  useLayoutEffect(() => {
    const el = saidThere.current, bar = el?.closest("[data-bar]")?.getBoundingClientRect();
    if (!el || !bar) return;
    const me = el.getBoundingClientRect(), left = me.left - nudge; // (where it would be, not moved)
    const to = Math.round(Math.max(bar.left, Math.min(left, bar.right - me.width)) - left);
    if (to !== nudge) setNudge(to);
  });

  // Where each video is: [the first's, the second's].
  const big = "absolute inset-0", gone = "invisible absolute inset-0";
  const small = "[container-type:size] absolute z-10 aspect-video w-[26%] cursor-pointer touch-none overflow-hidden rounded-md bg-black shadow-lg ring-1 ring-white/30";
  const left = "[container-type:size] absolute inset-y-0 left-0 w-1/2", right = "[container-type:size] absolute inset-y-0 left-1/2 w-1/2";
  const [a, b] = !two ? [big, gone] : layout === "side" ? [left, right] : layout === "inset" ? [big, small] : [big, gone];
  const where = swapped && two ? [b, a] : [a, b];
  const isSmall = (i: number) => two && layout === "inset" && (i === 1) !== swapped;
  // A change of layout: each video goes from where its picture was to where it is now. One that's
  // no longer shown shrinks into the layout button (as a window put away does), and comes back out of it.
  const places = useRef<(HTMLDivElement | null)[]>([]);
  const layouts = useRef<HTMLButtonElement>(null);
  // (Not when it's not your doing: the first turned out to have nothing in it.)
  const quietly = useRef(false);
  useLayoutEffect(() => {
    if (!secondFirst || arranged.current || swapped) return;
    quietly.current = true;
    setSwapped(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [secondFirst]);
  const before = useRef<{ key: string; boxes: (Box | null)[]; roles: (string | undefined)[] } | null>(null);
  useLayoutEffect(() => {
    const key = `${layout} ${swapped} ${two}`, was = before.current;
    const changed = !!was && was.key !== key.concat(` ${full}`) && was.key.endsWith(` ${full}`) && !still() && !quietly.current;
    if (swapped) quietly.current = false;
    if (changed) for (const el of places.current) el?.getAnimations().forEach((a) => a.cancel());
    // Where each is, to go from at the next change: not where it's seen on its way there (drawn
    // again meanwhile, that's what would be found), so what was found stays, and it's found again once there.
    const going = () => [host, ...places.current].flatMap((el) => el?.getAnimations() ?? []);
    const found = () => places.current.map((el) => el?.getBoundingClientRect() ?? null);
    const boxes = was && was.key === `${key} ${full}` && going().length ? was.boxes : found();
    const how = changed && where.some((r, i) => (r === gone) !== (was.roles[i] === gone)) ? AWAY : MOVE; // (the other video keeps its time)
    if (changed) places.current.forEach((el, i) => {
      const from = was.boxes[i], to = boxes[i];
      const goes = where[i] === gone, comes = was.roles[i] === gone;
      if (!el || !from || !to || (goes && comes)) return;
      const b = fitted(to, ratios[i]!);
      const own = new DOMMatrix(getComputedStyle(el).transform); // (the small one's, which puts it where it was dragged)
      const rest = `translate(${own.m41}px, ${own.m42}px)`;
      const at = (a: Box) => { // with its picture there
        const scale = a.width / b.width;
        const dx = a.left - (to.left - own.m41) - scale * (b.left - to.left + own.m41);
        const dy = a.top - (to.top - own.m42) - scale * (b.top - to.top + own.m42);
        return { transformOrigin: "0 0", transform: `translate(${dx}px, ${dy}px) scale(${scale}) ${rest}` };
      };
      const here = { transformOrigin: "0 0", transform: rest };
      if (!goes && !comes) return void el.animate([at(fitted(from, ratios[i]!)), here], how);
      const button = layouts.current?.getBoundingClientRect();
      if (!button) return void (comes && el.animate([{ opacity: 0 }, { opacity: 1 }], how)); // (no second video any more)
      const away = { ...at(fitted(button, ratios[i]!)), opacity: 0 };
      const over = { zIndex: 30, pointerEvents: "none" }; // (over the other video, and the controls)
      if (comes) el.animate([{ ...away, ...over }, { opacity: 1, offset: 0.4 }, { ...here, ...over }], how);
      else el.animate([{ ...at(fitted(from, ratios[i]!)), ...over, visibility: "visible", opacity: 1 }, { opacity: 1, offset: 0.6 }, { ...away, ...over, visibility: "visible" }], how);
    });
    const now = (before.current = { key: `${key} ${full}`, boxes, roles: [...where] });
    const on = going();
    if (on.length) void Promise.allSettled(on.map((a) => a.finished)).then(() => before.current === now && !going().length && (now.boxes = found()));
  });
  const press = (i: number) => {
    if (!isSmall(i)) return toggle();
    if (!dragged.current) swap(!swapped); // (dragged: it was moved, not pressed)
    dragged.current = false;
  };
  // On a video, under the pointer, when both are shown: enlarge it (the small one: side by side;
  // one of two side by side: the large one, the other inside it), or close it (only the other).
  const enlarge = (i: number) => {
    if (isSmall(i)) return setLayout("side");
    swap(i === 1);
    setLayout("inset");
  };
  const close = (i: number) => {
    swap(i === 0);
    setLayout("one");
  };
  // What a video shows under the pointer: not once the pointer has gone (it's still there, unseen).
  const over = shown ? "group-hover/video:opacity-100" : "";
  const corner = (i: number, run: (i: number) => void) => ({
    onClick: (e: { stopPropagation(): void }) => (e.stopPropagation(), run(i)),
    onPointerDown: (e: { stopPropagation(): void }) => e.stopPropagation(), // (not a press on the video: no drag, no swap)
    onDoubleClick: (e: { stopPropagation(): void }) => e.stopPropagation(),
    className: `pointer-events-auto absolute top-1.5 rounded-full bg-black/60 text-white opacity-0 transition-opacity hover:bg-black/85 ${over} ${full ? "p-2" : "p-1"}`,
  });
  const cornerIcon = full ? "size-5" : "size-3.5";
  const shaped = (i: number, v: HTMLVideoElement) =>
    v.videoWidth && v.videoHeight && setRatios((was) => was.map((r, j) => (j === i ? v.videoWidth / v.videoHeight : r)));
  // Where a video's picture is in its place (which it needn't fill): its corners are the buttons'.
  const picture = (i: number): CSSProperties => ({ width: `min(100cqw, 100cqh * ${ratios[i]})`, aspectRatio: ratios[i] });
  const said = cc ? saidAt(captions, time) : null;
  const automatic = quality === AUTO && !!auto[0];

  const button = "rounded p-1.5 text-white/90 hover:bg-white/15 hover:text-white";
  const shape = two && layout === "side" ? "aspect-[32/9]" : "aspect-video"; // (its place on the page, kept while full screen)
  const LayoutIcon = layoutIcon(layout);
  const popup = "absolute right-0 bottom-full mb-1 overflow-y-auto rounded-lg bg-black/85 py-1 text-xs shadow-lg ring-1 ring-white/15";
  const choice = "flex w-full items-center gap-2 whitespace-nowrap py-1.5 pr-4 pl-2.5 text-left text-white outline-none hover:bg-white/15 focus-visible:bg-white/15";
  return (
    <div ref={slot} className={`relative max-h-[45vh] w-full overflow-hidden rounded-lg bg-black ${shape}`}>{createPortal(
    <div ref={root} tabIndex={-1} data-player data-full={full || undefined} data-no-mark data-no-drag
      onPointerMove={wake} onPointerLeave={() => playing && setAwake(false)} onFocus={wake} onKeyDown={tabbing}
      className={`group/player relative size-full select-none overflow-hidden bg-black outline-none ${shown ? "" : "cursor-none"}`}>
      {urls.slice(0, 2).map((url, i) => (
        <div key={i} ref={(el) => void (places.current[i] = el)} className={where[i]} style={isSmall(i) ? smallAt : undefined} {...(isSmall(i) ? smallOne : {})}
          onClick={() => press(i)} onDoubleClick={() => !isSmall(i) && (full ? leave() : void enter())}
          title={isSmall(i) ? `${t("Click to swap, drag to move")} (X)` : undefined}>
          {i === 0 ? (
            <video ref={main} src={sources[0]!.streamed && byHls ? undefined : url} poster={posters[0] ?? undefined} preload="auto" playsInline className="size-full object-contain"
              onLoadStart={() => void (there.current[0] = false)}
              onLoadedMetadata={(e) => (shaped(0, e.currentTarget), early(0) ? told() : arrived())} onError={() => wrong(0)}
              onLoadedData={told} onCanPlay={() => (setBegun(true), arrived())} onSuspend={(e) => e.currentTarget.readyState >= 1 && arrived()} onStalled={told}
              onPlay={told} onPlaying={told} onPause={told} onWaiting={told} onSeeking={told} onSeeked={told} onEnded={told}
              onTimeUpdate={told} onProgress={told} onRateChange={told} onDurationChange={told} />
          ) : (
            <video ref={second} src={sources[1]!.streamed ? (byHls ? undefined : url) : begun ? url : undefined} poster={posters[1] ?? undefined} muted preload="metadata" playsInline className="size-full object-contain"
              onLoadStart={() => void (there.current[1] = false)}
              onLoadedMetadata={(e) => (shaped(1, e.currentTarget), keep())} onSeeking={seeks} onSeeked={() => (moves(), keep())} onPlaying={moves} onRateChange={moves}
              onCanPlay={() => ((there.current[1] = true), keep())} onSuspend={keep}
              onError={() => wrong(1)} />
          )}
          {two && (isSmall(i) || layout === "side") && (
            // (Over the picture itself, not the black beside it: that's where pointing shows these.)
            <div data-picture className="group/video absolute inset-0 m-auto" style={picture(i)}>
              {isSmall(i) && (
                <span className={`pointer-events-none absolute inset-0 flex items-center justify-center bg-black/35 opacity-0 transition-opacity ${over}`}>
                  <span className="rounded-full bg-black/60 p-2 text-white"><ArrowLeftRight className={full ? "size-6" : "size-4"} /></span>
                </span>
              )}
              <button {...corner(i, enlarge)} style={{ left: 6 }} title={isSmall(i) ? t("Side by side") : t("Enlarge")}><Maximize2 className={cornerIcon} /></button>
              <button {...corner(i, close)} style={{ right: 6 }} title={t("Close")}><X className={cornerIcon} /></button>
            </div>
          )}
        </div>
      ))}
      {two && layout === "side" && (
        // Between the two side by side, with the pointer on either's picture: the other way round.
        <button onClick={() => swap(!swapped)} title={`${t("Swap sides")} (X)`}
          className={`absolute top-1/2 left-1/2 z-10 -translate-1/2 rounded-full bg-black/60 text-white opacity-0 ring-1 ring-white/30 transition-opacity hover:bg-black/85 ${shown ? "hover:opacity-100 group-has-[[data-picture]:hover]/player:opacity-100" : ""} ${full ? "p-2.5" : "p-1.5"}`}>
          <ArrowLeftRight className={full ? "size-6" : "size-4"} />
        </button>
      )}
      {said && (
        <div className={`pointer-events-none absolute inset-x-0 z-10 flex justify-center px-[8%] transition-[bottom] ${shown ? (full ? "bottom-16" : "bottom-14") : full ? "bottom-8" : "bottom-3"}`}>
          <span className={`rounded bg-black/75 px-2 py-0.5 text-center text-white ${full ? "text-2xl leading-snug" : "text-sm"}`}>{said}</span>
        </div>
      )}
      {loading && !flash && <Spinning large={full} />}
      {flash && (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center">
          <span className="rounded-lg bg-black/60 px-3 py-1.5 text-sm font-medium tabular-nums text-white">{flash}</span>
        </div>
      )}
      <div className={`pointer-events-none absolute inset-x-0 bottom-0 z-20 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-2 pt-8 pb-1 transition-opacity ${shown ? "*:pointer-events-auto" : "opacity-0"}`}>
        <div {...bar} data-bar role="slider" tabIndex={0} aria-label={t("Seek")} aria-valuemin={0} aria-valuemax={Math.round(length)}
          aria-valuenow={Math.round(time)} aria-valuetext={`${clock(time)} / ${clock(length)}`}
          onKeyDown={(e) => (e.key === "Home" ? seek(0) : e.key === "End" ? seek(length) : undefined)} // (← → are the player's own, wherever the focus is)
          className="group relative flex h-3 cursor-pointer items-center rounded px-1 outline-none focus-visible:ring-1 focus-visible:ring-white/70">
          <div className="relative h-1 w-full rounded-full bg-white/25 group-hover:h-1.5">
            <div className="absolute inset-y-0 left-0 rounded-full bg-white/35" style={{ width: `${length ? (loaded / length) * 100 : 0}%` }} />
            <div className="absolute inset-y-0 left-0 rounded-full bg-accent" style={{ width: `${length ? (time / length) * 100 : 0}%` }} />
          </div>
          {hover && length > 0 && (() => {
            // Over the bar: the time there, under a picture of each video shown, as it is then, under
            // what's said then, when captions are on.
            const there = cc ? saidAt(captions, hover.at, 5) : null;
            const tall = Math.min(full ? 120 : 72, host.clientHeight - 76);
            const of = tall < 40 ? [] : (!two ? [0] : layout === "one" ? [swapped ? 1 : 0] : swapped ? [1, 0] : [0, 1]).filter((i) => previews[i] && drawn.includes(previews[i]!));
            const wide = of.map((i) => Math.round(tall * ratios[i]!));
            const all = Math.max(48, wide.reduce((a, b) => a + b, 0) + 2 * Math.max(0, of.length - 1));
            const slice = Math.min(slices - 1, Math.floor((hover.at / length) * slices));
            return (
              <div className="pointer-events-none absolute bottom-4 flex flex-col items-center gap-1"
                style={{ width: all, left: Math.max(0, Math.min(hover.x * hover.width - all / 2, hover.width - all)) }}>
                {there && (
                  <span ref={saidThere} style={{ maxWidth: Math.min(hover.width, full ? 640 : 360), left: nudge }}
                    className={`relative line-clamp-3 w-max shrink-0 rounded bg-black/80 px-2 py-0.5 text-center text-white ${full ? "text-base" : "text-xs"}`}>{there}</span>
                )}
                {of.length > 0 && (
                  <div className="flex gap-0.5 overflow-hidden rounded-md bg-black shadow-lg ring-1 ring-white/30">
                    {of.map((i, j) => (
                      <div key={i} style={{
                        width: wide[j], height: tall, backgroundImage: `url("${previews[i]}")`,
                        backgroundSize: `${slices * wide[j]!}px ${tall}px`, backgroundPosition: `${-slice * wide[j]!}px 0`,
                      }} />
                    ))}
                  </div>
                )}
                <span className="rounded bg-black/80 px-1.5 py-0.5 text-xs tabular-nums text-white">{clock(hover.at)}</span>
              </div>
            );
          })()}
        </div>
        {/* (Too narrow for all of it: the volume gives way.) */}
        <div className="flex items-center gap-0.5 whitespace-nowrap text-white *:shrink-0">
          <button onClick={toggle} title={`${playing ? t("Pause") : t("Play")} (Space)`} className={button}>
            {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
          </button>
          <button onClick={() => setMuted(!muted)} title={`${muted ? t("Unmute") : t("Mute")} (M)`} className={button}>
            {muted || volume === 0 ? <VolumeX className="size-4" /> : <Volume2 className="size-4" />}
          </button>
          <input type="range" min={0} max={1} step={0.05} value={muted ? 0 : volume} aria-label={t("Volume")}
            onChange={(e) => (setVolume(Number(e.target.value)), setMuted(Number(e.target.value) === 0))}
            onPointerUp={(e) => e.currentTarget.blur()} className="h-1 w-16 min-w-0 shrink! accent-white" />
          <span className="ml-1.5 text-xs tabular-nums text-white/90">{clock(time)} / {clock(length)}</span>
          <span className="flex-1" />
          {captioned && (
            <button onClick={caption} aria-pressed={cc} title={`${t("Captions")} (C)`} className={button}>
              {cc ? <Captions className="size-4" /> : <CaptionsOff className="size-4" />}
            </button>
          )}
          {(videos[0]?.length ?? 0) > 1 && (
            <div data-menu className="relative">
              <button onClick={() => setMenu(menu === "quality" ? null : "quality")} aria-haspopup="menu" aria-expanded={menu === "quality"}
                title={t("Quality")} className={`${button} text-xs font-medium tabular-nums`}>{automatic ? t("Automatic") : `${rendition(videos[0]!, quality)?.height}p`}</button>
              {menu === "quality" && (
                <div role="menu" style={{ maxHeight: host.clientHeight - 52 }} className={popup}>
                  {[...videos[0]!].reverse().map((r) => {
                    const mine = !automatic && r.height === rendition(videos[0]!, quality)?.height;
                    return (
                      <button key={r.height} role="menuitemradio" aria-checked={mine} onClick={() => (sharpen(r.height), setMenu(null))} className={`${choice} tabular-nums`}>
                        <Check className={`size-3.5 ${mine ? "" : "invisible"}`} />{r.height}p
                      </button>
                    );
                  })}
                  {auto[0] && (
                    <button role="menuitemradio" aria-checked={automatic} onClick={() => (sharpen(AUTO), setMenu(null))} className={`${choice} tabular-nums`}>
                      <Check className={`size-3.5 ${automatic ? "" : "invisible"}`} />{t("Automatic")}
                      {automatic && main.current && main.current.videoHeight > 0 && <span className="text-white/60">{main.current.videoHeight}p</span>}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          <div data-menu className="relative">
            <button onClick={() => setMenu(menu === "speed" ? null : "speed")} aria-haspopup="menu" aria-expanded={menu === "speed"}
              title={`${t("Speed")} (< >)`} className={`${button} min-w-9 text-xs font-medium tabular-nums`}>{rate}×</button>
            {menu === "speed" && (
              <div role="menu" style={{ maxHeight: host.clientHeight - 52 }} className={popup}>
                {[...RATES].reverse().map((r) => (  // (the slowest at the bottom, next to the button)
                  <button key={r} role="menuitemradio" aria-checked={r === rate} onClick={() => (setRate(r), setMenu(null))} className={`${choice} tabular-nums`}>
                    <Check className={`size-3.5 ${r === rate ? "" : "invisible"}`} />{r}×
                  </button>
                ))}
              </div>
            )}
          </div>
          {two && (
            <div data-menu className="relative">
              <button onClick={() => setMenu(menu === "layout" ? null : "layout")} aria-haspopup="menu" aria-expanded={menu === "layout"}
                title={`${t("Layout")} (S)`} className={button} ref={layouts}><LayoutIcon className="size-4" /></button>
              {menu === "layout" && (
                <div role="menu" style={{ maxHeight: host.clientHeight - 52 }} className={popup}>
                  {LAYOUTS.map((l) => {
                    const Icon = layoutIcon(l);
                    return (
                      <button key={l} role="menuitemradio" aria-checked={l === layout} onClick={() => (setLayout(l), setMenu(null))} className={choice}>
                        <Check className={`size-3.5 ${l === layout ? "" : "invisible"}`} /><Icon className="size-3.5" />{layoutName(l)}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}
          <button onClick={() => (full ? leave() : void enter())} title={`${full ? t("Leave full screen") : t("Full screen")} (F)`} className={button}>
            {full ? <Minimize className="size-4" /> : <Maximize className="size-4" />}
          </button>
        </div>
      </div>
    </div>, host)}</div>
  );
}
