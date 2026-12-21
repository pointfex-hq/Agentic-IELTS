"use client";

import { useEffect, useRef, useState } from "react";

import { browserUrl } from "@/lib/api/client";

export type AudioMode = "exam" | "practice";
export type SignedAudio = { url: string; expires_at: string };
export type AudioPlayerProps = {
  /** Reject with an Error whose message contains the API error code (for example `audio_already_played` or `expired`). */
  fetchUrl: () => Promise<SignedAudio>;
  mode: AudioMode;
  onStarted: () => void;
  onEnded: () => void;
  onError: (message: string) => void;
  startAt?: number;
  loop?: { start: number; end: number };
};

type AudioLike = Pick<HTMLAudioElement, "currentTime" | "duration" | "play">;

export const alreadyPlayedMessage = "You have already played the audio for this section. In exam mode each section plays once.";

export function isAlreadyPlayedError(error: unknown) {
  return error instanceof Error && /audio_already_played/i.test(error.message);
}

export function isExpiredAudioError(error: unknown) {
  return error instanceof Error && /(?:expired|403)/i.test(error.message);
}

export function clampSeek(value: number, duration: number) {
  return Math.max(0, Math.min(value, Number.isFinite(duration) ? duration : 0));
}

export function seekBy(audio: Pick<AudioLike, "currentTime" | "duration">, seconds: number) {
  audio.currentTime = clampSeek(audio.currentTime + seconds, audio.duration);
}

