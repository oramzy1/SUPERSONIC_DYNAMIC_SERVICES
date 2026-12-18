/** Turns spoken transcripts into form values. Pure functions: no browser APIs, easy to test.
 * Understands English and Dutch side by side: the browser transcribes in the chosen language, and
 * the two vocabularies barely overlap, so no language switch is needed here. */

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

// ─── Dutch numbers ───────────────────────────────────────────

const NL_SMALL: Record<string, number> = {
  nul: 0,
  een: 1,
  twee: 2,
  drie: 3,
  vier: 4,
  vijf: 5,
  zes: 6,
  zeven: 7,
  acht: 8,
  negen: 9,
  tien: 10,
  elf: 11,
  twaalf: 12,
  dertien: 13,
  veertien: 14,
  vijftien: 15,
  zestien: 16,
  zeventien: 17,
  achttien: 18,
  negentien: 19,
};
const NL_TENS: Record<string, number> = {
  twintig: 20,
  dertig: 30,
  veertig: 40,
  vijftig: 50,
  zestig: 60,
  zeventig: 70,
  tachtig: 80,
  negentig: 90,
};

/** One Dutch number word: "vierenzestig" -> 64, "vijftienhonderd" -> 1500. */
export function dutchNumber(word: string): number | null {
  const w = normalize(word);
  if (w in NL_SMALL) return NL_SMALL[w];
  if (w in NL_TENS) return NL_TENS[w];
  for (const [name, size] of [
    ["duizend", 1000],
    ["honderd", 100],
  ] as const) {
    const at = w.indexOf(name);
    if (at < 0) continue;
    const left = at ? dutchNumber(w.slice(0, at)) : 1;
    const rest = w.slice(at + name.length).replace(/^en/, "");
    const right = rest ? dutchNumber(rest) : 0;
    return left === null || right === null ? null : left * size + right;
  }
  for (const [name, tens] of Object.entries(NL_TENS)) {
    if (!w.endsWith(`en${name}`)) continue;
    const unit = NL_SMALL[w.slice(0, -name.length - 2)];
    if (unit > 0 && unit < 10) return tens + unit;
  }
  return null;
}

/** Replaces Dutch number words with digits: ["honderd","zeventien"] -> ["117"]. "een" is usually
 * just "a", so it only counts next to another number. */
function foldDutchNumbers(tokens: string[]): string[] {
  const isNum = (w?: string) => !!w && (/^\d+$/.test(w) || dutchNumber(w) !== null);
  const out: string[] = [];
  let last: number | null = null; // value of the previous token if it was a number word
  tokens.forEach((tok, i) => {
    const n = dutchNumber(tok);
    const article =
      normalize(tok) === "een" &&
      !isNum(tokens[i - 1]) &&
      !(isNum(tokens[i + 1]) && normalize(tokens[i + 1]) !== "een");
    if (n === null || article) {
      out.push(tok);
      last = null;
      return;
    }
    let merged: number | null = null;
    if (last) {
      if ((n === 100 && last < 100) || (n === 1000 && last < 1000)) merged = last * n;
      else if (n > 0 && ((last % 1000 === 0 && n < 1000) || (last % 100 === 0 && n < 100)))
        merged = last + n;
    }
    if (merged !== null) out[out.length - 1] = String(merged);
    else out.push(String(n));
    last = merged ?? n;
  });
  return out;
}

// ─── Voice commands ──────────────────────────────────────────

export type Command = "back" | "repeat" | "skip" | "stop" | "next";

export function detectCommand(text: string): Command | null {
  const t = ` ${normalize(text)} `;
  if (/ (go )?back | previous | terug | vorige /.test(t)) return "back";
  if (
    / (repeat|say (that|it) again|pardon|sorry what|come again|herhaal|herhalen|nog (een keer|eens)|wat zei je|wat zeg je) /.test(
      t,
    )
  )
    return "repeat";
  if (
    / (skip|no thanks|not needed|overslaan|sla (dit |deze |die |dat |het )?(maar )?over|niet nodig|hoeft niet|nee (dank je|dank u|dankjewel|bedankt)|weet ik (nog )?niet) /.test(
      t,
    )
  )
    return "skip";
  if (
    / (stop listening|stop talking|be quiet|mute|stop met (luisteren|praten)|wees stil|stil) /.test(
      t,
    )
  )
    return "stop";
  if (
    / (next|continue|move on|that s all|thats all|that is all|done|ga (maar )?(door|verder)|doorgaan|volgende|verder|klaar|dat was het|dat is alles|dat was alles) /.test(
      t,
    )
  )
    return "next";
  return null;
}

