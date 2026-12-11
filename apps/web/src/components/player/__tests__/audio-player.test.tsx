import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { alreadyPlayedMessage, AudioPlayer, clampSeek, isAlreadyPlayedError, isExpiredAudioError, seekBy } from "../audio-player";

const props = { fetchUrl: vi.fn().mockResolvedValue({ url: "https://audio.test/file.mp3", expires_at: "2026-12-12T00:00:00Z" }), onStarted: vi.fn(), onEnded: vi.fn(), onError: vi.fn() };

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

  it("keeps an exam already-played response distinct from an expired practice URL", () => {
    expect(isAlreadyPlayedError(new Error("audio_already_played"))).toBe(true);
    expect(alreadyPlayedMessage).toContain("each section plays once");
    expect(isExpiredAudioError(new Error("403 expired signed URL"))).toBe(true);
    expect(isExpiredAudioError(new Error("audio_already_played"))).toBe(false);
  });

  it("seeks a mocked audio element within its duration", () => {
    const audio = { currentTime: 22, duration: 30 };
    seekBy(audio, -10);
    expect(audio.currentTime).toBe(12);
    seekBy(audio, 99);
    expect(audio.currentTime).toBe(30);
    expect(clampSeek(-4, 30)).toBe(0);
  });
});
