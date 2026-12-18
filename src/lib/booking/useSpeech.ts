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
  const voiceLang = (v.lang ?? "").replace("_", "-").toLowerCase(); // Android writes "nl_NL"
  if (voiceLang === lang.toLowerCase()) s += 30;
  else if (voiceLang.startsWith(base)) s += 15;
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

function bestVoice(synth: SpeechSynthesis, lang: string): SpeechSynthesisVoice | null {
  const best = [...synth.getVoices()].sort((a, b) => rankVoice(b, lang) - rankVoice(a, lang))[0];
  return best && rankVoice(best, lang) > -500 ? best : null;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Why listening isn't working, in words a customer can act on. `fatal` stops auto-listening. */
export type MicProblem = { code: string; title: string; help: string; fatal: boolean };

const PROBLEMS: Record<string, Omit<MicProblem, "code">> = {
  "not-allowed": {
    title: "Microphone access is blocked",
    help: "Click the icon at the left of the address bar, set Microphone to Allow, then reload the page. On Windows, also check Settings → Privacy & security → Microphone → “Let desktop apps access your microphone”.",
    fatal: true,
  },
  "audio-capture": {
    title: "No microphone found",
    help: "Check that a microphone is connected and not muted, and that Chrome is using it: chrome://settings/content/microphone.",
    fatal: true,
  },
  network: {
    title: "Chrome can't reach its speech service",
    help: "Chrome sends speech to Google to turn it into text, so it needs internet access to Google. A VPN, firewall or ad blocker can block this. Try again, try Microsoft Edge, or tap and type instead.",
    fatal: true,
  },
  "language-not-supported": {
    title: "Speech recognition isn't available in this language here",
    help: "Try the latest Chrome or Edge, or tap and type instead.",
    fatal: true,
  },
  "heard-no-text": {
    title: "Your microphone works, but no words are coming back",
    help: "Chrome can hear you, but its speech service isn't returning text. This usually means it can't reach Google (VPN, firewall, or a Chrome build without Google services such as Brave or Chromium). Try Microsoft Edge, or tap and type.",
    fatal: true,
  },
  "silent-mic": {
    title: "I can't hear any sound from your microphone",
    help: "If you're speaking, Chrome may be using the wrong or a muted microphone. Click the microphone icon in the address bar to pick the right one, check it isn't muted, and on Windows check Settings → Privacy & security → Microphone.",
    fatal: false,
  },
};
PROBLEMS["service-not-allowed"] = PROBLEMS["not-allowed"];

function problem(code: string): MicProblem | null {
  const p = PROBLEMS[code];
  return p ? { code, ...p } : null;
}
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
  // Support is reported only after mount: the server can't know it, and the first render must match.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const [muted, setMutedState] = useState<boolean>(() => {
    try {
      return typeof window !== "undefined" && localStorage.getItem(MUTE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const speakToken = useRef(0);
  const rec = useRef<Recognition | null>(null);
  const [micProblem, setMicProblem] = useState<MicProblem | null>(null);
  const problemRef = useRef<MicProblem | null>(null);
  const [level, setLevel] = useState(0);
  const meter = useRef<{ stream: MediaStream; ctx: AudioContext; raf: number } | null>(null);
  const peak = useRef(0);
  const meterIdle = useRef<ReturnType<typeof setTimeout> | null>(null);
  const emptyStreak = useRef({ loud: 0, silent: 0 });

  const report = useCallback((p: MicProblem | null) => {
    problemRef.current = p;
    setMicProblem(p);
    if (p) console.warn(`[voice] ${p.code}: ${p.title}`);
  }, []);

  /** Live input level (0..1) from the microphone, so people can see they're being heard. */
  const startMeter = useCallback(async () => {
    if (meter.current || typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia)
      return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new AudioContext();
      void ctx.resume();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      let last = 0;
      const tick = (t: number) => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        const lvl = Math.min(1, rms * 6);
        peak.current = Math.max(peak.current, lvl);
        if (t - last > 80) {
          last = t;
          setLevel(lvl);
        }
        if (meter.current) meter.current.raf = requestAnimationFrame(tick);
      };
      meter.current = { stream, ctx, raf: requestAnimationFrame(tick) };
    } catch (e) {
      const name = (e as { name?: string })?.name;
      if (name === "NotAllowedError" || name === "SecurityError") {
        setMicBlocked(true);
        report(problem("not-allowed"));
      } else if (name === "NotFoundError" || name === "NotReadableError") {
        report(problem("audio-capture"));
      }
    }
  }, [report]);

  const stopMeter = useCallback(() => {
    const m = meter.current;
    if (!m) return;
    meter.current = null;
    cancelAnimationFrame(m.raf);
    m.stream.getTracks().forEach((tr) => tr.stop());
    void m.ctx.close();
    setLevel(0);
  }, []);

  useEffect(() => {
    if (!synth) return;
    const choose = () => setVoice(bestVoice(synth, lang));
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
      // Picked now, not from state: right after a language switch the state is one render behind.
      const voice = bestVoice(synth, lang);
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
    [synth, muted, lang],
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
        let errorCode: string | null = null;
        peak.current = 0;
        if (meterIdle.current) clearTimeout(meterIdle.current);
        void startMeter();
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
          // Release the microphone shortly after listening ends (unless listening resumes).
          meterIdle.current = setTimeout(stopMeter, 2000);
          // Work out why nothing came back, so the customer gets a useful message.
          if (v) {
            emptyStreak.current = { loud: 0, silent: 0 };
            if (problemRef.current && !problemRef.current.fatal) report(null);
          } else if (errorCode && PROBLEMS[errorCode]) {
            report(problem(errorCode));
          } else if (errorCode !== "aborted" && !opts?.quietMs && meter.current) {
            if (peak.current > 0.12) {
              emptyStreak.current.loud++;
              if (emptyStreak.current.loud >= 2) report(problem("heard-no-text"));
            } else if (peak.current < 0.015) {
              emptyStreak.current.silent++;
              if (emptyStreak.current.silent >= 2) report(problem("silent-mic"));
            }
          }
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
          errorCode = e?.error ?? "unknown";
          if (errorCode !== "aborted" && errorCode !== "no-speech")
            console.warn("[voice] recognition error:", errorCode);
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
    [RecCtor, lang, micBlocked, startMeter, stopMeter, report],
  );

  /** Ends listening now; whatever was already said is still delivered. */
  const stopListening = useCallback(() => {
    try {
      rec.current?.stop();
    } catch {
      /* already stopped */
    }
  }, []);

  useEffect(
    () => () => {
      cancel();
      stopMeter();
    },
    [cancel, stopMeter],
  );

  return {
    canSpeak: mounted && !!synth,
    canListen: mounted && !!RecCtor && !micBlocked,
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
    /** Live microphone level 0..1 (only while the meter runs). */
    level,
    /** Current listening problem, if any, with a customer-facing explanation. */
    micProblem,
    /** True when the last problem means auto-listening should stop. */
    isBlocked: () => !!problemRef.current?.fatal,
    clearProblem: () => {
      emptyStreak.current = { loud: 0, silent: 0 };
      report(null);
    },
    stopMeter,
  };
}
