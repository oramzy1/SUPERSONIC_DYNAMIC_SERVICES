/** Turns spoken transcripts into form values. Pure functions: no browser APIs, easy to test. */

export type Option = { v: string; label: string; synonyms?: string[] };

const NUMBER_WORDS: Record<string, string> = {
  zero: "0",
  oh: "0",
  nought: "0",
  one: "1",
  two: "2",
  to: "2",
  too: "2",
  three: "3",
  four: "4",
  for: "4",
  five: "5",
  six: "6",
  seven: "7",
  eight: "8",
  ate: "8",
  nine: "9",
  nul: "0",
  een: "1",
  twee: "2",
  drie: "3",
  vier: "4",
  vijf: "5",
  zes: "6",
  zeven: "7",
  acht: "8",
  negen: "9",
};

export function normalize(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9@.+\s-]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const words = (text: string) => normalize(text).replace(/[-.]/g, " ").split(" ").filter(Boolean);

// ─── Voice commands ──────────────────────────────────────────

export type Command = "back" | "repeat" | "skip" | "stop" | "next";

export function detectCommand(text: string): Command | null {
  const t = ` ${normalize(text)} `;
  if (/ (go )?back | previous | terug /.test(t)) return "back";
  if (/ (repeat|say (that|it) again|pardon|sorry what|come again|herhaal) /.test(t))
    return "repeat";
  if (/ (skip|no thanks|not needed|overslaan) /.test(t)) return "skip";
  if (/ (stop listening|stop talking|be quiet|mute) /.test(t)) return "stop";
  if (/ (next|continue|move on|that s all|thats all|that is all|done|ga door|klaar) /.test(t))
    return "next";
  return null;
}

export function parseYesNo(text: string): boolean | null {
  const t = ` ${normalize(text)} `;
  if (
    / (yes|yeah|yep|yup|correct|right|exactly|sure|ok|okay|that s right|perfect|ja|klopt|precies) /.test(
      t,
    )
  )
    return true;
  if (/ (no|nope|nah|wrong|incorrect|not right|change|nee) /.test(t)) return false;
  return null;
}

// ─── Options ─────────────────────────────────────────────────

const ORDINALS: Record<string, number> = {
  first: 1,
  one: 1,
  "1": 1,
  "1st": 1,
  second: 2,
  two: 2,
  "2": 2,
  "2nd": 2,
  third: 3,
  three: 3,
  "3": 3,
  "3rd": 3,
  fourth: 4,
  four: 4,
  "4": 4,
  "4th": 4,
  fifth: 5,
  five: 5,
  "5": 5,
  "5th": 5,
  sixth: 6,
  six: 6,
  "6": 6,
  "6th": 6,
  seventh: 7,
  seven: 7,
  "7": 7,
  "7th": 7,
  last: -1,
};
const STOP = new Set([
  "the",
  "a",
  "an",
  "i",
  "need",
  "want",
  "would",
  "like",
  "please",
  "and",
  "with",
  "for",
  "of",
  "my",
  "some",
  "it",
  "is",
  "to",
  "me",
  "just",
  "um",
  "uh",
  "service",
  "services",
  "support",
  "help",
  "move",
  "moving",
]);

function stem(w: string) {
  return w.replace(/(ing|ers|er|es|s)$/, "");
}

function scoreOption(spoken: string[], opt: Option): number {
  const vocab = new Set<string>();
  for (const phrase of [opt.label, ...(opt.synonyms ?? [])])
    for (const w of words(phrase)) if (!STOP.has(w)) vocab.add(stem(w));
  const said = spoken.filter((w) => !STOP.has(w)).map(stem);
  if (!said.length || !vocab.size) return 0;
  let hits = 0;
  for (const w of said) if (vocab.has(w)) hits++;
  // Whole synonym phrases count extra ("micro moving", "pallets").
  const joined = ` ${spoken.join(" ")} `;
  for (const phrase of opt.synonyms ?? []) if (joined.includes(` ${normalize(phrase)} `)) hits += 2;
  return hits / Math.max(said.length, 1);
}

