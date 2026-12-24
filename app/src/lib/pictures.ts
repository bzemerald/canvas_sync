// The pictures of recordings in a list, from Kaltura (no sign-in needed).
import { slots } from "./slots";

// A picture this small (320 px wide, in bytes) has nothing in it: black, or a room's "No signal".
// (In 2026, of 421: those were 407 to 2662; only three with something in them, a line on a plain
// slide, were under this, and their second is the lecturer.)
const BLANK = 2800;

const inSlot = slots(4);

export interface Picture {
  url: string; // an object URL, decoded (so it appears whole)
  blank: boolean; // there's nothing in the first video's (it may be the second's, then)
}

/** Which of `urls` to show, as `get` has them: the first, or the next if there's nothing in it. */
export async function telling(urls: string[], get: (url: string) => Promise<Blob>): Promise<{ blob: Blob; blank: boolean }> {
  const blob = await get(urls[0]!), blank = blob.size < BLANK;
  return { blob: blank && urls[1] ? await get(urls[1]).catch(() => blob) : blob, blank };
}

/** Whether there's nothing in any of `urls`. */
export const nothingIn = async (urls: string[], get: (url: string) => Promise<Blob>) =>
  urls.length > 0 && (await Promise.all(urls.map(get))).every((b) => b.size < BLANK);

async function fetched(url: string): Promise<Blob> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status}`);
  return res.blob();
}

/** What `ask` answers for some addresses, remembered; what couldn't be had is asked for again next time. */
function remembering<T>(ask: (urls: string[]) => Promise<T>) {
  const asked = new Map<string, Promise<T>>(), here = new Map<string, T>(); // (`here`: for the first frame)
  return {
    here: (urls: string[]) => here.get(urls.join(" ")),
    get(urls: string[]): Promise<T> {
      const key = urls.join(" ");
      let p = asked.get(key);
      if (!p) {
        p = ask(urls).then((x) => (here.set(key, x), x));
        asked.set(key, p);
        p.catch(() => asked.delete(key));
      }
      return p;
    },
  };
}

/** A recording's picture (`pictures`). */
export const pictures = remembering<Picture>((urls) => inSlot(() => telling(urls, fetched)).then(async ({ blob, blank }) => {
  const url = URL.createObjectURL(blob);
  const image = new Image();
  image.src = url;
  await image.decode();
  return { url, blank };
}));

/** Whether nothing was ever plugged in to a recording's first video, so its second is the one to
 * watch: its picture is blank, and so is every other (`pictures[0]`, then its `looks`). One blank
 * moment isn't enough. */
export const emptyFirst = remembering<boolean>(async ([first, ...looks]) =>
  looks.length > 0 && (await nothingIn([first!], fetched)) && nothingIn(looks, fetched));

/** What `emptyFirst` is asked with, for a recording ([]: it has only one video). */
export const looksOf = (it: { pictures?: string[]; looks?: string[] }) => (it.looks?.length && it.pictures?.[0] ? [it.pictures[0], ...it.looks] : []);
