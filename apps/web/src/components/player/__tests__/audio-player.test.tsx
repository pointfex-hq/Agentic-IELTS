import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { alreadyPlayedMessage, AudioPlayer, clampSeek, handlePracticeShortcut, isAlreadyPlayedError, isExpiredAudioError, isInteractiveTarget, resumeExamPlayback, seekBy, shouldRefetchAfterMediaError } from "../audio-player";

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
    expect(markup).toContain("back 10 seconds");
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

  it("refetches an expired practice URL once, then reports the second failure without another fetch", async () => {
    const fetchUrl = vi.fn().mockResolvedValue({ url: "https://audio.test/retry.mp3", expires_at: "2026-12-12T00:00:00Z" });
    let retried = false;
    if (shouldRefetchAfterMediaError("practice", retried)) {
      retried = true;
      await fetchUrl();
    }
    if (shouldRefetchAfterMediaError("practice", retried)) await fetchUrl();
    expect(fetchUrl).toHaveBeenCalledTimes(1);
    expect(shouldRefetchAfterMediaError("exam", false)).toBe(false);
  });

  it("handles practice shortcuts only outside form controls", () => {
    const audio = { currentTime: 12, duration: 30 };
    expect(handlePracticeShortcut("ArrowRight", { tagName: "DIV", isContentEditable: false } as unknown as EventTarget, audio)).toBe("seeked");
    expect(audio.currentTime).toBe(22);
    expect(handlePracticeShortcut("ArrowLeft", { tagName: "SELECT", isContentEditable: false } as unknown as EventTarget, audio)).toBe("ignored");
    expect(audio.currentTime).toBe(22);
    const table = { tagName: "DIV", isContentEditable: false, closest: (selector: string) => selector.includes("[tabindex='0']") ? {} : null };
    expect(handlePracticeShortcut("ArrowRight", table as unknown as EventTarget, audio)).toBe("ignored");
    expect(isInteractiveTarget({ tagName: "BUTTON", isContentEditable: false } as unknown as EventTarget)).toBe(true);
  });

  it("replays a mocked exam audio element after an external pause but never after it ends", async () => {
    const audio = { play: vi.fn().mockResolvedValue(undefined) };
    await expect(resumeExamPlayback(audio, "exam", true, false)).resolves.toBe(true);
    expect(audio.play).toHaveBeenCalledTimes(1);
    await expect(resumeExamPlayback(audio, "exam", true, true)).resolves.toBe(false);
    await expect(resumeExamPlayback(audio, "practice", true, false)).resolves.toBe(false);
    expect(audio.play).toHaveBeenCalledTimes(1);
  });
});
