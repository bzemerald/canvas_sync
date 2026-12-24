// Where recordings' videos are, asked as the pointer rests on one in a list (lib/ahead.ts), and
// used again for an hour (they last a day).
import { useSyncExternalStore } from "react";
import * as api from "./api";
import { ahead } from "./ahead";
import { type Watched, watching } from "./watched";

const LAST = 3600_000; // ms (not longer: a new recording may get its second video, or another quality)
export const RESTS = 120; // ms the pointer is on a recording until it may be the one that's opened

const keyOf = (course: number, id: string) => `${course}:${id}`;
const partsOf = (key: string): [number, string] => [Number(key.slice(0, key.indexOf(":"))), key.slice(key.indexOf(":") + 1)];

const videos = ahead<api.RecordingMedia>((key, signal, fresh) => api.recordingVideo(...partsOf(key), { signal, fresh }), LAST);

export const foreseeRecording = (course: number, id: string) => videos.foresee(keyOf(course, id));
export const recordingMedia = (course: number, id: string, how: { signal?: AbortSignal; fresh?: boolean }) => videos.get(keyOf(course, id), how);

// How far into each you are (lib/watched.ts).
const watch = watching((key, w) => api.recordingWatched(...partsOf(key), w));
export const noteWatched = (course: number, id: string, at: number, length: number, playing: boolean, before?: Watched | null) =>
  watch.note(keyOf(course, id), at, length, playing, before);
export const leftWatching = (course: number, id: string) => watch.leave(keyOf(course, id));
/** `loaded`: what came with the recording, which may be from before it was watched here. */
export const watchedOf = (course: number, id: string, loaded: Watched | null | undefined) => watch.of(keyOf(course, id)) ?? loaded ?? null;
export const useWatched = (course: number, id: string, loaded: Watched | null | undefined) => useSyncExternalStore(watch.follow, () => watchedOf(course, id, loaded));
