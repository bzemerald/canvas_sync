// Recordings' videos on their way to files. They're kept here, not in the page that started
// them: the backend goes on fetching when the recording is left, and coming back shows how far
// it's got, with its Stop and how it ended.
import { useEffect, useSyncExternalStore } from "react";
import * as api from "./api";

export type Fetching = { id: string; done: number; total: number }; // (id "": asked for, not started yet)
export type Ended = "done" | "failed" | "stopped";
type Backend = {
  state: (id: string) => Promise<{ state: "running" | Ended; done: number; total: number }>;
  stop: (id: string) => Promise<unknown>;
};

/** The downloads running, by what's fetched (a key), each asked after every `every` ms until it ends. */
export function downloads(backend: Backend, every = 500) {
  const running = new Map<string, Fetching>();
  const ended = new Map<string, Ended>(); // how each ended, till someone's told (`told`)
  const heard = new Set<() => void>();
  const tell = () => heard.forEach((f) => f());
  const end = (key: string, how: Ended) => (running.delete(key), ended.set(key, how), tell());
  const follow = (key: string, id: string) => setTimeout(() => {
    backend.state(id).then((s) => {
      if (s.state !== "running") return end(key, s.state);
      running.set(key, { id, done: s.done, total: s.total });
      tell();
      follow(key, id);
    }, () => end(key, "failed"));
  }, every);
  return {
    subscribe: (f: () => void) => (heard.add(f), () => void heard.delete(f)),
    fetching: (key: string) => running.get(key) ?? null,
    ended: (key: string) => ended.get(key) ?? null,
    /** How it ended has been said. */
    told: (key: string) => void (ended.delete(key) && tell()),
    /** Start one (`begin` asks the backend, and gives its id). False: it's already on its way. */
    async start(key: string, begin: () => Promise<{ id: string }>): Promise<boolean> {
      if (running.has(key)) return false;
      running.set(key, { id: "", done: 0, total: 0 });
      ended.delete(key);
      tell();
      try {
        const { id } = await begin();
        running.set(key, { id, done: 0, total: 0 });
        tell();
        follow(key, id);
      } catch {
        end(key, "failed");
      }
      return true;
    },
    /** One the backend says is running, that isn't known here (the window was loaded again). */
    adopt: (key: string, id: string) => {
      if (running.has(key)) return;
      running.set(key, { id, done: 0, total: 0 });
      tell();
      follow(key, id);
    },
    stop: (key: string) => {
      const id = running.get(key)?.id;
      if (id) void backend.stop(id).catch(() => {});
    },
  };
}

const videos = downloads({ state: api.downloadState, stop: api.stopDownload });
const keyOf = (course: number, recording: string) => `${course}:${recording}`;

/** A recording's video on its way to a file: how far (null: none is), how the last ended (till
 * `told`), starting one and stopping it. */
export function useVideoDownload(course: number, recording: string) {
  const key = keyOf(course, recording);
  useEffect(() => {
    if (videos.fetching(key)) return;
    void api.recordingDownloads(course, recording).then((all) => {
      const going = all.find((d) => d.state === "running");
      if (going) videos.adopt(key, going.id);
    }, () => {});
  }, [key, course, recording]);
  return {
    fetching: useSyncExternalStore(videos.subscribe, () => videos.fetching(key)),
    ended: useSyncExternalStore(videos.subscribe, () => videos.ended(key)),
    told: () => videos.told(key),
    start: (path: string, height: number, which: number[]) => videos.start(key, () => api.downloadRecording(course, recording, path, height, which)),
    stop: () => videos.stop(key),
  };
}
