/** The guided booking's questions: the classic form's fields, one per screen, in a fixed order.
 * Each step has a short on-screen title and several conversational spoken variants, so the
 * assistant never just reads the screen aloud. Edit questions and wording here only. */
import {
  EXTRA_SERVICES,
  MOVING_SERVICES,
  SERVICE_OPTIONS,
  STORAGE_SIZES,
  type QuoteFormData,
  type ServiceType,
} from "./schema";
import { type Option, volumeSynonyms } from "./parse";
import { locale, type Lang } from "./i18n";
import { ACK_NL, SHORT_SERVICE_NL, STEPS_NL } from "./steps.nl";

export type Answers = Partial<QuoteFormData> & { useAccount?: boolean; videoUrl?: string | null };

export type Mood = "warm" | "bright" | "curious" | "calm" | "sorry";
export type Line = { text: string; mood: Mood };

export type StepKind =
  | "choice"
  | "multi"
  | "postcode"
  | "text"
  | "longtext"
  | "date"
  | "email"
  | "phone"
  | "weight"
  | "upload"
  | "account";

export type Ctx = {
  a: Answers;
  firstName?: string;
  accountName?: string;
  accountEmail?: string;
  voice?: boolean;
  lang?: Lang;
};

export type Step = {
  id: string;
  field?: keyof QuoteFormData;
  kind: StepKind;
  title: (c: Ctx) => string;
  hint?: (c: Ctx) => string;
  say: (c: Ctx) => string[];
  options?: (c: Ctx) => Option[];
  when?: (a: Answers) => boolean;
  optional?: boolean;
  placeholder?: string;
  /** Free-text answers heard by voice are read back for confirmation. */
  confirm?: boolean;
  validate?: (value: unknown, a: Answers) => string | null;
};

const isMoving = (a: Answers) => !!a.serviceType && MOVING_SERVICES.includes(a.serviceType);
const is =
  (...s: ServiceType[]) =>
  (a: Answers) =>
    !!a.serviceType && s.includes(a.serviceType);
const svc = (a: Answers) => a.serviceType;

const SERVICE_SYNONYMS: Record<ServiceType, string[]> = {
  "student-moving": [
    "student",
    "students",
    "micro",
    "small move",
    "room",
    "dorm",
    "studio",
    "kamer",
  ],
  "residential-moving": [
    "house",
    "home",
    "family",
    "apartment",
    "flat",
    "residential",
    "long distance",
    "local move",
  ],
  "enterprise-moving": [
    "office",
    "business",
    "company",
    "commercial",
    "enterprise",
    "workplace",
    "kantoor",
  ],
  "smart-storage": ["storage", "store", "storing", "unit", "warehouse", "opslag", "keep my things"],
  "sustainable-waste": [
    "waste",
    "rubbish",
    "junk",
    "trash",
    "garbage",
    "recycle",
    "recycling",
    "clear out",
    "afval",
  ],
  "freight-haulage": [
    "freight",
    "haulage",
    "cargo",
    "goods",
    "pallets",
    "pallet",
    "truck",
    "lorry",
    "shipment",
    "vracht",
  ],
};

export const SHORT_SERVICE: Record<ServiceType, string> = {
  "student-moving": "Student moving",
  "residential-moving": "Residential moving",
  "enterprise-moving": "Enterprise moving",
  "smart-storage": "Smart storage",
  "sustainable-waste": "Waste removal",
  "freight-haulage": "Freight haulage",
};

const fromWord = (a: Answers) =>
  is("sustainable-waste", "freight-haulage")(a)
    ? "pick-up"
    : is("smart-storage")(a)
      ? "your"
      : "moving-out";

const minAddress = (addr: unknown, pc: unknown, what: string) =>
  [addr, pc].filter(Boolean).join(", ").length < 10
    ? `Please enter a more complete ${what} (min 10 characters).`
    : null;

