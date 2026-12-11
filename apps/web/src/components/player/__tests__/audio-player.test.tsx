import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AudioPlayer, clampSeek, isExpiredAudioError } from "../audio-player";

const props = { fetchUrl: vi.fn().mockResolvedValue({ url: "https://audio.test/file.mp3", expires_at: "2026-12-11T00:00:00Z" }), onStarted: vi.fn(), onEnded: vi.fn(), onError: vi.fn() };

describe("AudioPlayer", () => {
  it("keeps exam controls to a single start action and visible progress", () => {
    const markup = renderToStaticMarkup(<AudioPlayer {...props} mode="exam" />);
    expect(markup).toContain("Start section");
    expect(markup).not.toContain("Seek audio");
    expect(markup).not.toContain("Pause audio");
  });

  it("renders accessible practice controls", () => {
    const markup = renderToStaticMarkup(<AudioPlayer {...props} mode="practice" />);
    expect(markup).toContain('aria-label="Play audio"');
    expect(markup).toContain('aria-label="Seek audio"');
    expect(markup).toContain('aria-label="Back 10 seconds"');
    expect(markup).toContain('aria-label="Playback speed"');
  });

  it("clamps seek positions and recognises expired URL errors", () => {
    expect(clampSeek(-4, 30)).toBe(0);
    expect(clampSeek(40, 30)).toBe(30);
    expect(isExpiredAudioError(new Error("403 expired signed URL"))).toBe(true);
  });
});