/** "option two", "the last one" -> index */
const ORDINAL_WORDS = new Set([
  "first",
  "second",
  "third",
  "fourth",
  "fifth",
  "sixth",
  "seventh",
  "last",
]);

/** "option two", "number 3", "the second one", "the last one" -> index. Bare numbers are not
 * ordinals ("twelve cubic metres", "the 27 one" name an option, not a position). */
function ordinalPick(spoken: string[], count: number): number | null {
  for (let i = 0; i < spoken.length; i++) {
    const w = spoken[i];
    if (!(w in ORDINALS) || w === "one") continue;
    const prev = spoken[i - 1];
    const positional =
      ORDINAL_WORDS.has(w) || /^\d(st|nd|rd|th)$/.test(w) || prev === "option" || prev === "number";
    if (!positional) continue;
    const n = ORDINALS[w];
    const idx = n === -1 ? count - 1 : n - 1;
    if (idx >= 0 && idx < count) return idx;
  }
  return null;
}

export type ChoiceResult = { value: string; confident: boolean } | { ambiguous: string[] } | null;

export function matchOption(text: string, options: Option[]): ChoiceResult {
  const spoken = words(text);
  const ord = ordinalPick(spoken, options.length);
  if (ord !== null) return { value: options[ord].v, confident: true };
  const scored = options
    .map((o) => ({ v: o.v, s: scoreOption(spoken, o) }))
    .sort((a, b) => b.s - a.s);
  const [best, second] = scored;
  if (!best || best.s <= 0) return null;
  if (second && second.s > 0 && best.s - second.s < 0.15) return { ambiguous: [best.v, second.v] };
  return { value: best.v, confident: best.s >= 0.34 };
}

/** Multiple choice: every option clearly mentioned. [] means "none". null means nothing understood. */
export function matchOptions(text: string, options: Option[]): string[] | null {
  const t = ` ${normalize(text)} `;
  if (/ (none|nothing|no extras|no thanks|not needed|geen) /.test(t)) return [];
  const spoken = words(text);
  const picked = options.filter(
    (o) =>
      scoreOption(spoken, o) >= 0.25 ||
      (o.synonyms ?? []).some((p) => t.includes(` ${normalize(p)} `)),
  );
  return picked.length ? [...new Set(picked.map((o) => o.v))] : null;
}

// ─── Structured values ───────────────────────────────────────

function spokenToCompact(text: string): string {
  // "six four one three g c" -> "6413gc"; also handles "64 13 GC".
  return words(text)
    .map((w) => NUMBER_WORDS[w] ?? w)
    .map((w) => (/^[a-z]+$/.test(w) && w.length > 2 && !(w in NUMBER_WORDS) ? ` ${w} ` : w))
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

/** Dutch postcode (1234 AB). Returns null if no Dutch postcode is heard. */
export function parsePostcode(text: string): string | null {
  const compact = spokenToCompact(text).replace(/\s/g, "");
  const m = compact.match(/(\d{4})([a-z]{2})/i);
  if (m) return `${m[1]} ${m[2].toUpperCase()}`;
  return null;
}

export function looksLikeDutchPostcode(v: string): boolean {
  return /^\d{4}\s?[A-Za-z]{2}$/.test(v.trim());
}

const MONTHS: Record<string, number> = {
  january: 0,
  jan: 0,
  januari: 0,
  february: 1,
  feb: 1,
  februari: 1,
  march: 2,
  mar: 2,
  maart: 2,
  april: 3,
  apr: 3,
  may: 4,
  mei: 4,
  june: 5,
  jun: 5,
  juni: 5,
  july: 6,
  jul: 6,
  juli: 6,
  august: 7,
  aug: 7,
  augustus: 7,
  september: 8,
  sep: 8,
  sept: 8,
  october: 9,
  oct: 9,
  oktober: 9,
  november: 10,
  nov: 10,
  december: 11,
  dec: 11,
};
const DAY_WORDS: Record<string, number> = {
  first: 1,
  second: 2,
  third: 3,
  fourth: 4,
  fifth: 5,
  sixth: 6,
  seventh: 7,
  eighth: 8,
  ninth: 9,
  tenth: 10,
  eleventh: 11,
  twelfth: 12,
  thirteenth: 13,
  fourteenth: 14,
  fifteenth: 15,
  sixteenth: 16,
  seventeenth: 17,
  eighteenth: 18,
  nineteenth: 19,
  twentieth: 20,
  thirtieth: 30,
};
const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

export function toISODate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; // local date, never UTC
}