export function parseYesNo(text: string): boolean | null {
  const t = ` ${normalize(text)} `;
  if (/ (no problem|geen probleem) /.test(t)) return true;
  // Refusals first: "that's not right" and "dat klopt niet" also contain a yes-word.
  if (
    / (no|nope|nah|wrong|incorrect|not (right|correct|ok|okay|quite)|isn t|change|nee|neen|niet|fout|verkeerd|onjuist|andere) /.test(
      t,
    )
  )
    return false;
  if (
    / (yes|yeah|yep|yup|correct|right|exactly|sure|ok|okay|oke|perfect|ja|jawel|jazeker|zeker|klopt|precies|juist|prima|goed|akkoord) /.test(
      t,
    )
  )
    return true;
  return null;
}

/** On the review screen: send the request, or change something. Sending needs a clear, unnegated
 * request, because it can't be taken back. */
export function parseReview(text: string): "send" | "change" | null {
  const t = ` ${normalize(text)} `;
  if (
    / (change|edit|fix|update|wrong|correct the|not right|wijzig|wijzigen|verander|veranderen|aanpassen|pas|bewerk|fout|verkeerd|klopt niet|niet goed) /.test(
      t,
    )
  )
    return "change";
  if (/ (no|not|don t|wait|nee|niet|nog niet|wacht) /.test(t)) return null;
  if (
    / (send|submit|book it|go ahead|looks good|all good|that s right|perfect|yes|confirm|done|verstuur|versturen|verzend|verzenden|stuur|ja|akkoord|bevestig|klopt|prima|ziet er goed uit|klaar) /.test(
      t,
    )
  )
    return "send";
  return null;
}

/** Drops the "please change the…" part, leaving what to change. */
export const stripChangeWords = (text: string) =>
  normalize(text)
    .split(" ")
    .filter(
      (w) =>
        !/^(change|edit|fix|update|the|my|please|wrong|is|correct|wijzig|wijzigen|verander|veranderen|aanpassen|pas|aan|bewerk|de|het|mijn|graag|fout|verkeerd|klopt|niet|wil|ik)$/.test(
          w,
        ),
    )
    .join(" ");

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
  eerste: 1,
  een: 1,
  tweede: 2,
  twee: 2,
  derde: 3,
  drie: 3,
  vierde: 4,
  vier: 4,
  vijfde: 5,
  vijf: 5,
  zesde: 6,
  zes: 6,
  zevende: 7,
  zeven: 7,
  laatste: -1,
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
  // Dutch
  "ik",
  "wij",
  "we",
  "wil",
  "willen",
  "graag",
  "zou",
  "heb",
  "hebben",
  "nodig",
  "een",
  "de",
  "het",
  "mijn",
  "ons",
  "onze",
  "en",
  "met",
  "voor",
  "van",
  "naar",
  "die",
  "dat",
  "dit",
  "er",
  "ook",
  "wel",
  "maar",
  "doe",
  "alsjeblieft",
  "gaan",
  "ga",
  "moet",
  "moeten",
  "kan",
  "laten",
  "hulp",
  "bij",
  "in",
  "op",
  "verhuizen",
  "verhuizing",
  "verhuis",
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
  "eerste",
  "tweede",
  "derde",
  "vierde",
  "vijfde",
  "zesde",
  "zevende",
  "laatste",
]);

/** "option two", "number 3", "the second one", "the last one" -> index. Bare numbers are not
 * ordinals ("twelve cubic metres", "the 27 one" name an option, not a position). */
