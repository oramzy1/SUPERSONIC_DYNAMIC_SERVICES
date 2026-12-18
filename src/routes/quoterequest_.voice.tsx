import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Keyboard,
  Mic,
  MicOff,
  Pencil,
  Upload,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import logo from "@/assets/images/logo.png";
import { useAuth } from "@/contexts/AuthContext";
import { quotesApi } from "@/lib/api";
import { showErrorText, showInfo } from "@/lib/toast";
import { VoiceOrb } from "@/components/booking/VoiceOrb";
import { quoteSchema, stageQuoteForSubmit, type QuoteFormData } from "@/lib/booking/schema";
import {
  detectCommand,
  matchOption,
  matchOptionEdits,
  parseReview,
  parseYesNo,
  readSpoken,
  stripChangeWords,
  toISODate,
  type InputKind,
} from "@/lib/booking/parse";
import {
  activeSteps,
  linesFor,
  readBack,
  shortService,
  STEPS,
  type Answers,
  type Ctx,
  type Line,
  type Step,
} from "@/lib/booking/steps";
import {
  locale,
  preferredLang,
  rememberLang,
  translator,
  type Lang,
  type Translate,
} from "@/lib/booking/i18n";
import { useSpeech, type MicProblem } from "@/lib/booking/useSpeech";

export const Route = createFileRoute("/quoterequest_/voice")({
  component: GuidedBooking,
});

const DRAFT_KEY = "sds_voice_draft";
type Phase = "intro" | "steps" | "review";
type Draft = { answers: Answers; stepId: string; phase: Phase; history: string[]; voice: boolean };

function loadDraft(): Draft | null {
  try {
    const raw = sessionStorage.getItem(DRAFT_KEY);
    return raw ? (JSON.parse(raw) as Draft) : null;
  } catch {
    return null;
  }
}

const isEmpty = (v: unknown) =>
  v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);

const AUTO_ACCEPT_MS = 3500; // unclear answers save themselves after this much silence
const MAX_SILENT_TURNS = 6; // then listening pauses until the mic is tapped

function inputKindFor(s: Step): InputKind {
  if (s.id === "fromAddress" || s.id === "toAddress") return "address";
  if (["postcode", "date", "email", "phone", "weight", "longtext"].includes(s.kind))
    return s.kind as InputKind;
  return "text";
}

const RETRY_LINE: Partial<Record<Step["kind"], string>> = {
  date: "Sorry, which date was that? Something like “the fourteenth of March” works.",
  email: "I couldn't make out an email address. Try spelling it out, letter by letter.",
  phone: "I didn't get the whole number. Could you say it again, digit by digit?",
  postcode:
    "That didn't sound like a postcode. Could you say it again? Four numbers, then two letters.",
};

function nudgeFor(s: Step, c: Ctx, t: Translate): string {
  if (s.kind === "choice" || s.kind === "multi") {
    const first = s.options?.(c)[0]?.label.split("/")[0];
    return first
      ? t("Take your time. Just read out the one you want, like “{first}”.", { first })
      : t("Take your time. Just read out the one you want.");
  }
  if (s.kind === "upload") return t("Tap the box to add a video, or just say skip.");
  if (s.optional) return t("Take your time. Or say skip if you'd rather leave this one.");
  return t("Take your time. Just say it whenever you're ready, or type it if that's easier.");
}

/** Commands in a spoken answer. In longer free text ("there's a piano in the back room") words
 * like "back" are part of the answer, not an instruction. */
function commandIn(s: Step, text: string) {
  const free = ["text", "longtext"].includes(s.kind);
  return free && text.trim().split(/\s+/).length > 4 ? null : detectCommand(text);
}