export function isInteractiveTarget(target: EventTarget | null) {
  const element = target as HTMLElement | null;
  if (!element) return false;
  // Arrow keys scroll a focused table, and the submit dialog covers the player.
  return element.isContentEditable || ["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(element.tagName) || Boolean(element.closest?.("[contenteditable=true], input, textarea, select, button, summary, dialog, [tabindex='0']"));
}

export function shouldRefetchAfterMediaError(mode: AudioMode, alreadyRetried: boolean) {
  return mode === "practice" && !alreadyRetried;
}

export function shouldResumeExamAudio(mode: AudioMode, started: boolean, ended: boolean) {
  return mode === "exam" && started && !ended;
}

export async function resumeExamPlayback(audio: Pick<HTMLAudioElement, "play">, mode: AudioMode, started: boolean, ended: boolean) {
  if (!shouldResumeExamAudio(mode, started, ended)) return false;
  await audio.play();
  return true;
}

export function handlePracticeShortcut(key: string, target: EventTarget | null, audio: Pick<HTMLAudioElement, "currentTime" | "duration">) {
  if (isInteractiveTarget(target)) return "ignored" as const;
  if (key === "ArrowLeft") {
    seekBy(audio, -10);
    return "seeked" as const;
  }
  if (key === "ArrowRight") {
    seekBy(audio, 10);
    return "seeked" as const;
  }
  return key === " " ? "toggle" as const : "ignored" as const;
}

export function AudioPlayer({ fetchUrl, mode, onStarted, onEnded, onError, startAt = 0, loop }: AudioPlayerProps) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const signedRef = useRef<SignedAudio | undefined>(undefined);
  const loadingRef = useRef(false);
  const startedRef = useRef(false);
  const endedRef = useRef(false);
  const retriedRef = useRef(false);
  const [status, setStatus] = useState("Ready");
  const [started, setStarted] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [position, setPosition] = useState(startAt);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [canResume, setCanResume] = useState(false);

  const fail = (message: string) => {
    setPlaying(false);
    setLoading(false);
    setStatus(message);
    onError(message);
  };

  const playSignedAudio = async (audio: HTMLAudioElement, resumeAt: number) => {
    try {
      audio.currentTime = mode === "practice" && audio.ended ? startAt : resumeAt;
      audio.playbackRate = speed;
      await audio.play();
      retriedRef.current = false;
      setCanResume(false);
      setPlaying(true);
      setStatus("Playing");
      if (!startedRef.current) {
        startedRef.current = true;
        setStarted(true);
        onStarted();
      }
      return true;
    } catch {
      setCanResume(true);
      fail("Audio could not start. Please use Resume audio to try again.");
      return false;
    }
  };

  const startPlayback = async (resumeAt = position, forceRefetch = false) => {
    const audio = audioRef.current;
    if (!audio || loadingRef.current) return;
    loadingRef.current = true;
    setLoading(true);
    endedRef.current = false;
    if (mode === "exam") setStarted(true);

    try {
      if (forceRefetch || !signedRef.current) {
        setStatus("Loading audio");
        signedRef.current = await fetchUrl();
        audio.src = browserUrl(signedRef.current.url);
      }
      await playSignedAudio(audio, resumeAt);
    } catch (error) {
      const alreadyPlayed = isAlreadyPlayedError(error) && mode === "exam";
      if (mode === "exam" && !alreadyPlayed) setStarted(false);
      const message = alreadyPlayed
        ? alreadyPlayedMessage
        : isExpiredAudioError(error)
          ? "The audio link expired. Please try again."
          : "Audio could not be loaded. Please check your connection and try again.";
      fail(message);
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  };

  const retryExpiredUrl = async () => {
    if (!shouldRefetchAfterMediaError(mode, retriedRef.current)) {
      fail("We could not play this audio. Please try again later.");
      return;
    }
    retriedRef.current = true;
    signedRef.current = undefined;
    await startPlayback(audioRef.current?.currentTime ?? position, true);
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      // Alt + arrow is the browser's back and forward.
      if (mode !== "practice" || event.altKey || event.ctrlKey || event.metaKey) return;
      const audio = audioRef.current;
      if (!audio) return;
      const action = handlePracticeShortcut(event.key, event.target, audio);
      if (action === "ignored") return;
      if (action === "toggle") {
        event.preventDefault();
        if (playing) audio.pause();
        else if (audio.src) void playSignedAudio(audio, audio.currentTime);
        else void startPlayback(startAt);
      } else if (action === "seeked") {
        event.preventDefault();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // These handlers intentionally use the current render's playback state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, playing, speed, startAt]);

  useEffect(() => {
    if (mode !== "exam") return;
    const mediaSession = (navigator as Navigator & { mediaSession?: MediaSession }).mediaSession;
    if (!mediaSession) return;
    const ignore = () => undefined;
    mediaSession.setActionHandler("pause", ignore);
    mediaSession.setActionHandler("seekbackward", ignore);
    mediaSession.setActionHandler("seekforward", ignore);
    mediaSession.setActionHandler("seekto", ignore);
    return () => {
      mediaSession.setActionHandler("pause", null);
      mediaSession.setActionHandler("seekbackward", null);
      mediaSession.setActionHandler("seekforward", null);
      mediaSession.setActionHandler("seekto", null);
    };
  }, [mode]);

  return <section className="space-y-3" aria-label="Audio player">
    <audio
      ref={audioRef}
      preload="metadata"
      onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)}
      onPlay={() => { setPlaying(true); setStatus("Playing"); }}
      onPause={(event) => {
        setPlaying(false);
        void resumeExamPlayback(event.currentTarget, mode, startedRef.current, endedRef.current || event.currentTarget.ended).catch(() => {
          setCanResume(true);
          fail("Audio could not start. Please use Resume audio to try again.");
        });
      }}
      onWaiting={() => setStatus("Audio is buffering")}
      onStalled={() => setStatus("Audio is buffering")}
      onPlaying={() => setStatus("Playing")}
      onTimeUpdate={(event) => {
        const current = event.currentTarget.currentTime;
        if (loop && current >= loop.end) event.currentTarget.currentTime = loop.start;
        setPosition(current);
      }}
      onEnded={() => { endedRef.current = true; setPlaying(false); setStatus("Audio finished"); onEnded(); }}
      onError={() => void retryExpiredUrl()}
    />
    <p aria-live="polite">{status}</p>
    {canResume && <button type="button" className="rounded border border-line px-3 py-2" onClick={() => { const audio = audioRef.current; if (audio) void playSignedAudio(audio, audio.currentTime); }}>Resume audio</button>}
    {mode === "exam" ? <>
      {!started && <button type="button" disabled={loading} className="rounded bg-brand px-4 py-3 font-semibold text-surface disabled:opacity-60" onClick={() => void startPlayback(startAt)}>Start section</button>}
      {started && <div className="space-y-1"><progress aria-label="Exam audio progress" className="w-full" value={position} max={duration || 1} /><p>{Math.floor(position)} seconds elapsed</p></div>}
    </> : <div className="space-y-3">
      <div className="flex flex-wrap gap-2"><button type="button" disabled={loading} aria-label={playing ? "Pause audio" : "Play audio"} className="rounded bg-brand px-4 py-3 font-semibold text-surface disabled:opacity-60" onClick={() => { const audio = audioRef.current; if (!audio) return; if (playing) audio.pause(); else if (audio.src) void playSignedAudio(audio, audio.currentTime); else void startPlayback(startAt); }}>{playing ? "Pause" : "Play"}</button><button type="button" className="rounded border border-line px-3 py-2" onClick={() => { if (audioRef.current) seekBy(audioRef.current, -10); }}>−10s<span className="sr-only">, back 10 seconds</span></button><button type="button" className="rounded border border-line px-3 py-2" onClick={() => { if (audioRef.current) seekBy(audioRef.current, 10); }}>+10s<span className="sr-only">, forward 10 seconds</span></button></div>
      <label className="block">Seek <input aria-label="Seek audio" className="w-full" type="range" min="0" max={duration || 0} value={position} aria-valuetext={`${Math.floor(position)} of ${Math.floor(duration)} seconds`} onChange={(event) => { const next = Number(event.target.value); setPosition(next); if (audioRef.current) audioRef.current.currentTime = next; }} /></label>
      <label className="inline-flex items-center gap-2">Speed <select aria-label="Playback speed" className="rounded border border-line bg-surface px-2" value={speed} onChange={(event) => { const next = Number(event.target.value); setSpeed(next); if (audioRef.current) audioRef.current.playbackRate = next; }}><option value="0.75">0.75×</option><option value="1">1×</option><option value="1.25">1.25×</option></select></label>
    </div>}
  </section>;
}