export const STEPS: Step[] = [
  {
    id: "service",
    field: "serviceType",
    kind: "choice",
    title: () => "Which service do you need?",
    hint: (c) =>
      c.voice ? "Pick one, or just tell me what you're planning." : "Pick one to get started.",
    say: (c) => [
      `${c.firstName ? `Hi ${c.firstName}! ` : "Hi there! "}Let's get your quote sorted. What can we help you with today?`,
      `${c.firstName ? `Hello ${c.firstName}, ` : "Hello, "}great to have you. Tell me, what are we helping you with: a move, storage, waste, or freight?`,
      `${c.firstName ? `Welcome, ${c.firstName}. ` : "Welcome. "}I'll keep this quick. What kind of service are you after?`,
    ],
    options: () =>
      SERVICE_OPTIONS.map((o) => ({ v: o.v, label: o.label, synonyms: SERVICE_SYNONYMS[o.v] })),
    validate: (v) => (v ? null : "Please choose a service."),
  },
  {
    id: "fromPostcode",
    field: "currentPostCode",
    kind: "postcode",
    title: (c) =>
      is("smart-storage")(c.a) ? "What's your postcode?" : `What's the ${fromWord(c.a)} postcode?`,
    hint: () => "For example 6413 GC.",
    placeholder: "1234 AB",
    say: (c) =>
      is("sustainable-waste")(c.a)
        ? [
            "Where should we collect the waste? Just the postcode for now.",
            "Let's start with where we're picking up. What's the postcode there?",
          ]
        : is("freight-haulage")(c.a)
          ? [
              "Where are we collecting the freight from? The postcode is enough for now.",
              "First, the pick-up location. What's the postcode?",
            ]
          : is("smart-storage")(c.a)
            ? ["Whereabouts are you? Your postcode will do.", "What postcode are we working with?"]
            : [
                "Where are you moving from? Just the postcode to start.",
                "Let's start with the place you're leaving. What's the postcode?",
              ],
    confirm: true,
    validate: (v) => (String(v ?? "").trim().length >= 4 ? null : "Please enter a postcode."),
  },
  {
    id: "fromAddress",
    field: "residentAddress",
    kind: "text",
    title: (c) =>
      is("smart-storage")(c.a)
        ? "And the street address?"
        : `What's the ${fromWord(c.a)} street address?`,
    hint: () => "Street and house number.",
    placeholder: "Street and number",
    say: (c) => [
      "And the street and house number?",
      "Thanks. Which street, and what number?",
      "Lovely. Now the street address, please.",
    ],
    confirm: true,
    validate: (v, a) => minAddress(v, a.currentPostCode, "address"),
  },
  {
    id: "toPostcode",
    field: "destinationPostCode",
    kind: "postcode",
    when: (a) => isMoving(a) || is("freight-haulage")(a),
    title: (c) =>
      is("freight-haulage")(c.a)
        ? "What's the delivery postcode?"
        : "Where are you moving to? Postcode",
    hint: () => "For example 1012 LG.",
    placeholder: "5678 CD",
    say: (c) =>
      is("freight-haulage")(c.a)
        ? [
            "And where's it all going? What's the delivery postcode?",
            "Now the delivery end. Which postcode?",
          ]
        : [
            "Exciting! Where's the new place? Just the postcode.",
            "And where are you moving to? Postcode first.",
          ],
    confirm: true,
    validate: (v) => (String(v ?? "").trim().length >= 4 ? null : "Please enter a postcode."),
  },
  {
    id: "toAddress",
    field: "destinationAddress",
    kind: "text",
    when: (a) => isMoving(a) || is("freight-haulage")(a),
    title: (c) =>
      is("freight-haulage")(c.a)
        ? "And the delivery street address?"
        : "And the new street address?",
    placeholder: "Street and number",
    say: () => [
      "Perfect. And the street and number there?",
      "Great. What's the full street address at the other end?",
    ],
    confirm: true,
    validate: (v, a) => minAddress(v, a.destinationPostCode, "destination address"),
  },
  {
    id: "date",
    field: "date",
    kind: "date",
    title: (c) =>
      ({
        "smart-storage": "When should storage start?",
        "sustainable-waste": "When should we pick up the waste?",
        "freight-haulage": "When should we collect the freight?",
      })[svc(c.a) as string] ?? "When would you like to move?",
    hint: (c) =>
      c.voice
        ? "You can say things like “next Friday” or “12 January”."
        : "Pick a date, or skip if you're not sure yet.",
    say: (c) =>
      is("smart-storage")(c.a)
        ? ["When would you like your storage to start?", "From which date do you need the unit?"]
        : is("sustainable-waste")(c.a)
          ? ["When suits you for the pick-up?", "What day should we come by to collect it?"]
          : is("freight-haulage")(c.a)
            ? ["When should we collect it?", "Which day works for the pick-up?"]
            : ["Now the big day. When would you like to move?", "When are you hoping to move?"],
    confirm: true,
    optional: true,
  },
  {
    id: "deliveryDate",
    field: "deliveryDate",
    kind: "date",
    when: is("freight-haulage", "smart-storage"),
    title: (c) =>
      is("smart-storage")(c.a) ? "Until when do you need storage?" : "When should it be delivered?",
    say: (c) =>
      is("smart-storage")(c.a)
        ? [
            "And roughly until when will you need it?",
            "How long for? Give me an end date, if you know it.",
          ]
        : ["And when should it arrive?", "What's the delivery date you're aiming for?"],
    confirm: true,
    optional: true,
    validate: (v, a) =>
      v && a.date && String(v) < String(a.date)
        ? "This date can't be before the first date."
        : null,
  },
  {
    id: "storageSize",
    field: "storageSize",
    kind: "choice",
    when: is("smart-storage"),
    title: () => "Which unit size fits?",
    hint: (c) =>
      c.voice
        ? "You can say “the smallest”, “the largest”, or a size like “12 cubic metres”."
        : "Choose the closest size.",
    say: () => [
      "Which size unit sounds right? They go from three up to forty-eight cubic metres.",
      "How much space do you think you'll need?",
    ],
    options: () =>
      STORAGE_SIZES.map((o, i) => ({
        ...o,
        synonyms: [
          ...volumeSynonyms(Number(o.label.split("=")[1]?.replace("m³", "").trim() ?? 0)),
          ...(i === 0 ? ["smallest", "small"] : []),
          ...(i === STORAGE_SIZES.length - 1 ? ["largest", "biggest", "large"] : []),
        ].filter(Boolean),
      })),
    optional: true,
  },
  {
    id: "freightWeight",
    field: "freightWeight",
    kind: "weight",
    when: is("freight-haulage"),
    title: () => "What does the freight weigh in total?",
    placeholder: "e.g. 1500 kg",
    say: () => [
      "Roughly how heavy is the load, all together?",
      "What's the total weight, more or less?",
    ],
    confirm: true,
    optional: true,
  },
  {
    id: "extras",
    field: "additionalServices",
    kind: "multi",
    title: () => "Any extra services?",
    hint: () => "Choose as many as you like, or none.",
    say: () => [
      "Would any of these extras help? Pick as many as you like, or say none.",
      "Anything extra we can take off your hands? These are optional.",
    ],
    options: (c) => (c.a.serviceType ? EXTRA_SERVICES[c.a.serviceType] : []),
    optional: true,
  },
  {
    id: "description",
    field: "description",
    kind: "longtext",
    title: () => "Tell us a bit more",
    hint: () => "Size, floors, lift, special items… at least 15 characters.",
    placeholder: "e.g. Two-bedroom flat, third floor, no lift, one piano",
    say: () => [
      "Tell me a little about the job. How big is it, any stairs, anything fragile or heavy?",
      "Paint me a picture. What are we dealing with: rooms, floors, any special items?",
    ],
    confirm: true,
    validate: (v) =>
      String(v ?? "").trim().length >= 15
        ? null
        : "Please add at least 15 characters describing your request.",
  },
  {
    id: "video",
    kind: "upload",
    title: () => "Add a short video? (optional)",
    hint: () => "A quick walk-through helps us quote accurately. You can skip this.",
    say: () => [
      "If you like, add a quick video of your things. It really helps. Or just skip.",
      "Optional, but handy: a short video of what we're moving. Skip it if you prefer.",
    ],
    optional: true,
  },
  {
    id: "account",
    kind: "account",
    title: () => "Shall we use your account details?",
    say: (c) => [
      `Nearly done! Should I use ${c.accountName ?? "your name"} and ${c.accountEmail ?? "your account email"} for this quote?`,
      `Almost there. Can we reach you as ${c.accountName ?? "you"}, at ${c.accountEmail ?? "your account email"}?`,
    ],
    when: () => true,
  },
  {
    id: "name",
    field: "name",
    kind: "text",
    when: (a) => a.useAccount === false,
    title: () => "Whose name should go on the quote?",
    placeholder: "Full name",
    say: () => [
      "No problem. What name should I put on the quote?",
      "Sure. Whose name shall I use?",
    ],
    confirm: true,
    validate: (v) => (String(v ?? "").trim().length >= 2 ? null : "Please enter a name."),
  },
  {
    id: "email",
    field: "email",
    kind: "email",
    when: (a) => a.useAccount === false,
    title: () => "Which email should we use?",
    placeholder: "name@example.com",
    say: () => [
      "And the best email to send the quote to? Spell it out if you like.",
      "Which email address shall we use?",
    ],
    confirm: true,
    validate: (v) => (!v || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(v)) ? null : "Invalid email"),
    optional: true,
  },
  {
    id: "company",
    field: "company",
    kind: "text",
    title: () => "Company name? (optional)",
    placeholder: "Company name",
    say: (c) =>
      is("enterprise-moving", "freight-haulage")(c.a)
        ? ["Which company is this for?", "And the company name?"]
        : [
            "Is this for a company? If not, just say skip.",
            "Any company name to add? Totally fine to skip.",
          ],
    confirm: true,
    optional: true,
  },
  {
    id: "phone",
    field: "phone",
    kind: "phone",
    when: (a) => !is("sustainable-waste")(a),
    title: () => "Best phone number?",
    placeholder: "+31 6 1234 5678",
    say: () => [
      "Last one! What's the best number to reach you on?",
      "And finally, a phone number, just in case we need to check something.",
    ],
    confirm: true,
    optional: true,
  },
];