function GuidedBooking() {
  const navigate = useNavigate();
  const reduce = useReducedMotion();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const [lang, setLang] = useState<Lang>("en");
  const t = useMemo(() => translator(lang), [lang]);
  const speech = useSpeech(locale(lang));

  const resume = useMemo(() => {
    const d = loadDraft();
    return d && d.phase !== "intro" ? d : null;
  }, []);
  const [answers, setAnswers] = useState<Answers>(resume?.answers ?? { additionalServices: [] });
  const [stepId, setStepId] = useState<string>(resume?.stepId ?? STEPS[0].id);
  // Always open on the intro: browsers only allow speech after a click, so resuming needs one.
  const [phase, setPhase] = useState<Phase>("intro");
  const [history, setHistory] = useState<string[]>(resume?.history ?? []);
  const [voice, setVoice] = useState<boolean>(false);
  const [returnToReview, setReturnToReview] = useState(false);
  const [interim, setInterim] = useState("");
  const [heard, setHeard] = useState<{ stepId: string; value: unknown; auto: boolean } | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const [thinking, setThinking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [hasResume, setHasResume] = useState(false);
  // After mount, so the server-rendered page and the first browser render match.
  useEffect(() => {
    setLang(preferredLang());
    setHasResume(!!resume);
  }, [resume]);

  const answersRef = useRef(answers);
  answersRef.current = answers;
  const run = useRef(0); // bumped whenever a voice turn must stop (tap, typing, navigation)
  const seedBase = useMemo(() => Math.floor(Math.random() * 1000), []);
  const prevStepRef = useRef<Step | null>(null);

  const steps = useMemo(() => activeSteps(answers, lang), [answers, lang]);
  const step = steps.find((s) => s.id === stepId) ?? steps[0];
  const index = steps.indexOf(step);
  const progress = phase === "review" ? 1 : phase === "intro" ? 0 : index / steps.length;

  const ctx: Ctx = useMemo(
    () => ({
      a: answers,
      firstName: user?.full_name?.split(" ")[0],
      accountName: user?.full_name,
      accountEmail: user?.email,
      voice,
      lang,
    }),
    [answers, user, voice, lang],
  );
  const ctxRef = useRef(ctx);
  ctxRef.current = ctx;

  // ── Persistence & auth (same rule as the classic form: sign in before booking) ──
  useEffect(() => {
    if (phase === "intro") return;
    try {
      sessionStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({ answers, stepId, phase, history, voice } satisfies Draft),
      );
    } catch {
      /* private mode */
    }
  }, [answers, stepId, phase, history, voice]);

  useEffect(() => {
    if (authLoading || isAuthenticated) return;
    showInfo(translator(preferredLang())("Please sign in to request your quote."));
    navigate({
      to: "/login" as any,
      search: { redirect: "/quoterequest/voice" } as any,
      replace: true,
    });
  }, [authLoading, isAuthenticated, navigate]);

  // ── Handlers. Plain functions, re-created every render; async voice turns call them through
  // `h.current` so they always see the latest state, never a stale closure. ──
  const setField = (field: keyof Answers, value: unknown) => {
    setError(null);
    setAnswers((a) => ({ ...a, [field]: value }));
  };

  const stopVoiceTurn = () => {
    run.current++;
    speech.cancel();
    setInterim("");
    setThinking(false);
  };

  const goTo = (id: string, opts?: { pushHistory?: boolean }) => {
    run.current++;
    speech.cancel();
    setInterim("");
    setHeard(null);
    setError(null);
    if (opts?.pushHistory !== false) setHistory((hs) => [...hs, stepId]);
    prevStepRef.current = STEPS.find((s) => s.id === stepId) ?? null;
    setStepId(id);
  };

  const advance = (a: Answers = answersRef.current) => {
    const current = STEPS.find((s) => s.id === stepId)!;
    const value = current.field ? a[current.field] : undefined;
    const msg = current.validate?.(value, a) ?? null;
    if (msg) {
      setError(t(msg));
      return false;
    }
    if (
      !current.optional &&
      current.kind !== "account" &&
      current.kind !== "upload" &&
      isEmpty(value)
    ) {
      setError(t("Please answer this one before we continue."));
      return false;
    }
    if (current.kind === "account" && a.useAccount === undefined) {
      setError(t("Please choose one of the options."));
      return false;
    }
    const list = activeSteps(a);
    const pos = list.findIndex((s) => s.id === stepId);
    const next = list[pos + 1];
    if (returnToReview || !next) {
      run.current++;
      speech.cancel();
      prevStepRef.current = current;
      setReturnToReview(false);
      setHeard(null);
      setPhase("review");
      return true;
    }
    goTo(next.id);
    return true;
  };

  const back = () => {
    if (phase === "review") {
      setPhase("steps");
      return;
    }
    const prev = history[history.length - 1];
    if (!prev) {
      stopVoiceTurn();
      setPhase("intro");
      return;
    }
    setHistory((hs) => hs.slice(0, -1));
    goTo(prev, { pushHistory: false });
  };

  const say = async (lines: Line[], id: number) => {
    if (id !== run.current) return false;
    await speech.speak(lines);
    return id === run.current;
  };

  // One pending move per question: repeated taps, keys or voice results can't skip ahead.
  const pendingFor = useRef<string | null>(null);
  const commitAndAdvance = (field: keyof Answers | undefined, value: unknown) => {
    if (pendingFor.current === stepId) return;
    pendingFor.current = stepId;
    const a = field ? { ...answersRef.current, [field]: value } : answersRef.current;
    if (field) setAnswers(a);
    setHeard(null);
    // Let the selection animation land before moving on.
    setTimeout(
      () => {
        if (!h.current.advance(a)) pendingFor.current = null; // rejected: let them try again
      },
      reduce ? 0 : 550,
    );
  };

  const chooseAccount = (useIt: boolean) => {
    if (pendingFor.current === stepId) return;
    pendingFor.current = stepId;
    const a: Answers = useIt
      ? {
          ...answersRef.current,
          useAccount: true,
          name: user?.full_name ?? "",
          email: user?.email ?? "",
        }
      : { ...answersRef.current, useAccount: false };
    setAnswers(a);
    setTimeout(
      () => {
        if (!h.current.advance(a)) pendingFor.current = null;
      },
      reduce ? 0 : 400,
    );
  };

  const explained = useRef(false); // the "I'll save that unless you say no" tip is said once

  /** Unclear answers: read back, then save automatically unless the customer objects within a
   * few seconds. Saying something else counts as a correction (or, for the description, as more
   * detail). Taps on "Correct" / "Edit" work throughout. */
  const softConfirm = async (s: Step, value: unknown, id: number): Promise<void> => {
    const H = h.current;
    setHeard({ stepId: s.id, value, auto: false });
    const shown =
      s.kind === "choice"
        ? (s.options?.(ctxRef.current).find((o) => o.v === value)?.label ?? String(value))
        : readBack(s, value, lang);
    const tip = !explained.current;
    explained.current = true;
    const line =
      s.kind === "longtext"
        ? tip
          ? t("Got that. Keep talking to add more, or I'll save it in a moment.")
          : t("Got it. Anything to add?")
        : tip
          ? t("{shown}. I'll save that, unless you say no.", { shown })
          : `${shown}.`;
    if (!(await H.say([{ text: line, mood: "curious" }], id))) return;
    if (!speech.canListen) return; // no microphone: the card waits for a tap
    setHeard({ stepId: s.id, value, auto: true });
    const text = await speech.listen(setInterim, { quietMs: AUTO_ACCEPT_MS });
    if (id !== run.current) return;
    setInterim("");
    if (!text) return H.commitAndAdvance(s.field, value); // silence = accepted
    const n = text.trim().split(/\s+/).length;
    const yn = parseYesNo(text);
    if (yn === true && n <= 4) return H.commitAndAdvance(s.field, value);
    const cmd = commandIn(s, text);
    if (cmd === "back") return H.back();
    if (cmd === "stop") return H.stopVoiceTurn();
    if (yn === false && n <= 3) {
      setHeard(null);
      if (await H.say([{ text: t("Okay, tell me again."), mood: "calm" }], id))
        return H.listenTurn(s, id);
      return;
    }
    setHeard(null);
    if (s.kind === "longtext") return H.softConfirm(s, `${String(value)} ${text.trim()}`, id);
    return H.handleUtterance(s, text, id); // a correction: treat it as the new answer
  };

  /** One spoken answer for a question: commands, then reading the answer for its type. */
  const handleUtterance = async (s: Step, text: string, id: number): Promise<void> => {
    const H = h.current;
    setThinking(true);
    setTimeout(() => setThinking(false), 400);
    const cmd = commandIn(s, text);
    if (cmd === "back") return H.back();
    if (cmd === "stop") return H.stopVoiceTurn();
    if (cmd === "repeat") {
      if (await H.say(linesFor(s, null, ctxRef.current, seedBase + 7), id))
        return H.listenTurn(s, id);
      return;
    }
    if (cmd === "skip" && (s.optional || s.kind === "upload"))
      return H.commitAndAdvance(
        s.field,
        s.kind === "multi" ? [] : s.kind === "upload" ? undefined : "",
      );
    if (cmd === "next" && (s.kind === "multi" || s.kind === "upload"))
      return H.commitAndAdvance(undefined, undefined);

    const opts = s.options?.(ctxRef.current) ?? [];
    const retry = async (msg: string) => {
      if (await H.say([{ text: msg, mood: "sorry" }], id)) return H.listenTurn(s, id);
    };

    switch (s.kind) {
      case "choice": {
        const r = matchOption(text, opts);
        if (!r) return retry(t("Hmm, which one was that? You can read out any of the options."));
        if ("ambiguous" in r) {
          const [x, y] = r.ambiguous.map((v) => opts.find((o) => o.v === v)?.label ?? v);
          return retry(t("Did you mean {x}, or {y}?", { x, y }));
        }
        if (r.confident) return H.commitAndAdvance(s.field, r.value);
        return H.softConfirm(s, r.value, id);
      }
      case "multi": {
        const edits = matchOptionEdits(text, opts);
        if (!edits) {
          if (parseYesNo(text) === false) return H.commitAndAdvance(undefined, undefined);
          return retry(t("Which of these would you like? Read any of them out, or say none."));
        }
        if (edits.none) return H.commitAndAdvance(s.field, []);
        const cur = answersRef.current.additionalServices ?? [];
        const next = [...new Set([...cur, ...edits.add])].filter((v) => !edits.remove.includes(v));
        setField("additionalServices", next);
        const names = (vs: string[]) =>
          vs
            .map((v) => opts.find((o) => o.v === v)?.label.split("/")[0])
            .filter(Boolean)
            .join(t(" and "));
        const said = [
          edits.add.length ? t("Added {names}.", { names: names(edits.add) }) : "",
          edits.remove.length ? t("Removed {names}.", { names: names(edits.remove) }) : "",
        ].join(" ");
        if (
          await H.say(
            [{ text: `${said} ${t("Anything else, or shall we carry on?")}`, mood: "bright" }],
            id,
          )
        )
          return H.listenTurn(s, id);
        return;
      }
      case "account": {
        const yn = parseYesNo(text);
        if (yn === null)
          return retry(t("Shall I use those details? Just say yes, or different details."));
        return H.chooseAccount(yn);
      }
      case "upload": {
        if (parseYesNo(text) === false) return H.commitAndAdvance(undefined, undefined);
        if (
          await H.say(
            [{ text: t("Tap the box to add a video, or just say skip."), mood: "calm" }],
            id,
          )
        )
          return H.listenTurn(s, id);
        return;
      }
      default: {
        const r = readSpoken(inputKindFor(s), text);
        if (!r) return retry(t(RETRY_LINE[s.kind] ?? "Sorry, could you say that again?"));
        if (r.sure) return H.commitAndAdvance(s.field, r.value);
        return H.softConfirm(s, r.value, id);
      }
    }
  };

  /** Hands-free listening: silence just re-opens the microphone, with a gentle nudge now and then. */
  const listenTurn = async (s: Step, id: number, misses = 0): Promise<void> => {
    if (!speech.canListen || id !== run.current) return;
    const H = h.current;
    const text = await speech.listen(setInterim);
    if (id !== run.current) return;
    setInterim("");
    if (text) return H.handleUtterance(s, text, id);
    if (speech.isBlocked()) {
      await H.say(
        [
          {
            text: t("I can't hear you at the moment. Have a look at the message on screen."),
            mood: "sorry",
          },
        ],
        id,
      );
      return;
    }
    const m = misses + 1;
    if (m >= MAX_SILENT_TURNS) {
      await H.say(
        [
          {
            text: t("I'll pause for now. Tap the microphone whenever you're ready."),
            mood: "calm",
          },
        ],
        id,
      );
      return;
    }
    if (m === 2 && !(await H.say([{ text: nudgeFor(s, ctxRef.current, t), mood: "calm" }], id)))
      return;
    return H.listenTurn(s, id, m);
  };

  /** Microphone on a field: speak instead of typing, in either mode. */
  const dictate = async (s: Step) => {
    if (voice) {
      stopVoiceTurn();
      const id = ++run.current;
      return listenTurn(s, id);
    }
    stopVoiceTurn();
    const id = ++run.current;
    const text = await speech.listen(setInterim);
    if (id !== run.current) return;
    setInterim("");
    if (!text) return;
    const opts = s.options?.(ctxRef.current) ?? [];
    if (s.kind === "choice") {
      const r = matchOption(text, opts);
      if (r && "value" in r) {
        if (r.confident) return commitAndAdvance(s.field, r.value);
        if (s.field) setField(s.field, r.value);
        return;
      }
      return setError(t("I couldn't tell which option that was. Try reading it out, or tap it."));
    }
    if (s.kind === "multi") {
      const edits = matchOptionEdits(text, opts);
      if (!edits) return setError(t("I couldn't tell which options you meant. Tap them instead."));
      const cur = answersRef.current.additionalServices ?? [];
      return setField(
        "additionalServices",
        edits.none
          ? []
          : [...new Set([...cur, ...edits.add])].filter((v) => !edits.remove.includes(v)),
      );
    }
    if (s.kind === "account") {
      const yn = parseYesNo(text);
      if (yn !== null) chooseAccount(yn);
      return;
    }
    const r = readSpoken(inputKindFor(s), text);
    if (!r || !s.field)
      return setError(t(RETRY_LINE[s.kind] ?? "Sorry, could you say that again?"));
    const cur = String(answersRef.current[s.field] ?? "").trim();
    setField(s.field, s.kind === "longtext" && cur ? `${cur} ${r.value}` : r.value);
  };

  /** Review by voice: "send it", or "change the date". */
  const reviewTurn = async (id: number, misses = 0): Promise<void> => {
    if (!speech.canListen || id !== run.current) return;
    const H = h.current;
    const text = await speech.listen(setInterim);
    if (id !== run.current) return;
    setInterim("");
    if (!text) {
      if (speech.isBlocked() || misses + 1 >= 3) return;
      return H.reviewTurn(id, misses + 1);
    }
    if (parseReview(text) === "send") {
      await H.say([{ text: t("Sending it now. Thank you!"), mood: "bright" }], id);
      return H.submit();
    }
    const list = activeSteps(answersRef.current, lang).map((st) => ({
      v: st.id,
      label: t(REVIEW_LABEL[st.id] ?? st.id),
      synonyms: (lang === "nl" ? REVIEW_SYNONYMS_NL : REVIEW_SYNONYMS)[st.id] ?? [],
    }));
    const r = matchOption(stripChangeWords(text), list);
    if (r && "value" in r) {
      const label = t(REVIEW_LABEL[r.value] ?? r.value).toLowerCase();
      await H.say([{ text: t("Sure, let's change this: {label}.", { label }), mood: "warm" }], id);
      setReturnToReview(true);
      setPhase("steps");
      return goTo(r.value, { pushHistory: false });
    }
    if (
      await H.say(
        [
          {
            text: t("Say send it when you're happy, or tell me what to change, like the date."),
            mood: "calm",
          },
        ],
        id,
      )
    )
      return H.reviewTurn(id);
  };

  const h = useRef({
    advance,
    back,
    say,
    commitAndAdvance,
    chooseAccount,
    softConfirm,
    handleUtterance,
    listenTurn,
    reviewTurn,
    stopVoiceTurn,
    submit: () => {},
  });
  h.current = {
    advance,
    back,
    say,
    commitAndAdvance,
    chooseAccount,
    softConfirm,
    handleUtterance,
    listenTurn,
    reviewTurn,
    stopVoiceTurn,
    submit: () => submitRef.current(),
  };
  const submitRef = useRef<() => void>(() => {});

  useEffect(() => {
    pendingFor.current = null;
  }, [stepId, phase]);

  // A new conversational turn whenever a new question appears in voice mode.
  useEffect(() => {
    if (phase !== "steps" || !voice) return;
    const id = ++run.current;
    const s = step;
    (async () => {
      const lines = linesFor(s, prevStepRef.current, ctxRef.current, seedBase + index * 3);
      if (!(await h.current.say(lines, id))) return;
      await h.current.listenTurn(s, id);
    })();
    return () => {
      run.current++;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stepId, phase, voice, lang]);

  useEffect(() => {
    if (phase !== "review" || !voice) return;
    const id = ++run.current;
    (async () => {
      const ok = await h.current.say(
        [
          { text: t("That's everything!"), mood: "bright" },
          {
            text: t("Have a quick look. Say send it when you're happy, or tell me what to change."),
            mood: "warm",
          },
        ],
        id,
      );
      if (ok) await h.current.reviewTurn(id);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, lang]);

  const changeLang = (next: Lang) => {
    if (next === lang) return;
    stopVoiceTurn();
    speech.clearProblem();
    setError(null);
    setHeard(null);
    prevStepRef.current = null; // just ask the question again, without reacting to the last answer
    rememberLang(next);
    setLang(next);
  };

  // ── Start / submit ──
  const start = (withVoice: boolean) => {
    setVoice(withVoice);
    setPhase(hasResume && resume ? resume.phase : "steps");
    setHasResume(false);
    if (!withVoice) speech.cancel();
  };

  const startOver = () => {
    setAnswers({ additionalServices: [] });
    setStepId(STEPS[0].id);
    setHistory([]);
    prevStepRef.current = null;
    setHasResume(false);
    try {
      sessionStorage.removeItem(DRAFT_KEY);
    } catch {
      /* ignore */
    }
  };

  const submit = () => {
    const a = answers;
    const data: QuoteFormData = {
      serviceType: a.serviceType!,
      name: a.name || user?.full_name || "",
      company: a.company || "",
      email: a.email ?? user?.email ?? "",
      phone: a.phone || "",
      residentAddress: a.residentAddress || "",
      destinationAddress: a.destinationAddress || "",
      currentPostCode: a.currentPostCode || "",
      destinationPostCode: a.destinationPostCode || "",
      date: a.date || "",
      storageSize: a.storageSize || "",
      freightWeight: a.freightWeight || "",
      freightType: "",
      additionalServices: [...new Set(a.additionalServices ?? [])],
      deliveryDate: a.deliveryDate || "",
      description: a.description || "",
    };
    const parsed = quoteSchema.safeParse(data);
    if (!parsed.success) {
      const issue = parsed.error.issues[0];
      const field = String(issue?.path?.[0] ?? "");
      const target =
        activeSteps(a).find((s) => s.field === field) ??
        (field === "name" || field === "email" ? STEPS.find((s) => s.id === "account") : undefined);
      showErrorText(t(issue?.message ?? "Please check your answers."));
      if (target) {
        setPhase("steps");
        setReturnToReview(true);
        goTo(target.id, { pushHistory: false });
      }
      return;
    }
    setSubmitting(true);
    speech.cancel();
    stageQuoteForSubmit(parsed.data, a.videoUrl ?? null);
    try {
      sessionStorage.removeItem(DRAFT_KEY);
    } catch {
      /* ignore */
    }
    navigate({ to: "/quoteprocessing" });
  };

  submitRef.current = submit;

  const orbState = thinking ? "thinking" : speech.state;

  return (
    <div
      lang={lang}
      className="fixed inset-0 z-50 flex flex-col overflow-clip bg-background text-foreground"
    >
      {/* Ambient background in the brand colour */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
        <motion.div
          className="absolute -top-1/3 left-1/2 h-[80vmax] w-[80vmax] -translate-x-1/2 rounded-full bg-primary/10 blur-3xl"
          animate={reduce ? undefined : { scale: [1, 1.06, 1], opacity: [0.7, 1, 0.7] }}
          transition={{ duration: 10, repeat: Infinity, ease: "easeInOut" }}
        />
      </div>

      {/* Top bar */}
      <header className="relative z-10 flex items-center gap-3 px-4 pt-3 sm:px-8">
        <Link to="/" aria-label="Supersonic Dynamic Services home" className="shrink-0">
          <img src={logo} alt="Supersonic Dynamic Services" className="h-11 w-auto rounded-md" />
        </Link>
        <div
          className="mx-2 h-1 flex-1 overflow-hidden rounded-full bg-foreground/10"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(progress * 100)}
        >
          <motion.div
            className="h-full rounded-full bg-linear-to-r from-primary/60 to-primary"
            initial={false}
            animate={{ width: `${Math.max(progress * 100, phase === "intro" ? 0 : 4)}%` }}
            transition={{ type: "spring", stiffness: 120, damping: 20 }}
          />
        </div>
        {phase !== "intro" && <LangSwitch lang={lang} onChange={changeLang} compact />}
        {speech.canSpeak && phase !== "intro" && (
          <IconButton
            label={speech.muted ? t("Unmute assistant") : t("Mute assistant")}
            onClick={() => speech.setMuted(!speech.muted)}
          >
            {speech.muted ? <VolumeX className="h-5 w-5" /> : <Volume2 className="h-5 w-5" />}
          </IconButton>
        )}
        <IconButton
          label={t("Exit to the classic form")}
          onClick={() => {
            speech.cancel();
            navigate({ to: "/quoterequest" as any });
          }}
        >
          <X className="h-5 w-5" />
        </IconButton>
      </header>

      <main className="relative z-10 flex min-h-0 flex-1 flex-col items-center overflow-y-auto px-4 pb-4 sm:px-8">
        <AnimatePresence mode="wait">
          {phase === "intro" && (
            <Stage key="intro" reduce={!!reduce}>
              <VoiceOrb state="idle" tick={0} size={130} />
              <LangSwitch lang={lang} onChange={changeLang} />
              <h1 className="mt-5 text-center font-display text-3xl font-bold sm:text-5xl">
                {user?.full_name
                  ? t("Hi {name}, let's book together", { name: user.full_name.split(" ")[0] })
                  : t("Let's book together")}
              </h1>
              <p className="mt-3 max-w-md text-center text-muted-foreground">
                {t(
                  "I'll ask the same questions as our quote form, one at a time. Just talk to me: read out an option, say your postcode, describe the job. Tapping and typing still work whenever you prefer.",
                )}
              </p>
              <div className="mt-8 flex w-full max-w-sm flex-col gap-3">
                {hasResume && (
                  <p className="text-center text-sm font-medium text-foreground/80">
                    {t("You have a booking in progress. Pick up where you left off?")}
                  </p>
                )}
                {speech.canListen ? (
                  <PrimaryButton onClick={() => start(true)}>
                    <Mic className="h-5 w-5" />{" "}
                    {hasResume ? t("Continue by voice") : t("Start talking")}
                  </PrimaryButton>
                ) : speech.canSpeak ? (
                  <PrimaryButton onClick={() => start(true)}>
                    <Volume2 className="h-5 w-5" />{" "}
                    {hasResume ? t("Continue, read to me") : t("Read questions to me")}
                  </PrimaryButton>
                ) : null}
                <SecondaryButton onClick={() => start(false)}>
                  <Keyboard className="h-5 w-5" />{" "}
                  {hasResume ? t("Continue by tap & type") : t("I'd rather tap & type")}
                </SecondaryButton>
                {hasResume && (
                  <button
                    type="button"
                    onClick={startOver}
                    className="min-h-11 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                  >
                    {t("Start over")}
                  </button>
                )}
              </div>
              {speech.canListen && (
                <p className="mt-6 max-w-md text-center text-xs text-muted-foreground">
                  {t(
                    "Voice answers are turned into text by your browser's speech service (Google in Chrome, Apple in Safari). We only keep the text answers. See our",
                  )}{" "}
                  <Link to="/privacy" className="underline underline-offset-2">
                    {t("privacy policy")}
                  </Link>
                  .
                </p>
              )}
              {!speech.canListen && speech.canSpeak && (
                <p className="mt-6 max-w-md text-center text-xs text-muted-foreground">
                  {speech.micBlocked
                    ? t(
                        "Microphone access is blocked, so I'll read the questions and you can tap or type the answers.",
                      )
                    : t(
                        "This browser can't listen yet, so I'll read the questions and you can tap or type the answers.",
                      )}
                </p>
              )}
              <Link
                to={"/quoterequest" as any}
                className="mt-4 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
              >
                {t("Use the classic form instead")}
              </Link>
            </Stage>
          )}

          {phase === "steps" && (
            <Stage key={step.id} reduce={!!reduce}>
              {voice && (
                <VoiceOrb state={orbState} tick={speech.wordTick} size={74} level={speech.level} />
              )}
              <p className="mt-1 text-xs font-medium text-muted-foreground">
                {t("Question {i} of {n}", { i: index + 1, n: steps.length })}
                {answers.serviceType && step.id !== "service" && (
                  <> · {shortService(answers.serviceType, lang)}</>
                )}
              </p>
              <h2
                className="mt-2 text-center font-display text-2xl font-bold leading-tight sm:text-4xl"
                aria-live="polite"
              >
                {step.title(ctx)}
              </h2>
              {step.hint && (
                <p className="mt-2 text-center text-sm text-muted-foreground">{step.hint(ctx)}</p>
              )}

              <div className="mt-7 w-full max-w-xl">
                <StepInput
                  step={step}
                  ctx={ctx}
                  t={t}
                  answers={answers}
                  setField={setField}
                  onPick={(v) => {
                    stopVoiceTurn();
                    commitAndAdvance(step.field, v);
                  }}
                  onAccount={(yes) => {
                    stopVoiceTurn();
                    chooseAccount(yes);
                  }}
                  onSubmit={() => advance()}
                  onFocusInput={stopVoiceTurn}
                  autoFocus={!voice}
                  mic={
                    // Tap & type mode: a mic on every field. Voice mode has the big mic below.
                    !voice && speech.canListen && step.kind !== "upload" && step.kind !== "account"
                      ? {
                          listening: speech.state === "listening",
                          onClick: () =>
                            speech.state === "listening" ? stopVoiceTurn() : void dictate(step),
                          showForChoices: !voice,
                        }
                      : undefined
                  }
                />
              </div>

              <AnimatePresence>
                {heard?.stepId === step.id && (
                  <motion.div
                    initial={{ opacity: 0, y: 10, scale: 0.97 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: -6 }}
                    className="mt-5 w-full max-w-xl rounded-2xl border border-primary/30 bg-primary/5 p-4"
                  >
                    <p className="text-xs font-medium text-muted-foreground">
                      {heard.auto
                        ? t("Saving this in a moment. Say “no” or the right answer to change it")
                        : t("I heard")}
                    </p>
                    <p className="mt-1 text-lg font-semibold">
                      {step.kind === "choice"
                        ? step.options?.(ctx).find((o) => o.v === heard.value)?.label
                        : String(heard.value)}
                    </p>
                    {heard.auto && (
                      <div className="mt-3 h-1 overflow-hidden rounded-full bg-primary/15">
                        <motion.div
                          className="h-full rounded-full bg-primary"
                          initial={{ width: "100%" }}
                          animate={{ width: "0%" }}
                          transition={{ duration: AUTO_ACCEPT_MS / 1000, ease: "linear" }}
                        />
                      </div>
                    )}
                    <div className="mt-3 flex gap-2">
                      <button
                        type="button"
                        className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-white"
                        onClick={() => {
                          stopVoiceTurn();
                          commitAndAdvance(step.field, heard.value);
                        }}
                      >
                        <Check className="h-4 w-4" /> {t("Correct")}
                      </button>
                      <button
                        type="button"
                        className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-border px-4 text-sm font-semibold"
                        onClick={() => {
                          stopVoiceTurn();
                          if (step.field) setField(step.field, heard.value);
                          setHeard(null);
                        }}
                      >
                        <Pencil className="h-4 w-4" /> {t("Edit")}
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              <MicProblemBanner
                t={t}
                problem={speech.micProblem}
                onRetry={() => {
                  speech.clearProblem();
                  if (voice) {
                    stopVoiceTurn();
                    void listenTurn(step, ++run.current);
                  } else void dictate(step);
                }}
                onTapType={() => {
                  speech.clearProblem();
                  stopVoiceTurn();
                  setVoice(false);
                }}
              />

              <AnimatePresence>
                {error && (
                  <motion.p
                    role="alert"
                    initial={{ opacity: 0, x: -6 }}
                    animate={{ opacity: 1, x: [0, -5, 5, -3, 0] }}
                    exit={{ opacity: 0 }}
                    className="mt-4 text-sm font-medium text-red-500"
                  >
                    {error}
                  </motion.p>
                )}
              </AnimatePresence>
            </Stage>
          )}

          {phase === "review" && (
            <Stage key="review" reduce={!!reduce}>
              <h2 className="text-center font-display text-3xl font-bold sm:text-4xl">
                {t("Check your request")}
              </h2>
              <p className="mt-2 text-center text-sm text-muted-foreground">
                {voice && speech.canListen
                  ? t("Tap any answer to change it, or just tell me.")
                  : t("Tap any answer to change it.")}
              </p>
              <ul className="mt-6 w-full max-w-xl divide-y divide-border overflow-hidden rounded-2xl border border-border bg-surface">
                {steps.map((s, i) => (
                  <motion.li
                    key={s.id}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: reduce ? 0 : i * 0.03 }}
                  >
                    <button
                      type="button"
                      className="flex w-full items-start justify-between gap-4 px-4 py-3 text-left transition-colors hover:bg-foreground/5"
                      onClick={() => {
                        setReturnToReview(true);
                        setPhase("steps");
                        goTo(s.id, { pushHistory: false });
                      }}
                    >
                      <span className="text-sm text-muted-foreground">
                        {t(REVIEW_LABEL[s.id] ?? s.id)}
                      </span>
                      <span className="max-w-[55%] text-right text-sm font-semibold break-words">
                        {summary(s, answers, ctx, t)}
                      </span>
                    </button>
                  </motion.li>
                ))}
              </ul>
              {speech.canListen && (
                <div className="mt-5 flex w-full max-w-xl flex-col items-center gap-2">
                  <motion.button
                    type="button"
                    whileTap={{ scale: 0.95 }}
                    onClick={() => {
                      if (speech.state === "listening") return stopVoiceTurn();
                      stopVoiceTurn();
                      reviewTurn(++run.current);
                    }}
                    className={`inline-flex min-h-11 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors ${speech.state === "listening" ? "border-red-500/50 bg-red-500/10 text-red-500" : "border-primary/30 bg-primary/5 text-primary hover:bg-primary/10"}`}
                  >
                    <Mic className="h-4 w-4" />
                    {speech.state === "listening"
                      ? t("Listening…")
                      : t("Say “send it”, or what to change")}
                  </motion.button>
                  <AnimatePresence>
                    {interim && (
                      <motion.p
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        className="text-sm italic text-muted-foreground"
                      >
                        “{interim}”
                      </motion.p>
                    )}
                  </AnimatePresence>
                </div>
              )}
              <div className="mt-6 w-full max-w-xl">
                <PrimaryButton onClick={submit} disabled={submitting}>
                  {submitting ? (
                    t("Sending…")
                  ) : (
                    <>
                      {t("Send my request")} <ArrowRight className="h-5 w-5" />
                    </>
                  )}
                </PrimaryButton>
              </div>
            </Stage>
          )}
        </AnimatePresence>
      </main>

      {/* Bottom bar */}
      {phase === "steps" && (
        <footer className="relative z-10 border-t border-border bg-background/80 px-4 py-3 backdrop-blur-xl sm:px-8">
          <div className="mx-auto flex max-w-xl items-center gap-3">
            <button
              type="button"
              onClick={back}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl px-3 text-sm font-medium text-muted-foreground hover:text-foreground"
            >
              <ArrowLeft className="h-4 w-4" /> {t("Back")}
            </button>
            <div className="flex flex-1 justify-center">
              {voice && speech.canListen && step.kind !== "upload" && (
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.92 }}
                  aria-label={
                    speech.state === "listening" ? t("Stop listening") : t("Answer by voice")
                  }
                  onClick={() => {
                    if (speech.state === "listening" || speech.state === "speaking")
                      return stopVoiceTurn();
                    const id = ++run.current;
                    listenTurn(step, id);
                  }}
                  className={`grid h-14 w-14 place-items-center rounded-full text-white shadow-lg transition-colors ${speech.state === "listening" ? "bg-red-500 shadow-red-500/30" : "bg-primary shadow-primary/30"}`}
                >
                  {speech.state === "listening" ? (
                    <MicOff className="h-6 w-6" />
                  ) : (
                    <Mic className="h-6 w-6" />
                  )}
                </motion.button>
              )}
            </div>
            <button
              type="button"
              onClick={() => {
                stopVoiceTurn();
                advance();
              }}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-semibold text-white shadow-md shadow-primary/20 transition-transform active:scale-95"
            >
              {step.optional && isEmpty(step.field ? answers[step.field] : answers.videoUrl)
                ? t("Skip")
                : t("Continue")}{" "}
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
          {speech.state === "listening" && (
            <div className="mx-auto mt-2 flex max-w-xl items-center gap-2" aria-hidden="true">
              <span className="text-[11px] text-muted-foreground">{t("Mic")}</span>
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-foreground/10">
                <div
                  className="h-full rounded-full bg-primary transition-[width] duration-75"
                  style={{ width: `${Math.round(speech.level * 100)}%` }}
                />
              </div>
            </div>
          )}
          <AnimatePresence>
            {interim && (
              <motion.p
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="mx-auto mt-2 max-w-xl truncate text-center text-sm italic text-muted-foreground"
              >
                “{interim}”
              </motion.p>
            )}
          </AnimatePresence>
        </footer>
      )}
    </div>
  );
}

// ─── Pieces ────────────────────────────────────────────────────

const REVIEW_LABEL: Record<string, string> = {
  service: "Service",
  fromPostcode: "From postcode",
  fromAddress: "From address",
  toPostcode: "To postcode",
  toAddress: "To address",
  date: "Date",
  deliveryDate: "End / delivery date",
  storageSize: "Unit size",
  freightWeight: "Total weight",
  extras: "Extra services",
  description: "Details",
  video: "Video",
  account: "Contact details",
  name: "Name",
  email: "Email",
  company: "Company",
  phone: "Phone",
};

/** Words people use for each answer when asking to change it on the review screen. */
const REVIEW_SYNONYMS: Record<string, string[]> = {
  service: ["service", "type", "kind of service"],
  fromPostcode: [
    "from postcode",
    "pick up postcode",
    "pickup postcode",
    "first postcode",
    "postcode",
  ],
  fromAddress: ["from address", "pick up address", "pickup address", "current address", "address"],
  toPostcode: ["to postcode", "delivery postcode", "destination postcode", "new postcode"],
  toAddress: ["to address", "delivery address", "destination address", "new address"],
  date: ["date", "moving date", "pick up date", "start date", "day"],
  deliveryDate: ["end date", "delivery date", "until"],
  storageSize: ["size", "unit", "unit size", "storage size"],
  freightWeight: ["weight", "how heavy", "kilos"],
  extras: ["extras", "extra services", "additional services", "options"],
  description: ["details", "description", "notes"],
  video: ["video"],
  account: ["contact", "contact details", "my details"],
  name: ["name"],
  email: ["email", "e mail"],
  company: ["company", "business name"],
  phone: ["phone", "number", "phone number", "telephone"],
};

const REVIEW_SYNONYMS_NL: Record<string, string[]> = {
  service: ["dienst", "soort dienst"],
  fromPostcode: [
    "postcode",
    "vertrekpostcode",
    "ophaalpostcode",
    "oude postcode",
    "eerste postcode",
  ],
  fromAddress: ["adres", "vertrekadres", "ophaaladres", "oude adres", "huidige adres"],
  toPostcode: ["nieuwe postcode", "bezorgpostcode", "bestemmingspostcode", "tweede postcode"],
  toAddress: ["nieuwe adres", "bezorgadres", "bestemmingsadres", "tweede adres"],
  date: ["datum", "verhuisdatum", "ophaaldatum", "startdatum", "begindatum", "dag"],
  deliveryDate: ["einddatum", "leverdatum", "bezorgdatum"],
  storageSize: ["maat", "grootte", "ruimte", "opslagruimte", "formaat"],
  freightWeight: ["gewicht", "hoe zwaar", "kilo"],
  extras: ["extra", "extra s", "extra diensten", "opties"],
  description: ["details", "omschrijving", "beschrijving", "toelichting"],
  video: ["video", "filmpje"],
  account: ["contact", "gegevens", "contactgegevens"],
  name: ["naam"],
  email: ["email", "e mail", "mailadres", "e mailadres"],
  company: ["bedrijf", "bedrijfsnaam"],
  phone: ["telefoon", "nummer", "telefoonnummer"],
};

/** English / Dutch. Each label is written in its own language so people recognise theirs. */
function LangSwitch({
  lang,
  onChange,
  compact,
}: {
  lang: Lang;
  onChange: (l: Lang) => void;
  compact?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label="Language / Taal"
      className="flex shrink-0 rounded-full border border-border bg-surface p-0.5"
    >
      {(
        [
          ["nl", "Nederlands"],
          ["en", "English"],
        ] as const
      ).map(([l, name]) => (
        <button
          key={l}
          type="button"
          lang={l}
          aria-label={name}
          aria-pressed={lang === l}
          onClick={() => onChange(l)}
          className={`min-h-10 rounded-full text-sm font-semibold transition-colors ${compact ? "px-3" : "px-5"} ${lang === l ? "bg-primary text-white" : "text-muted-foreground hover:text-foreground"}`}
        >
          {compact ? l.toUpperCase() : name}
        </button>
      ))}
    </div>
  );
}

function Stage({ children, reduce }: { children: ReactNode; reduce: boolean }) {
  return (
    <motion.section
      className="flex w-full flex-1 flex-col items-center justify-center py-6"
      initial={reduce ? { opacity: 0 } : { opacity: 0, y: 28, filter: "blur(8px)" }}
      animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
      exit={reduce ? { opacity: 0 } : { opacity: 0, y: -20, filter: "blur(6px)" }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.section>
  );
}

function StepInput({
  step,
  ctx,
  answers,
  setField,
  onPick,
  onAccount,
  onSubmit,
  onFocusInput,
  autoFocus,
  mic,
  t,
}: {
  t: Translate;
  autoFocus?: boolean;
  /** Speak instead of typing: shown when the browser can listen. */
  mic?: { listening: boolean; onClick: () => void; showForChoices: boolean };
  step: Step;
  ctx: Ctx;
  answers: Answers;
  setField: (f: keyof Answers, v: unknown) => void;
  onPick: (v: string) => void;
  onAccount: (yes: boolean) => void;
  onSubmit: () => void;
  onFocusInput: () => void;
}) {
  const value = step.field ? answers[step.field] : undefined;
  const options = step.options?.(ctx) ?? [];

  const picked = useRef(false);
  // Number keys pick options, like a quiz.
  useEffect(() => {
    if (step.kind !== "choice" && step.kind !== "multi") return;
    const onKey = (e: KeyboardEvent) => {
      if (picked.current) return;
      if (
        (e.target as HTMLElement)?.tagName === "INPUT" ||
        (e.target as HTMLElement)?.tagName === "TEXTAREA"
      )
        return;
      const n = Number(e.key);
      if (n >= 1 && n <= options.length) {
        const o = options[n - 1];
        if (step.kind === "choice") {
          picked.current = true;
          onPick(o.v);
        } else toggle(o.v);
      }
      if (e.key === "Enter" && step.kind === "multi") onSubmit();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const toggle = (v: string) => {
    const cur = (answers.additionalServices ?? []) as string[];
    setField("additionalServices", cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]);
  };

  const inputCls =
    "w-full rounded-2xl border border-border bg-surface px-5 py-4 text-base text-foreground shadow-sm outline-none transition-[border-color,box-shadow] placeholder:text-muted-foreground/70 focus:border-primary focus:ring-4 focus:ring-primary/15";

  switch (step.kind) {
    case "choice":
    case "multi": {
      const selected =
        step.kind === "multi"
          ? ((answers.additionalServices ?? []) as string[])
          : [String(value ?? "")];
      return (
        <>
          {mic?.showForChoices && (
            <div className="mb-3 flex justify-center">
              <button
                type="button"
                onClick={mic.onClick}
                className={`inline-flex min-h-11 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors ${mic.listening ? "border-red-500/50 bg-red-500/10 text-red-500" : "border-primary/30 bg-primary/5 text-primary hover:bg-primary/10"}`}
              >
                <Mic className="h-4 w-4" />
                {mic.listening ? t("Listening… read out your choice") : t("Say it instead")}
              </button>
            </div>
          )}
          <motion.ul
            className="grid gap-2.5"
            initial="hide"
            animate="show"
            variants={{ show: { transition: { staggerChildren: 0.045 } } }}
          >
            {options.map((o, i) => {
              const on =
                step.kind === "multi"
                  ? selected.includes(o.v) && options.findIndex((x) => x.v === o.v) === i
                  : selected[0] === o.v;
              return (
                <motion.li
                  key={`${o.v}-${i}`}
                  variants={{ hide: { opacity: 0, y: 12 }, show: { opacity: 1, y: 0 } }}
                >
                  <motion.button
                    type="button"
                    whileHover={{ y: -2 }}
                    whileTap={{ scale: 0.98 }}
                    onClick={() => {
                      if (step.kind !== "choice") return toggle(o.v);
                      if (picked.current) return;
                      picked.current = true;
                      onPick(o.v);
                    }}
                    aria-pressed={on}
                    className={`relative flex min-h-14 w-full items-center gap-3 rounded-2xl border px-4 py-3 text-left transition-colors ${on ? "border-primary bg-primary/10" : "border-border bg-surface hover:border-primary/40"}`}
                  >
                    <span
                      className={`grid h-7 w-7 shrink-0 place-items-center rounded-lg text-xs font-bold ${on ? "bg-primary text-white" : "bg-foreground/5 text-muted-foreground"}`}
                    >
                      {on ? <Check className="h-4 w-4" /> : i + 1}
                    </span>
                    <span className="text-[15px] font-medium sm:text-base">{o.label}</span>
                  </motion.button>
                </motion.li>
              );
            })}
          </motion.ul>
        </>
      );
    }
    case "account":
      return (
        <div className="grid gap-3">
          <div className="rounded-2xl border border-border bg-surface p-4 text-center">
            <p className="font-semibold">{ctx.accountName}</p>
            <p className="text-sm text-muted-foreground">{ctx.accountEmail}</p>
          </div>
          <PrimaryButton onClick={() => onAccount(true)}>
            <Check className="h-5 w-5" /> {t("Yes, use these")}
          </PrimaryButton>
          <SecondaryButton onClick={() => onAccount(false)}>
            <Pencil className="h-5 w-5" /> {t("Use different details")}
          </SecondaryButton>
        </div>
      );
    case "upload":
      return (
        <VideoUpload
          t={t}
          value={answers.videoUrl ?? null}
          onChange={(v) => setField("videoUrl", v)}
        />
      );
    case "longtext":
      return (
        <div>
          <div className="relative">
            <textarea
              id={`f-${step.id}`}
              autoFocus={autoFocus}
              rows={5}
              className={inputCls + " resize-none" + (mic ? " pr-16" : "")}
              placeholder={
                mic ? `${step.placeholder} ${t("(or tap the mic and say it)")}` : step.placeholder
              }
              value={String(value ?? "")}
              onFocus={onFocusInput}
              onChange={(e) => step.field && setField(step.field, e.target.value)}
            />
            {mic && <FieldMic {...mic} t={t} className="absolute right-3 top-3" />}
          </div>
          <p className="mt-1 text-right text-xs text-muted-foreground">
            {String(value ?? "").trim().length}/15+
          </p>
        </div>
      );
    default:
      return (
        <form
          className="relative"
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit();
          }}
        >
          <input
            id={`f-${step.id}`}
            autoFocus={autoFocus && step.kind !== "date"}
            className={
              inputCls +
              (step.kind === "postcode" ? " uppercase tracking-widest" : "") +
              (mic && step.kind !== "date" ? " pr-16" : "") +
              (mic && step.kind === "date" ? " pr-28" : "")
            }
            type={
              step.kind === "date"
                ? "date"
                : step.kind === "email"
                  ? "email"
                  : step.kind === "phone"
                    ? "tel"
                    : "text"
            }
            inputMode={step.kind === "phone" ? "tel" : undefined}
            min={
              step.kind === "date"
                ? step.id === "deliveryDate" && answers.date
                  ? answers.date
                  : toISODate(new Date())
                : undefined
            }
            placeholder={step.placeholder}
            value={String(value ?? "")}
            onFocus={onFocusInput}
            onChange={(e) => step.field && setField(step.field, e.target.value)}
          />
          {mic && (
            <FieldMic {...mic} t={t} className="absolute right-2.5 top-1/2 -translate-y-1/2" />
          )}
        </form>
      );
  }
}

function MicProblemBanner({
  problem,
  onRetry,
  onTapType,
  t,
}: {
  t: Translate;
  problem: MicProblem | null;
  onRetry: () => void;
  onTapType: () => void;
}) {
  return (
    <AnimatePresence>
      {problem && (
        <motion.div
          role="alert"
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -6 }}
          className="mt-5 w-full max-w-xl rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4"
        >
          <p className="flex items-center gap-2 text-sm font-semibold">
            <MicOff className="h-4 w-4 shrink-0 text-amber-500" /> {t(problem.title)}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">{t(problem.help)}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-white"
            >
              <Mic className="h-4 w-4" /> {t("Try again")}
            </button>
            <button
              type="button"
              onClick={onTapType}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-border px-4 text-sm font-semibold"
            >
              <Keyboard className="h-4 w-4" /> {t("Tap & type instead")}
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function FieldMic({
  listening,
  onClick,
  className = "",
  t,
}: {
  t: Translate;
  listening: boolean;
  onClick: () => void;
  className?: string;
}) {
  return (
    <motion.button
      type="button"
      whileTap={{ scale: 0.9 }}
      onClick={onClick}
      aria-label={listening ? t("Listening, tap to stop") : t("Speak instead of typing")}
      title={listening ? t("Listening…") : t("Speak instead of typing")}
      className={`grid h-11 w-11 place-items-center rounded-xl transition-colors ${listening ? "bg-red-500 text-white" : "bg-primary text-white shadow-md shadow-primary/25 hover:brightness-110"} ${className}`}
    >
      {listening ? (
        <motion.span
          className="block h-3 w-3 rounded-sm bg-white"
          animate={{ scale: [1, 0.75, 1] }}
          transition={{ duration: 1, repeat: Infinity }}
        />
      ) : (
        <Mic className="h-5 w-5" />
      )}
    </motion.button>
  );
}

function VideoUpload({
  value,
  onChange,
  t,
}: {
  t: Translate;
  value: string | null;
  onChange: (v: string | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const pickFile = async (file: File) => {
    setBusy(true);
    setName(file.name);
    try {
      const presigned = await quotesApi.getPresignedUrl(file.name, file.type || "video/mp4");
      const res = await fetch(presigned.url, {
        method: "PUT",
        body: file,
        headers: { "Content-Type": file.type || "video/mp4" },
      });
      if (!res.ok) throw new Error(String(res.status));
      onChange(presigned.url.split("?")[0]);
    } catch {
      showErrorText(t("Failed to upload video. Please try again."));
      setName("");
    } finally {
      setBusy(false);
    }
  };
  return (
    <label
      className={`flex min-h-40 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed p-6 text-center transition-colors ${value ? "border-primary bg-primary/5" : "border-border bg-surface hover:border-primary/50"}`}
    >
      <input
        type="file"
        accept="video/*"
        className="sr-only"
        disabled={busy}
        onChange={(e) => e.target.files?.[0] && pickFile(e.target.files[0])}
      />
      {busy ? (
        <motion.span
          className="h-8 w-8 rounded-full border-2 border-primary border-t-transparent"
          animate={{ rotate: 360 }}
          transition={{ duration: 0.8, repeat: Infinity, ease: "linear" }}
        />
      ) : value ? (
        <Check className="h-8 w-8 text-primary" />
      ) : (
        <Upload className="h-8 w-8 text-muted-foreground" />
      )}
      <span className="font-semibold">
        {busy ? t("Uploading…") : value ? t("Video added") : t("Choose a video")}
      </span>
      <span className="text-sm text-muted-foreground">{name || t("MP4, MOV or WebM")}</span>
    </label>
  );
}

function summary(s: Step, a: Answers, c: Ctx, t: Translate): string {
  if (s.kind === "account")
    return a.useAccount
      ? `${c.accountName ?? ""} · ${c.accountEmail ?? ""}`
      : t("Different details");
  if (s.kind === "upload") return a.videoUrl ? t("Added") : "—";
  const v = s.field ? a[s.field] : undefined;
  if (isEmpty(v)) return "—";
  const opts = s.options?.(c) ?? [];
  if (Array.isArray(v))
    return [...new Set(v.map((x) => opts.find((o) => o.v === x)?.label ?? x))].join(", ");
  if (s.kind === "choice") return opts.find((o) => o.v === v)?.label ?? String(v);
  if (s.kind === "date")
    return new Date(`${v}T12:00:00`).toLocaleDateString(locale(c.lang), {
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  return String(v);
}

function PrimaryButton({
  children,
  onClick,
  disabled,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <motion.button
      type="button"
      whileHover={{ y: -2 }}
      whileTap={{ scale: 0.97 }}
      disabled={disabled}
      onClick={onClick}
      className="inline-flex min-h-13 w-full items-center justify-center gap-2 rounded-2xl bg-primary px-6 py-3.5 text-base font-semibold text-white shadow-lg shadow-primary/25 disabled:opacity-60"
    >
      {children}
    </motion.button>
  );
}

function SecondaryButton({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <motion.button
      type="button"
      whileHover={{ y: -2 }}
      whileTap={{ scale: 0.97 }}
      onClick={onClick}
      className="inline-flex min-h-13 w-full items-center justify-center gap-2 rounded-2xl border border-border bg-surface px-6 py-3.5 text-base font-semibold"
    >
      {children}
    </motion.button>
  );
}

function IconButton({
  children,
  label,
  onClick,
}: {
  children: ReactNode;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-foreground/5 hover:text-foreground"
    >
      {children}
    </button>
  );
}