/** Understands "12 January", "the 3rd of March", "tomorrow", "next Friday", "12/01", "twaalf januari" is not needed:
 * digits come through from recognisers. Past dates roll forward to next year. */
export function parseDate(text: string, today = new Date()): string | null {
  const t = normalize(text);
  const base = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (/\b(today|vandaag)\b/.test(t)) return toISODate(base);
  if (/\b(day after tomorrow|overmorgen)\b/.test(t))
    return toISODate(new Date(base.getTime() + 2 * 864e5));
  if (/\b(tomorrow|morgen)\b/.test(t)) return toISODate(new Date(base.getTime() + 864e5));
  const wd = WEEKDAYS.findIndex((d) => t.includes(d));
  if (wd >= 0) {
    let diff = (wd - base.getDay() + 7) % 7 || 7;
    if (/\bnext week\b/.test(t)) diff += 7;
    return toISODate(new Date(base.getTime() + diff * 864e5));
  }
  let month = -1;
  let day = -1;
  let year = -1;
  let tens = 0; // "twenty fifth" -> 25
  for (const raw of words(t)) {
    const w = raw.replace(/(st|nd|rd|th)$/, "");
    if (raw in MONTHS) month = MONTHS[raw];
    else if (raw === "twenty" || raw === "thirty") tens = raw === "twenty" ? 20 : 30;
    else if (raw in DAY_WORDS) {
      day = tens + DAY_WORDS[raw];
      tens = 0;
    } else if (/^\d{4}$/.test(w)) year = Number(w);
    else if (/^\d{1,2}$/.test(w) && day === -1) day = tens + Number(w);
  }
  if (day === -1 && tens) day = tens;
  const slash = text.toLowerCase().match(/\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b/);
  if (slash) {
    day = Number(slash[1]);
    month = Number(slash[2]) - 1;
    if (slash[3]) year = Number(slash[3].length === 2 ? `20${slash[3]}` : slash[3]);
  }
  if (month < 0 || day < 1 || day > 31) return null;
  let d = new Date(year > 0 ? year : base.getFullYear(), month, day);
  if (d.getMonth() !== month) return null;
  if (year < 0 && d < base) d = new Date(base.getFullYear() + 1, month, day);
  return toISODate(d);
}