function ordinalPick(spoken: string[], count: number): number | null {
  for (let i = 0; i < spoken.length; i++) {
    const w = spoken[i];
    if (!(w in ORDINALS) || w === "one") continue;
    const prev = spoken[i - 1];
    const positional =
      ORDINAL_WORDS.has(w) ||
      /^\d(st|nd|rd|th)$/.test(w) ||
      ["option", "number", "optie", "nummer"].includes(prev);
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

const NONE =
  / (none|nothing|no extras|no thanks|not needed|niks|niets|niet nodig|geen (van|extra|extra s|dank|enkele) .*|geen) $| (none|nothing|no extras|no thanks|not needed|niks|niets|niet nodig|geen (van|extra|extra s|enkele)) /;

/** Multiple choice: every option clearly mentioned. [] means "none". null means nothing understood. */
export function matchOptions(text: string, options: Option[]): string[] | null {
  const t = ` ${normalize(text)} `;
  if (NONE.test(t)) return [];
  const spoken = words(text);
  const picked = options.filter(
    (o) =>
      scoreOption(spoken, o) >= 0.25 ||
      (o.synonyms ?? []).some((p) => t.includes(` ${normalize(p)} `)),
  );
  return picked.length ? [...new Set(picked.map((o) => o.v))] : null;
}

// ─── Structured values ───────────────────────────────────────

/** Dutch letter names, as recognisers sometimes write them. */
const LETTER_NAMES: Record<string, string> = {
  bee: "b",
  cee: "c",
  see: "c",
  dee: "d",
  ef: "f",
  gee: "g",
  ge: "g",
  haa: "h",
  ha: "h",
  jee: "j",
  kaa: "k",
  ka: "k",
  el: "l",
  em: "m",
  pee: "p",
  er: "r",
  es: "s",
  tee: "t",
  vee: "v",
  wee: "w",
  zet: "z",
};

function spokenToCompact(text: string): string {
  // "six four one three g c" -> "6413gc"; "vierenzestig dertien g van gerard c van cornelis" too.
  const cleaned = normalize(text)
    .replace(/\b([a-z]) van [a-z]+/g, "$1")
    .replace(/\ben dan\b/g, " ")
    .replace(/ en ([a-z]{2})$/, " $1")
    .replace(/(\d{4}) (in|te) [a-z]{3,}.*$/, "$1");
  let digitsSeen = false;
  return foldDutchNumbers(words(cleaned))
    .map((w) => {
      const v = NUMBER_WORDS[w] ?? (digitsSeen ? (LETTER_NAMES[w] ?? w) : w);
      if (/^\d/.test(v)) digitsSeen = true;
      return v;
    })
    .map((w) => (/^[a-z]+$/.test(w) && w.length > 2 ? ` ${w} ` : w))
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
const WEEKDAYS = [
  /\b(sunday|zondag)/,
  /\b(monday|maandag)/,
  /\b(tuesday|dinsdag)/,
  /\b(wednesday|woensdag)/,
  /\b(thursday|donderdag)/,
  /\b(friday|vrijdag)/,
  /\b(saturday|zaterdag)/,
];

/** "derde" -> 3, "vijfentwintigste" -> 25, "12de" -> 12 */
function dutchOrdinal(word: string): number | null {
  if (word === "eerste") return 1;
  if (word === "derde") return 3;
  const m = word.match(/^(.+?)(ste|de|e)$/);
  if (!m) return null;
  return /^\d{1,2}$/.test(m[1]) ? Number(m[1]) : word.length > 4 ? dutchNumber(m[1]) : null;
}

export function toISODate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; // local date, never UTC
}

/** Understands "12 January", "the 3rd of March", "tomorrow", "next Friday", "12/01", "in two weeks",
 * "vijfentwintig december", "volgende week vrijdag", "over twee weken". A named date wins over a
 * weekday ("Friday 15 January"). Past dates roll forward to next year. */
export function parseDate(text: string, today = new Date()): string | null {
  const t = normalize(text);
  const base = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  // Calendar arithmetic, not milliseconds: days are 23 or 25 hours long when the clocks change.
  const plus = (days: number, months = 0) =>
    toISODate(new Date(base.getFullYear(), base.getMonth() + months, base.getDate() + days));

  let month = -1;
  let day = -1;
  let year = -1;
  let tens = 0; // "twenty fifth" -> 25
  const tokens = words(t).map((w, i, all) => (w === "een" && all[i + 1] in MONTHS ? "1" : w));
  for (const raw of foldDutchNumbers(tokens)) {
    const w = raw.replace(/(st|nd|rd|th)$/, "");
    const nl = dutchOrdinal(raw);
    if (raw in MONTHS) month = MONTHS[raw];
    else if (raw === "twenty" || raw === "thirty") tens = raw === "twenty" ? 20 : 30;
    else if (raw in DAY_WORDS) {
      day = tens + DAY_WORDS[raw];
      tens = 0;
    } else if (nl !== null) day = nl;
    else if (/^\d{4}$/.test(w)) year = Number(w);
    else if (/^\d{1,2}$/.test(w) && day === -1) day = tens + Number(w);
  }
  if (day === -1 && tens) day = tens;
  const slash = text.toLowerCase().match(/\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b/);
  if (slash) {
    day = Number(slash[1]);
    month = Number(slash[2]) - 1;
    if (slash[3]) year = Number(slash[3].length === 2 ? `20${slash[3]}` : slash[3]);
  }
  if (month >= 0 && day >= 1) {
    if (day > 31) return null;
    let d = new Date(year > 0 ? year : base.getFullYear(), month, day);
    if (d.getMonth() !== month) return null;
    if (year < 0 && d < base) d = new Date(base.getFullYear() + 1, month, day);
    return toISODate(d);
  }

  const ahead = t.match(/\b(?:in|over) ([a-z0-9]+) (day|dag|week|weken|month|maand)/);
  if (ahead) {
    const n = /^an?$/.test(ahead[1])
      ? 1
      : Number(NUMBER_WORDS[ahead[1]] ?? dutchNumber(ahead[1]) ?? ahead[1]);
    if (n > 0 && n < 100) {
      if (/^(month|maand)/.test(ahead[2])) return plus(0, n);
      return plus(/^we/.test(ahead[2]) ? n * 7 : n);
    }
  }
  const wd = WEEKDAYS.findIndex((re) => re.test(t));
  if (wd >= 0) {
    if (/\b(next week|volgende week)\b/.test(t)) {
      const toNextMonday = 7 - ((base.getDay() + 6) % 7);
      return plus(toNextMonday + ((wd + 6) % 7));
    }
    return plus((wd - base.getDay() + 7) % 7 || 7);
  }
  if (/\b(today|vandaag)\b/.test(t)) return plus(0);
  if (/\b(day after tomorrow|overmorgen)\b/.test(t)) return plus(2);
  if (/\b(tomorrow|morgen)\b/.test(t)) return plus(1);
  return null;
}

export function parseEmail(text: string): string | null {
  const t = ` ${text.toLowerCase()} `
    .replace(/^.*?\s(e-?\s?mail\s?(adres|address)?|adres|address|it|het)\s(is|'s)\s/, " ")
    .replace(/\s(at|apenstaartje|apestaartje)\s/g, "@")
    .replace(/\s(dot|punt|period)\s/g, ".")
    .replace(/\s(underscore|laag streepje|lage streep)\s/g, "_")
    .replace(/\s(dash|hyphen|minus|streepje|koppelteken|min)\s/g, "-")
    .replace(/\s+/g, "");
  const m = t.match(/[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/);
  return m ? m[0] : null;
}

export function parsePhone(text: string): string | null {
  const t = foldDutchNumbers(words(text.replace(/\+/g, " + ")))
    .map((w) => (w === "plus" ? "+" : (NUMBER_WORDS[w] ?? w)))
    .join("")
    .replace(/[^\d+]/g, "");
  const digits = t.replace(/\D/g, "");
  return digits.length >= 9 ? (t.startsWith("+") ? `+${digits}` : digits) : null;
}

export function parseWeight(text: string): string | null {
  const plain = text
    .replace(/(\d)[.,](\d{3})(?!\d)/g, "$1$2") // 1.500 (Dutch) and 1,500 (English) are both 1500
    .replace(/(\d),(\d)/g, "$1.$2"); // 2,5 -> 2.5
  const half = normalize(plain)
    .replace(/\banderhal(f|ve)\b/g, "1.5")
    .replace(/\b(een )?halve ton\b/g, "0.5 ton")
    .replace(/\b([a-z]+)enhal(f|ve)\b/g, (all, n) => {
      const v = dutchNumber(n);
      return v === null ? all : `${v}.5`;
    })
    .replace(/\been ton\b/g, "1 ton");
  const t = foldDutchNumbers(half.split(" "))
    .join(" ")
    .replace(/\b(kilos?|kilograms?|kgs?)\b/g, "kg")
    .replace(/\b(tonnes?|tons?)\b/g, "t")
    .replace(/(\d)(kilos?|kg|tonnes?|tons?)\b/g, (_, d, u) => `${d} ${u[0] === "k" ? "kg" : "t"}`);
  // A number with a unit wins: "2 pallets van 500 kilo" weighs 500 kg, not 2.
  const m = t.match(/(\d+(?:\.\d+)?)\s*(kg|t)\b/) ?? t.match(/(\d+(?:\.\d+)?)/);
  return m ? `${m[1]} ${m[2] ?? "kg"}` : null;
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
  const english = text.replace(
    /\b((?:zero|oh|one|two|three|four|five|six|seven|eight|nine)(?:[\s-]+(?:zero|oh|one|two|three|four|five|six|seven|eight|nine))*)\b/gi,
    (run) =>
      run
        .split(/[\s-]+/)
        .map((w) => NUMBER_WORDS[w.toLowerCase()] ?? w)
        .join(""),
  );
  // Dutch: only after the street name and not inside one ("Drie Koningenstraat" stays as it is).
  const out: string[] = [];
  const tokens = english.split(/\s+/);
  for (let i = 0; i < tokens.length; ) {
    let end = i;
    while (end < tokens.length && dutchNumber(tokens[end]) !== null) end++;
    const follows = tokens[end];
    if (i > 0 && end > i && !(follows && /^[\p{L}]{4,}/u.test(follows))) {
      const run = tokens.slice(i, end);
      out.push(run.length === 1 ? String(dutchNumber(run[0])) : foldDutchNumbers(run).join(""));
      i = end;
    } else out.push(tokens[i++]);
  }
  return out.join(" ");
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
      // Without a spoken unit it may not be a weight at all ("3 pallets"), so check.
      return w
        ? { value: w, sure: /(\b|\d)(kilo|kg|ton)/i.test(raw) }
        : { value: raw, sure: false };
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

/** Multiple choice edits: "loading and unloading", "not the transport one", "none", "wel afval maar
 * geen opslag", "de opslag niet". */
export function matchOptionEdits(
  text: string,
  options: Option[],
): { add: string[]; remove: string[]; none: boolean } | null {
  if (NONE.test(` ${normalize(text)} `)) return { add: [], remove: [], none: true };
  const add: string[] = [];
  const remove: string[] = [];
  for (const clause of ` ${normalize(text)} `.split(/ (?:but|maar) /)) {
    const t = ` ${clause.trim()} `;
    const trailing = t.match(/^(.+) (niet|weg|eraf|verwijderen|weghalen) $/);
    const leading = t.match(
      / (remove|without|not|no|drop|untick|deselect|take off|cancel|zonder|geen|niet|verwijder|behalve) ((?:the|de|het) )?(.+)$/,
    );
    const off = trailing?.[1] ?? leading?.[3];
    const removed = off ? (matchOptions(off, options) ?? []) : [];
    if (removed.length) {
      remove.push(...removed);
      const before = trailing ? "" : t.slice(0, leading?.index ?? 0);
      if (before.trim()) add.push(...(matchOptions(before, options) ?? []));
    } else add.push(...(matchOptions(t, options) ?? []));
  }
  return add.length || remove.length ? { add, remove, none: false } : null;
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
const DUTCH_VOLUMES: Record<number, string> = {
  3: "drie",
  6: "zes",
  12: "twaalf",
  18: "achttien",
  27: "zevenentwintig",
  36: "zesendertig",
  48: "achtenveertig",
};

/** Extra spoken forms for a numeric label like "12 m³": "12", "twelve", "twelve cubic metres". */
export function volumeSynonyms(m3: number): string[] {
  const word = Object.entries(NUMBER_WORD_VALUES).find(([, n]) => n === m3)?.[0];
  const nl = DUTCH_VOLUMES[m3];
  return [String(m3), `${m3} cubic`, `${m3} cubic metres`, `${m3} cubic meters`, `${m3} m3`]
    .concat(word ? [word, `${word} cubic`, `${word} cubic metres`, `${word} cubic meters`] : [])
    .concat([`${m3} kuub`, `${m3} kubieke meter`])
    .concat(nl ? [nl, `${nl} kuub`, `${nl} kubieke meter`] : []);
}
