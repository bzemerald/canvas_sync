// The pictures of recordings in a list, from Kaltura (no sign-in needed).
import { slots } from "./slots";

// A picture this small (320 px wide, in bytes) has nothing in it: black, or a room's "No signal".
// (In 2026, of 421: those were 407 to 2662; only three with something in them, a line on a plain
// slide, were under this, and their second is the lecturer.)
const BLANK = 2800;

const inSlot = slots(4);
const found = new Map<string, Promise<string>>(); // by the first one's address
const here = new Map<string, string>(); // those that are in: drawn on the first frame

/** Which of `urls` to show, as `get` has them: the first, or the next if there's nothing in it. */
export async function telling(urls: string[], get: (url: string) => Promise<Blob>): Promise<Blob> {
  const first = await get(urls[0]!);
  if (first.size >= BLANK || !urls[1]) return first;
  return get(urls[1]).catch(() => first);
}

async function fetched(url: string): Promise<Blob> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status}`);
  return res.blob();
}

const keyOf = (urls: string[]) => urls.join(" ");
export const pictureHere = (urls: string[]) => here.get(keyOf(urls));

/** A recording's picture, as an object URL, decoded (so it appears whole). One that couldn't be had is asked for again next time. */
export function picture(urls: string[]): Promise<string> {
  const key = keyOf(urls);
  let p = found.get(key);
  if (!p) {
    p = inSlot(() => telling(urls, fetched)).then(async (blob) => {
      const url = URL.createObjectURL(blob);
      const image = new Image();
      image.src = url;
      await image.decode();
      here.set(key, url);
      return url;
    });
    found.set(key, p);
    p.catch(() => found.delete(key));
  }
  return p;
}
