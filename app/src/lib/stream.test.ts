import { describe, expect, it } from "vitest";
import { AUTO, type Rendition, rendition, sourceOf } from "./stream";

const video: Rendition[] = [360, 540, 720, 1080].map((height) => ({ height, url: `${height}.mp4`, size: 0, stream: `${height}.m3u8` }));

describe("where a recording's video is played from", () => {
  it("is streamed: in whichever quality the network takes, or the one chosen", () => {
    expect(sourceOf(video, "all.m3u8", AUTO)).toEqual({ url: "all.m3u8", streamed: true });
    expect(sourceOf(video, "all.m3u8", 540)).toEqual({ url: "540.m3u8", streamed: true });
    expect(sourceOf(video, "all.m3u8", 600)).toEqual({ url: "540.m3u8", streamed: true });
  });
  it("is the MP4 when the stream failed, or there's none", () => {
    expect(sourceOf(video, "all.m3u8", AUTO, ["all.m3u8"])).toEqual({ url: "720.mp4", streamed: false });
    expect(sourceOf(video, null, AUTO)).toEqual({ url: "720.mp4", streamed: false });
    expect(sourceOf([{ height: 360, url: "a.mp4", size: 0 }], null, 720)).toEqual({ url: "a.mp4", streamed: false });
    expect(sourceOf([], null, AUTO)).toBeUndefined();
  });
  it("in a quality it has: the sharpest no taller, or the smallest", () => {
    expect(rendition(video, 200)?.height).toBe(360);
    expect(rendition(video, 2160)?.height).toBe(1080);
  });
});