/** The questions that apply, in the customer's language. Only wording differs between languages:
 * ids, fields, option values and rules are shared, so the request we receive is the same. */
export const activeSteps = (a: Answers, lang: Lang = "en") =>
  STEPS.filter((s) => !s.when || s.when(a)).map((s) =>
    lang === "nl" ? { ...s, ...STEPS_NL[s.id] } : s,
  );

export const shortService = (s: ServiceType, lang: Lang = "en") =>
  (lang === "nl" ? SHORT_SERVICE_NL : SHORT_SERVICE)[s];

const pick = <T>(xs: T[], seed: number) => xs[Math.abs(seed) % xs.length];

const ACK_EN: typeof ACK_NL = {
  service: (name) => [`${name}, lovely.`, `${name}, great choice.`, "Perfect."],
  extras: ["Noted.", "Good thinking.", "Added."],
  noExtras: ["No extras, no problem.", "Keeping it simple, nice."],
  description: ["That's really helpful, thank you.", "Thanks, that helps a lot."],
  video: "Video's in, thank you!",
  account: "Great.",
  skipped: ["Sure, we'll skip that.", "No worries."],
  readBack: ["got it.", "perfect.", "lovely.", "noted."],
  size: (m3) => `${m3} cubic metres, good choice.`,
  other: ["Got it.", "Thanks.", "Okay.", "Great.", ""],
};

