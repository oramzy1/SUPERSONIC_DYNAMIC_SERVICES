/** Browser speech, free and with no backend: speechSynthesis to talk, SpeechRecognition to listen.
 *
 * Voice quality: we rank the voices the browser offers and pick the most natural one. Edge ships
 * free neural "Natural" voices, Chrome has Google's network voices, and Safari has Siri/"Enhanced"
 * voices. "Emotion" comes from per-line moods that nudge pace and pitch, and from speaking each
 * line separately with a short breath in between instead of one flat sentence. */
import { useCallback, useEffect, useRef, useState } from "react";
import type { Line, Mood } from "./steps";

type RecognitionResultEvent = {
  resultIndex: number;
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
};
type RecognitionErrorEvent = { error?: string };
type WindowWithSpeech = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};
type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionResultEvent) => void) | null;
  onerror: ((e: RecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  abort: () => void;
  stop: () => void;
};

const MOODS: Record<Mood, { rate: number; pitch: number; pauseAfter: number }> = {
  warm: { rate: 1.0, pitch: 1.04, pauseAfter: 180 },
  bright: { rate: 1.06, pitch: 1.12, pauseAfter: 140 },
  curious: { rate: 1.0, pitch: 1.07, pauseAfter: 0 },
  calm: { rate: 0.95, pitch: 1.0, pauseAfter: 200 },
  sorry: { rate: 0.94, pitch: 0.96, pauseAfter: 220 },
};

const NOVELTY =
  /(bells|bubbles|zarvox|trinoids|whisper|bad news|good news|boing|cellos|deranged|hysterical|organ|superstar|wobble|jester|albert|fred|junior|ralph|kathy|grandma|grandpa|rocko|shelley|flo|eddy|reed|sandy)/i;
const PLEASANT =
  /(sonia|libby|maisie|aria|jenny|ava|emma|serena|samantha|kate|daniel|ryan|thomas|fenna|colette|google uk english female|google us english)/i;

export function rankVoice(v: SpeechSynthesisVoice, lang: string): number {
  if (NOVELTY.test(v.name)) return -1000;
  let s = 0;
  const base = lang.split("-")[0];
  if (v.lang?.toLowerCase() === lang.toLowerCase()) s += 30;
  else if (v.lang?.toLowerCase().startsWith(base)) s += 15;
  else return -500;
  if (/natural/i.test(v.name)) s += 100;
  if (/neural/i.test(v.name)) s += 90;
  if (/premium/i.test(v.name)) s += 80;
  if (/enhanced|siri/i.test(v.name)) s += 70;
  if (/google/i.test(v.name)) s += 50;
  if (PLEASANT.test(v.name)) s += 15;
  if (/female/i.test(v.name)) s += 3;
  return s;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const MUTE_KEY = "sds_voice_muted";

export function useSpeech(lang = "en-GB") {
  const synth = typeof window !== "undefined" ? window.speechSynthesis : undefined;
  const RecCtor: (new () => Recognition) | undefined =
    typeof window !== "undefined"
      ? (window as WindowWithSpeech).SpeechRecognition ||
        (window as WindowWithSpeech).webkitSpeechRecognition
      : undefined;

  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null);
  const [state, setState] = useState<"idle" | "speaking" | "listening">("idle");
  const [wordTick, setWordTick] = useState(0);
  const [micBlocked, setMicBlocked] = useState(false);
  const [muted, setMutedState] = useState<boolean>(() => {
    try {
      return typeof window !== "undefined" && localStorage.getItem(MUTE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const speakToken = useRef(0);
  const rec = useRef<Recognition | null>(null);

  useEffect(() => {
    if (!synth) return;
    const choose = () => {
      const voices = synth.getVoices();
      if (!voices.length) return;
      const best = [...voices].sort((a, b) => rankVoice(b, lang) - rankVoice(a, lang))[0];
      setVoice(best && rankVoice(best, lang) > -500 ? best : null);
    };
    choose();
    synth.addEventListener?.("voiceschanged", choose);
    return () => synth.removeEventListener?.("voiceschanged", choose);
  }, [synth, lang]);

  const setMuted = useCallback(
    (m: boolean) => {
      setMutedState(m);
      try {
        localStorage.setItem(MUTE_KEY, m ? "1" : "0");
      } catch {
        /* storage unavailable */
      }
      if (m) synth?.cancel();
    },
    [synth],
  );

  const cancel = useCallback(() => {
    speakToken.current++;
    synth?.cancel();
    try {
      rec.current?.abort();
    } catch {
      /* already stopped */
    }
    rec.current = null;
    setState("idle");
  }, [synth]);

  /** Speaks lines one after another. Resolves when finished, or immediately if cancelled/muted. */
  const speak = useCallback(
    async (lines: Line[]) => {
      if (!synth || muted || !lines.length) return;
      const token = ++speakToken.current;
      synth.cancel();
      setState("speaking");
      for (const line of lines) {
        if (token !== speakToken.current) return;
        const m = MOODS[line.mood];
        await new Promise<void>((resolve) => {
          const u = new SpeechSynthesisUtterance(line.text);
          if (voice) u.voice = voice;
          u.lang = voice?.lang ?? lang;
          u.rate = m.rate;
          u.pitch = m.pitch;
          u.onboundary = () => setWordTick((t) => t + 1);
          // Some voices fire no boundary events: keep the visual alive with a gentle beat.
          const beat = setInterval(() => setWordTick((t) => t + 1), 260);
          const done = () => {
            clearInterval(beat);
            resolve();
          };
          u.onend = done;
          u.onerror = done;
          synth.speak(u);
          // Safety net: never hang if a browser drops the end event.
          setTimeout(done, 1500 + line.text.length * 110);
        });
        if (m.pauseAfter) await sleep(m.pauseAfter);
      }
      if (token === speakToken.current) setState("idle");
    },
    [synth, voice, muted, lang],
  );

  /** Listens once. Resolves with the final transcript, or null on silence/abort/error.
   * `quietMs`: stop early if nothing at all is said within this window (used for
   * "I'll save that unless you say otherwise"). */
  const listen = useCallback(
    (onInterim?: (text: string) => void, opts?: { quietMs?: number }) => {
      return new Promise<string | null>((resolve) => {
        if (!RecCtor || micBlocked) return resolve(null);
        const r = new RecCtor();
        rec.current = r;
        r.lang = lang;
        r.interimResults = true;
        r.continuous = false;
        r.maxAlternatives = 1;
        let finalText = "";
        let settled = false;
        let heardAnything = false;
        const quiet = opts?.quietMs
          ? setTimeout(() => {
              if (!heardAnything) {
                try {
                  r.abort();
                } catch {
                  /* already stopped */
                }
              }
            }, opts.quietMs)
          : undefined;
        const finish = (v: string | null) => {
          if (settled) return;
          settled = true;
          if (quiet) clearTimeout(quiet);
          if (rec.current === r) rec.current = null;
          setState("idle");
          resolve(v);
        };
        r.onresult = (e: RecognitionResultEvent) => {
          heardAnything = true;
          let interim = "";
          for (let i = e.resultIndex; i < e.results.length; i++) {
            const t = e.results[i][0].transcript;
            if (e.results[i].isFinal) finalText += t;
            else interim += t;
          }
          onInterim?.((finalText + " " + interim).trim());
        };
        r.onerror = (e: RecognitionErrorEvent) => {
          if (
            e?.error === "not-allowed" ||
            e?.error === "service-not-allowed" ||
            e?.error === "audio-capture"
          )
            setMicBlocked(true);
          finish(finalText.trim() || null);
        };
        r.onend = () => finish(finalText.trim() || null);
        try {
          setState("listening");
          r.start();
        } catch {
          finish(null);
        }
      });
    },
    [RecCtor, lang, micBlocked],
  );

  /** Ends listening now; whatever was already said is still delivered. */
  const stopListening = useCallback(() => {
    try {
      rec.current?.stop();
    } catch {
      /* already stopped */
    }
  }, []);

  useEffect(() => () => cancel(), [cancel]);

  return {
    canSpeak: !!synth,
    canListen: !!RecCtor && !micBlocked,
    micBlocked,
    voiceName: voice?.name ?? null,
    state,
    wordTick,
    muted,
    setMuted,
    speak,
    listen,
    stopListening,
    cancel,
  };
}