export function parseEmail(text: string): string | null {
  const t = ` ${text.toLowerCase()} `
    .replace(/\s(at|apenstaartje)\s/g, "@")
    .replace(/\s(dot|punt|period)\s/g, ".")
    .replace(/\s(underscore)\s/g, "_")
    .replace(/\s(dash|hyphen|minus|streepje)\s/g, "-")
    .replace(/\s+/g, "");
  const m = t.match(/[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/);
  return m ? m[0] : null;
}

export function parsePhone(text: string): string | null {
  const t = words(text)
    .map((w) => (w === "plus" ? "+" : (NUMBER_WORDS[w] ?? w)))
    .join("")
    .replace(/[^\d+]/g, "");
  const digits = t.replace(/\D/g, "");
  return digits.length >= 9 ? (t.startsWith("+") ? `+${digits}` : digits) : null;
}

export function parseWeight(text: string): string | null {
  const t = normalize(text)
    .replace(/\b(kilos?|kilograms?|kgs?)\b/g, "kg")
    .replace(/\b(tonnes?|tons?)\b/g, "t");
  const m = t.match(/(\d+(?:[.,]\d+)?)\s*(kg|t)?/);
  if (!m) return null;
  return `${m[1]} ${m[2] ?? "kg"}`;
}

// ─── Per-question reading of a spoken answer ─────────────────

export type InputKind =
  | "postcode"
  | "date"
  | "email"
  | "phone"
  | "weight"
  | "address"
  | "text"
  | "longtext";

/** "Ganzeweide one one seven" -> "Ganzeweide 117" (runs of spoken digits become numbers). */
export function spokenDigitsToNumbers(text: string): string {
  return text.replace(
    /\b((?:zero|oh|one|two|three|four|five|six|seven|eight|nine)(?:[\s-]+(?:zero|oh|one|two|three|four|five|six|seven|eight|nine))*)\b/gi,
    (run) =>
      run
        .split(/[\s-]+/)
        .map((w) => NUMBER_WORDS[w.toLowerCase()] ?? w)
        .join(""),
  );
}

/** Reads a spoken answer for a typed field. `sure` means the format was recognised cleanly, so it
 * can be accepted without asking back; otherwise it is shown for a quick confirmation. */
export function readSpoken(kind: InputKind, text: string): { value: string; sure: boolean } | null {
  const raw = text.trim();
  if (!raw) return null;
  switch (kind) {
    case "postcode": {
      const pc = parsePostcode(raw);
      if (pc) return { value: pc, sure: true };
      // Postcodes contain digits; a bare word ("Kerkstraat") is a street name, so ask again.
      const digits = spokenDigitsToNumbers(raw);
      return /\d/.test(digits) ? { value: digits.toUpperCase(), sure: false } : null;
    }
    case "date": {
      const d = parseDate(raw);
      return d ? { value: d, sure: true } : null;
    }
    case "email": {
      const e = parseEmail(raw);
      // Spoken e-mail addresses are error-prone: always read back.
      return e ? { value: e, sure: false } : null;
    }
    case "phone": {
      const p = parsePhone(raw);
      if (!p) return null;
      return { value: p, sure: p.replace(/\D/g, "").length >= 10 };
    }
    case "weight": {
      const w = parseWeight(raw);
      return w ? { value: w, sure: true } : { value: raw, sure: false };
    }
    case "address":
      return {
        value: spokenDigitsToNumbers(raw).replace(/^./, (c) => c.toUpperCase()),
        sure: false,
      };
    default:
      return { value: raw.replace(/^./, (c) => c.toUpperCase()), sure: false };
  }
}

/** Multiple choice edits: "loading and unloading", "not the transport one", "none". */
export function matchOptionEdits(
  text: string,
  options: Option[],
): { add: string[]; remove: string[]; none: boolean } | null {
  const t = ` ${normalize(text)} `;
  if (/ (none|nothing|no extras|no thanks|not needed|geen) /.test(t))
    return { add: [], remove: [], none: true };
  const m = t.match(/ (remove|without|not|no|drop|untick|deselect|take off|cancel) (the )?(.+)$/);
  if (m) {
    const removed = matchOptions(m[3], options) ?? [];
    const before = t.slice(0, m.index ?? 0);
    const added = before.trim() ? (matchOptions(before, options) ?? []) : [];
    if (removed.length || added.length) return { add: added, remove: removed, none: false };
  }
  const added = matchOptions(text, options);
  return added && added.length ? { add: added, remove: [], none: false } : null;
}

const NUMBER_WORD_VALUES: Record<string, number> = {
  three: 3,
  six: 6,
  twelve: 12,
  eighteen: 18,
  "twenty seven": 27,
  "thirty six": 36,
  "forty eight": 48,
};

/** Extra spoken forms for a numeric label like "12 m³": "12", "twelve", "twelve cubic metres". */
export function volumeSynonyms(m3: number): string[] {
  const word = Object.entries(NUMBER_WORD_VALUES).find(([, n]) => n === m3)?.[0];
  return [String(m3), `${m3} cubic`, `${m3} cubic metres`, `${m3} cubic meters`, `${m3} m3`].concat(
    word ? [word, `${word} cubic`, `${word} cubic metres`, `${word} cubic meters`] : [],
  );
}