// ─── Acknowledgements: short reactions to the answer just given ───

export function acknowledge(step: Step, a: Answers, seed: number, lang: Lang = "en"): string {
  const ack = lang === "nl" ? ACK_NL : ACK_EN;
  const v = step.field ? a[step.field] : undefined;
  switch (step.id) {
    case "service":
      return pick(ack.service(shortService(a.serviceType as ServiceType, lang)), seed);
    case "extras":
      return pick(Array.isArray(v) && v.length ? ack.extras : ack.noExtras, seed);
    case "description":
      return pick(ack.description, seed);
    case "video":
      return a.videoUrl ? ack.video : "";
    case "account":
      return a.useAccount ? ack.account : "";
    default:
      if (step.optional && !v) return pick(ack.skipped, seed);
      // Read back values that were accepted without a question, so a slip is easy to catch.
      if (v && ["postcode", "date", "phone", "weight"].includes(step.kind))
        return `${readBack(step, v, lang)}, ${pick(ack.readBack, seed)}`;
      if (v && step.id === "storageSize")
        return ack.size(String(v).split("_")[1]?.replace("m3", "") ?? "");
      return pick(ack.other, seed);
  }
}

/** The spoken lines for arriving at a step: a reaction to the last answer, then the question. */
export function linesFor(step: Step, prev: Step | null, c: Ctx, seed: number): Line[] {
  const lines: Line[] = [];
  const ack = prev ? acknowledge(prev, c.a, seed, c.lang) : "";
  if (ack) lines.push({ text: ack, mood: "bright" });
  const q = pick(step.say(c), seed + step.id.length);
  lines.push({
    text: q,
    mood: step.id === "service" ? "warm" : q.endsWith("?") ? "curious" : "warm",
  });
  return lines;
}

export function readBack(step: Step, value: unknown, lang: Lang = "en"): string {
  const s = String(value ?? "");
  switch (step.kind) {
    case "postcode":
      return s.replace(/\s/g, "").split("").join(" ");
    case "date": {
      const d = new Date(`${s}T12:00:00`);
      return Number.isNaN(d.getTime())
        ? s
        : d.toLocaleDateString(locale(lang), { weekday: "long", day: "numeric", month: "long" });
    }
    case "email":
      return lang === "nl"
        ? s.replace("@", " apenstaartje ").replace(/\./g, " punt ")
        : s.replace("@", " at ").replace(/\./g, " dot ");
    case "phone":
      return s.split("").join(" ");
    case "longtext":
      return s.length > 90 ? `${s.slice(0, 90)}…` : s;
    default:
      return s;
  }
}
