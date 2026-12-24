// A recording's video, streamed (HLS): it comes in pieces of a few seconds, so it starts without
// the megabytes of index its MP4 begins with, and in the quality the network takes. The Mac's web
// view plays that itself; elsewhere hls.js does (loaded when it's first needed). What can't be
// streamed is played as the MP4.
import type Hls from "hls.js";

/** A quality a video comes in: its MP4's address, how big that is, and where it's streamed (null: it isn't). */
export type Rendition = { height: number; url: string; size: number; stream?: string | null };
/** What's played: an address, and whether it's a stream. */
export type Source = { url: string; streamed: boolean };

export const AUTO = 0; // the quality chosen: whichever the network takes, as it goes
const PLAIN = 720; // the MP4's, then
export const STARTS = 10_000; // ms a stream has to say what it is, or it's played as the MP4

/** Of the qualities a video comes in (the smallest first), the one for the quality chosen: the
 * sharpest no taller, or the smallest there is. */
export const rendition = (of: Rendition[], quality: number) => of.filter((r) => r.height <= (quality || PLAIN)).at(-1) ?? of[0];

/** Where a video is played from, in the quality chosen: streamed, unless it isn't or that one
 * `failed`. `auto`: where it's streamed in all its qualities. */
export function sourceOf(of: Rendition[], auto: string | null | undefined, quality: number, failed: string[] = []): Source | undefined {
  const mp4 = rendition(of, quality);
  const stream = quality === AUTO ? auto : mp4?.stream;
  if (stream && !failed.includes(stream)) return { url: stream, streamed: true };
  return mp4 && { url: mp4.url, streamed: false };
}

/** Plays a stream in `video` with hls.js. `failed`: it can't be, or can't any more. What's returned stops it. */
export function attach(video: HTMLVideoElement, url: string, failed: () => void): () => void {
  let over = false, hls: Hls | null = null;
  void import("hls.js/light").then(({ default: Player }) => {
    if (over) return;
    if (!Player.isSupported()) return failed();
    let mended = false;
    // (No worker: the page's policy has none. A small video needn't be sharp.)
    const mine = (hls = new Player({ enableWorker: false, capLevelToPlayerSize: true, backBufferLength: 90 }));
    mine.on(Player.Events.ERROR, (_, e) => {
      if (!e.fatal || over) return;
      if (e.type === Player.ErrorTypes.MEDIA_ERROR && !mended) (mended = true, mine.recoverMediaError());
      else failed();
    });
    mine.loadSource(url);
    mine.attachMedia(video);
  }, () => over || failed());
  return () => {
    over = true;
    hls?.destroy();
  };
}

/** Keeps a stream's own captions off (the player shows them itself, when they're on). What's returned lets them be. */
export function uncaptioned(video: HTMLVideoElement): () => void {
  const off = () => {
    for (const track of Array.from(video.textTracks)) if (track.mode !== "disabled") track.mode = "disabled";
  };
  const tracks = video.textTracks;
  off();
  tracks.addEventListener("addtrack", off);
  tracks.addEventListener("change", off);
  return () => (tracks.removeEventListener("addtrack", off), tracks.removeEventListener("change", off));
}
