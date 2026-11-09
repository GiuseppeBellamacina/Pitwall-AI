import { useEffect, useRef, useState } from "react";
import { onVolumes, voiceLevel } from "../audio/settings";

export const VOICE_RATE = 1.15; // commentary playback speed (1 = as synthesized); keep equal to VOICE_RATE in .env

/** The commentary voice: plays the audio the tts announces, one line at a time; a line waiting is replaced by a newer one. */
export function useVoice(audio: { url: string; text: string } | null) {
  const [voice, setVoice] = useState(false);
  const player = useRef<HTMLAudioElement | null>(null);
  const [spoken, setSpoken] = useState<string | null>(null); // text of the line being spoken

  // one line queued while another is spoken (the commentator paces them); a newer one replaces it
  const queued = useRef<{ url: string; text: string } | null>(null);
  const busy = useRef(false); // an audio is being played (set from creation: play() resolves a moment later)
  const playNext = useRef<() => void>(() => {});
  playNext.current = () => {
    const n = queued.current;
    queued.current = null;
    busy.current = !!n;
    if (!n) return;
    const a = new Audio(n.url);
    player.current = a;
    a.volume = voiceLevel();
    a.playbackRate = VOICE_RATE; // the synthesized voice is a bit slow; pitch is preserved by default
    a.onplay = () => setSpoken(n.text);
    a.onended = a.onerror = () => {
      setSpoken((t) => (t === n.text ? null : t));
      playNext.current();
    };
    a.play().catch(() => {
      setSpoken(null);
      playNext.current();
    });
  };
  useEffect(
    () =>
      onVolumes(() => {
        if (player.current) player.current.volume = voiceLevel();
      }),
    [],
  );
  useEffect(() => {
    if (!voice || !audio) return;
    queued.current = { url: audio.url, text: audio.text };
    if (!busy.current) playNext.current();
  }, [audio, voice]);

  const toggleVoice = () => {
    if (voice) {
      queued.current = null;
      busy.current = false;
      player.current?.pause();
      setSpoken(null);
    }
    setVoice(!voice);
  };
  return { voice, spoken, toggleVoice };
}
