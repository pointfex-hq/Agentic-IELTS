"use client";

import { useEffect, useRef, useState } from "react";

export type AudioMode = "exam" | "practice";
export type SignedAudio = { url: string; expires_at: string };
export type AudioPlayerProps = {
  fetchUrl: () => Promise<SignedAudio>;
  mode: AudioMode;
  onStarted: () => void;
  onEnded: () => void;
  onError: (message: string) => void;
  startAt?: number;
  loop?: { start: number; end: number };
};

export function isExpiredAudioError(error: unknown) {
  return error instanceof Error && /(?:expired|403|audio_already_played)/i.test(error.message);
}

export function clampSeek(value: number, duration: number) {
  return Math.max(0, Math.min(value, Number.isFinite(duration) ? duration : 0));
}

export function AudioPlayer({ fetchUrl, mode, onStarted, onEnded, onError, startAt = 0, loop }: AudioPlayerProps) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const retriedRef = useRef(false);
  const [status, setStatus] = useState("Ready");
  const [started, setStarted] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(startAt);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState(1);

  const loadAndPlay = async (resumeAt = position) => {
    const audio = audioRef.current;
    if (!audio) return;
    try {
      setStatus("Loading audio");
      const signed = await fetchUrl();
      audio.src = signed.url;
      audio.currentTime = resumeAt;
      audio.playbackRate = speed;
      await audio.play();
      setStarted(true);
      setPlaying(true);
      setStatus("Playing");
      onStarted();
    } catch (error) {
      const message = isExpiredAudioError(error) ? "The audio link expired. Please try again." : "Audio could not be started. Please check your connection.";
      setStatus(message);
      onError(message);
    }
  };

  const retryExpiredUrl = async () => {
    if (mode !== "practice" || retriedRef.current) return;
    retriedRef.current = true;
    await loadAndPlay(audioRef.current?.currentTime ?? position);
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (mode !== "practice" || event.target instanceof HTMLInputElement) return;
      const audio = audioRef.current;
      if (!audio) return;
      if (event.key === " ") {
        event.preventDefault();
        if (playing) audio.pause();
        else void audio.play();
      }
      if (event.key === "ArrowLeft") audio.currentTime = clampSeek(audio.currentTime - 10, audio.duration);
      if (event.key === "ArrowRight") audio.currentTime = clampSeek(audio.currentTime + 10, audio.duration);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mode, playing]);

  return <section className="space-y-3" aria-label="Audio player">
    <audio ref={audioRef} preload="metadata" onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onTimeUpdate={(event) => {
      const current = event.currentTarget.currentTime;
      if (loop && current >= loop.end) event.currentTarget.currentTime = loop.start;
      setPosition(current);
    }} onEnded={() => { setPlaying(false); setStatus("Audio finished"); onEnded(); }} onError={() => void retryExpiredUrl()} />
    <p className="sr-only" aria-live="polite">{status}</p>
    {mode === "exam" ? <>{!started && <button type="button" className="rounded bg-brand px-4 py-3 font-semibold text-surface" onClick={() => void loadAndPlay(startAt)}>Start section</button>} {started && <div className="space-y-1" aria-label="Exam audio progress"><progress className="w-full" value={position} max={duration || 1} /><p>{Math.floor(position)} seconds elapsed</p></div>}</> : <div className="space-y-3">
      <div className="flex flex-wrap gap-2"><button type="button" aria-label={playing ? "Pause audio" : "Play audio"} className="rounded bg-brand px-4 py-3 font-semibold text-surface" onClick={() => playing ? audioRef.current?.pause() : (audioRef.current?.src ? void audioRef.current.play() : void loadAndPlay(startAt))}>{playing ? "Pause" : "Play"}</button><button type="button" aria-label="Back 10 seconds" className="rounded border border-line px-3 py-2" onClick={() => { if (audioRef.current) audioRef.current.currentTime = clampSeek(audioRef.current.currentTime - 10, audioRef.current.duration); }}>−10s</button><button type="button" aria-label="Forward 10 seconds" className="rounded border border-line px-3 py-2" onClick={() => { if (audioRef.current) audioRef.current.currentTime = clampSeek(audioRef.current.currentTime + 10, audioRef.current.duration); }}>+10s</button></div>
      <label className="block">Seek <input aria-label="Seek audio" className="w-full" type="range" min="0" max={duration || 0} value={position} onChange={(event) => { const next = Number(event.target.value); setPosition(next); if (audioRef.current) audioRef.current.currentTime = next; }} /></label>
      <label>Speed <select aria-label="Playback speed" value={speed} onChange={(event) => { const next = Number(event.target.value); setSpeed(next); if (audioRef.current) audioRef.current.playbackRate = next; }}><option value="0.75">0.75×</option><option value="1">1×</option><option value="1.25">1.25×</option></select></label>
    </div>}
  </section>;
}
