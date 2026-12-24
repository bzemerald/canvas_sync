// Where recordings' videos are, asked as the pointer rests on one in a list (lib/ahead.ts), and
// used again for an hour (they last a day).
import * as api from "./api";
import { ahead } from "./ahead";

const LAST = 3600_000; // ms (not longer: a new recording may get its second video, or another quality)
export const RESTS = 120; // ms the pointer is on a recording until it may be the one that's opened

const videos = ahead<api.RecordingMedia>((key, signal, fresh) => {
  const [course, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  return api.recordingVideo(Number(course), id, { signal, fresh });
}, LAST);

export const foreseeRecording = (course: number, id: string) => videos.foresee(`${course}:${id}`);
export const recordingMedia = (course: number, id: string, how: { signal?: AbortSignal; fresh?: boolean }) => videos.get(`${course}:${id}`, how);
