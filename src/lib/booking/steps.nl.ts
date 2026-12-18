/** Dutch wording for the guided booking: same questions, ids and values as steps.ts. */
import { EXTRA_SERVICES, SERVICE_OPTIONS, STORAGE_SIZES, type ServiceType } from "./schema";
import { volumeSynonyms } from "./parse";
import type { Ctx, Step } from "./steps";

export const SHORT_SERVICE_NL: Record<ServiceType, string> = {
  "student-moving": "Studentenverhuizing",
  "residential-moving": "Particuliere verhuizing",
  "enterprise-moving": "Bedrijfsverhuizing",
  "smart-storage": "Opslag",
  "sustainable-waste": "Afvalverwijdering",
  "freight-haulage": "Vrachtvervoer",
};

type Words = { label: string; synonyms: string[] };
const words = (label: string, synonyms: string): Words => ({
  label,
  synonyms: synonyms.split(",").map((s) => s.trim()),
});

const SERVICES: Record<ServiceType, Words> = {
  "student-moving": words(
    "Studentenverhuizing & kleine verhuizing",
    "student, studenten, studentenkamer, studentenhuis, kamer, studio, kleine verhuizing, paar spullen",
  ),
  "residential-moving": words(
    "Particuliere verhuizing, lokaal & lange afstand",
    "huis, woning, appartement, flat, gezin, familie, particulier, huisverhuizing, thuis",
  ),
  "enterprise-moving": words(
    "Bedrijfs- & kantoorverhuizing",
    "kantoor, bedrijf, zaak, zakelijk, winkel, kantoorverhuizing, bedrijfsverhuizing, werkplek",
  ),
  "smart-storage": words(
    "Slimme opslag",
    "opslag, opslaan, opslagruimte, stallen, bewaren, opbergen, storage",
  ),
  "sustainable-waste": words(
    "Duurzame afvalverwijdering",
    "afval, rommel, troep, puin, grofvuil, weggooien, ontruiming, ontruimen, recyclen, recycling",
  ),
  "freight-haulage": words(
    "Betrouwbaar vrachtvervoer",
    "vracht, goederen, pallet, pallets, lading, vrachtwagen, transport, vervoer, vervoeren, zending",
  ),
};

const OFF_HOURS = "buiten werktijd, avond, s avonds, weekend, feestdag, feestdagen";
const DISMANTLE = words("Hulp bij demonteren", "demonteren, demontage, uit elkaar halen");

const MOVING: Words[] = [
  words("Afvalverwijdering/recycling", "afval, rommel, recyclen, afval verwijderen"),
  words("Opslag, kort of lang", "opslag, opslaan, opslagruimte, storage"),
  words("Verhuizen buiten werktijd/in het weekend/op feestdagen", OFF_HOURS),
  words(
    "Demonteren/monteren",
    "demonteren, monteren, demontage, montage, uit elkaar halen, in elkaar zetten",
  ),
];

/** Same order as EXTRA_SERVICES in schema.ts. */
const EXTRAS: Record<ServiceType, Words[]> = {
  "student-moving": MOVING,
  "residential-moving": MOVING,
  "enterprise-moving": MOVING,
  "smart-storage": [
    words("Hulp bij inpakken", "inpakken, pakken, inpakhulp"),
    DISMANTLE,
    words("Ophalen tijdens werktijd/doordeweeks", "tijdens werktijd, doordeweeks, overdag"),
    words("Ophalen buiten werktijd/in het weekend/op feestdagen", OFF_HOURS),
  ],
  "sustainable-waste": [
    words("Hulp bij afval sorteren", "sorteren, scheiden, afval scheiden"),
    DISMANTLE,
    words("Ophalen buiten werktijd/in het weekend/op feestdagen", OFF_HOURS),
  ],
  "freight-haulage": [
    words("Hulp bij laden", "laden, inladen"),
    words("Hulp bij lossen", "lossen, uitladen"),
    words("Transport buiten werktijd/in het weekend/op feestdagen", OFF_HOURS),
    words("Vracht een nacht opslaan", "opslag, opslaan, nachtopslag, overnachten, nacht"),
  ],
};

const is = (c: Ctx, ...s: ServiceType[]) => !!c.a.serviceType && s.includes(c.a.serviceType);
const pickUp = (c: Ctx) => is(c, "sustainable-waste", "freight-haulage");
const hi = (c: Ctx, word: string) => (c.firstName ? `${word} ${c.firstName}!` : `${word}!`);

type NlStep = Pick<Step, "title" | "say"> & Partial<Pick<Step, "hint" | "placeholder" | "options">>;

export const STEPS_NL: Record<string, NlStep> = {
  service: {
    title: () => "Waar kunnen we je mee helpen?",
    hint: (c) =>
      c.voice
        ? "Kies er een, of vertel gewoon wat je van plan bent."
        : "Kies er een om te beginnen.",
    say: (c) => [
      `${hi(c, "Hoi")} Laten we je offerte regelen. Waar kunnen we je vandaag mee helpen?`,
      `${hi(c, "Hallo")} Fijn dat je er bent. Vertel eens, waar gaat het om: een verhuizing, opslag, afval of vracht?`,
      `${hi(c, "Welkom")} Ik houd het kort. Wat voor dienst zoek je?`,
    ],
    options: () => SERVICE_OPTIONS.map((o) => ({ v: o.v, ...SERVICES[o.v] })),
  },
  fromPostcode: {
    title: (c) =>
      is(c, "smart-storage")
        ? "Wat is je postcode?"
        : pickUp(c)
          ? "Wat is de postcode van het ophaaladres?"
          : "Waar verhuis je vandaan? Postcode",
    hint: () => "Bijvoorbeeld 6413 GC.",
    say: (c) =>
      is(c, "sustainable-waste")
        ? [
            "Waar mogen we het afval ophalen? Alleen de postcode is nu genoeg.",
            "We beginnen met het ophaaladres. Wat is de postcode daar?",
          ]
        : is(c, "freight-haulage")
          ? [
              "Waar halen we de vracht op? De postcode is voor nu genoeg.",
              "Eerst het ophaaladres. Wat is de postcode?",
            ]
          : is(c, "smart-storage")
            ? ["Waar zit je ergens? Je postcode is genoeg.", "Wat is je postcode?"]
            : [
                "Waar verhuis je vandaan? Begin maar met de postcode.",
                "We beginnen met de plek die je verlaat. Wat is de postcode?",
              ],
  },
  fromAddress: {
    title: (c) => (pickUp(c) ? "Wat is het ophaaladres?" : "En de straat en het huisnummer?"),
    hint: () => "Straat en huisnummer.",
    placeholder: "Straat en huisnummer",
    say: () => [
      "En de straat en het huisnummer?",
      "Dank je. Welke straat is het, en welk nummer?",
      "Fijn. Dan nu graag de straat met het huisnummer.",
    ],
  },
  toPostcode: {
    title: (c) =>
      is(c, "freight-haulage")
        ? "Wat is de postcode van het bezorgadres?"
        : "Waar verhuis je naartoe? Postcode",
    hint: () => "Bijvoorbeeld 1012 LG.",
    say: (c) =>
      is(c, "freight-haulage")
        ? [
            "En waar moet het allemaal naartoe? Wat is de postcode daar?",
            "Dan nu het bezorgadres. Welke postcode is dat?",
          ]
        : [
            "Spannend! Waar is de nieuwe plek? Alleen de postcode.",
            "En waar verhuis je naartoe? Eerst de postcode.",
          ],
  },
  toAddress: {
    title: (c) =>
      is(c, "freight-haulage") ? "En het bezorgadres?" : "En de nieuwe straat en het huisnummer?",
    placeholder: "Straat en huisnummer",
    say: () => [
      "Perfect. En de straat en het nummer daar?",
      "Mooi. Wat is het volledige adres aan de andere kant?",
    ],
  },
  date: {
    title: (c) =>
      is(c, "smart-storage")
        ? "Wanneer moet de opslag ingaan?"
        : is(c, "sustainable-waste")
          ? "Wanneer mogen we het afval ophalen?"
          : is(c, "freight-haulage")
            ? "Wanneer mogen we de vracht ophalen?"
            : "Wanneer wil je verhuizen?",
    hint: (c) =>
      c.voice
        ? "Zeg bijvoorbeeld “volgende week vrijdag” of “12 januari”."
        : "Kies een datum, of sla over als je het nog niet weet.",
    say: (c) =>
      is(c, "smart-storage")
        ? ["Wanneer wil je dat de opslag ingaat?", "Vanaf welke datum heb je de ruimte nodig?"]
        : is(c, "sustainable-waste")
          ? ["Wanneer komt het ophalen je goed uit?", "Op welke dag mogen we langskomen?"]
          : is(c, "freight-haulage")
            ? ["Wanneer mogen we het ophalen?", "Welke dag komt goed uit voor het ophalen?"]
            : ["En dan de grote dag. Wanneer wil je verhuizen?", "Wanneer hoop je te verhuizen?"],
  },
  deliveryDate: {
    title: (c) =>
      is(c, "smart-storage")
        ? "Tot wanneer heb je opslag nodig?"
        : "Wanneer moet het bezorgd worden?",
    say: (c) =>
      is(c, "smart-storage")
        ? [
            "En tot wanneer heb je het ongeveer nodig?",
            "Hoe lang ongeveer? Noem een einddatum, als je die weet.",
          ]
        : ["En wanneer moet het aankomen?", "Welke bezorgdatum heb je in gedachten?"],
  },
  storageSize: {
    title: () => "Welke ruimte past bij jou?",
    hint: (c) =>
      c.voice
        ? "Zeg “de kleinste”, “de grootste” of een maat zoals “12 kuub”."
        : "Kies de maat die het dichtst in de buurt komt.",
    say: () => [
      "Welke maat klinkt goed? Ze gaan van drie tot achtenveertig kuub.",
      "Hoeveel ruimte denk je nodig te hebben?",
    ],
    options: () =>
      STORAGE_SIZES.map((o, i) => ({
        ...o,
        synonyms: [
          ...volumeSynonyms(Number(o.label.split("=")[1]?.replace("m³", "").trim() ?? 0)),
          ...(i === 0 ? ["kleinste", "klein", "kleine"] : []),
          ...(i === STORAGE_SIZES.length - 1 ? ["grootste", "groot", "grote"] : []),
        ],
      })),
  },
  freightWeight: {
    title: () => "Wat weegt de vracht in totaal?",
    placeholder: "bijv. 1500 kg",
    say: () => [
      "Hoe zwaar is de lading ongeveer, alles bij elkaar?",
      "Wat is het totale gewicht, zo ongeveer?",
    ],
  },
  extras: {
    title: () => "Nog extra diensten?",
    hint: () => "Kies er zoveel als je wilt, of geen.",
    say: () => [
      "Kan een van deze extra's helpen? Noem er zoveel als je wilt, of zeg: geen.",
      "Kunnen we je verder nog iets uit handen nemen? Het hoeft niet.",
    ],
    options: (c) => {
      const s = c.a.serviceType;
      return s ? EXTRA_SERVICES[s].map((o, i) => ({ ...o, ...EXTRAS[s][i] })) : [];
    },
  },
  description: {
    title: () => "Vertel ons iets meer",
    hint: () => "Grootte, verdieping, lift, bijzondere spullen… minimaal 15 tekens.",
    placeholder: "bijv. Driekamerwoning, derde verdieping, geen lift, een piano",
    say: () => [
      "Vertel eens iets over de klus. Hoe groot is het, zijn er trappen, is er iets breekbaars of zwaars?",
      "Schets eens een beeld. Om hoeveel kamers gaat het, welke verdieping, en zijn er bijzondere spullen?",
    ],
  },
  video: {
    title: () => "Een korte video toevoegen? (optioneel)",
    hint: () => "Met een korte rondleiding kunnen we een betere prijs geven. Overslaan mag.",
    say: () => [
      "Als je wilt, voeg dan een korte video van je spullen toe. Dat helpt echt. Of zeg: overslaan.",
      "Het hoeft niet, maar het is wel handig: een korte video. Overslaan mag ook.",
    ],
  },
  account: {
    title: () => "Zullen we je accountgegevens gebruiken?",
    say: (c) => [
      `Bijna klaar! Zal ik ${c.accountName ?? "je naam"} en ${c.accountEmail ?? "het e-mailadres van je account"} gebruiken voor deze offerte?`,
      `We zijn er bijna. Kunnen we je bereiken als ${c.accountName ?? "jou"}, op ${c.accountEmail ?? "het e-mailadres van je account"}?`,
    ],
  },
  name: {
    title: () => "Op welke naam mag de offerte?",
    placeholder: "Volledige naam",
    say: () => [
      "Geen probleem. Welke naam mag er op de offerte?",
      "Prima. Op wiens naam zet ik het?",
    ],
  },
  email: {
    title: () => "Welk e-mailadres mogen we gebruiken?",
    placeholder: "naam@voorbeeld.nl",
    say: () => [
      "En naar welk e-mailadres mogen we de offerte sturen? Spellen mag ook.",
      "Welk e-mailadres zullen we gebruiken?",
    ],
  },
  company: {
    title: () => "Bedrijfsnaam? (optioneel)",
    placeholder: "Bedrijfsnaam",
    say: (c) =>
      is(c, "enterprise-moving", "freight-haulage")
        ? ["Voor welk bedrijf is dit?", "En de bedrijfsnaam?"]
        : [
            "Is dit voor een bedrijf? Zo niet, zeg dan gewoon: overslaan.",
            "Wil je nog een bedrijfsnaam toevoegen? Overslaan mag gerust.",
          ],
  },
  phone: {
    title: () => "Op welk nummer ben je het best bereikbaar?",
    say: () => [
      "De laatste! Op welk nummer kunnen we je het best bereiken?",
      "En tot slot een telefoonnummer, voor als we nog iets willen nagaan.",
    ],
  },
};

export const ACK_NL = {
  service: (name: string) => [`${name}, leuk.`, `${name}, goede keuze.`, "Perfect."],
  extras: ["Genoteerd.", "Goed idee.", "Toegevoegd."],
  noExtras: ["Geen extra's, geen probleem.", "Lekker simpel, prima."],
  description: ["Daar hebben we echt iets aan, dank je wel.", "Dank je, dat helpt enorm."],
  video: "De video is binnen, dank je wel!",
  account: "Mooi.",
  skipped: ["Prima, dat slaan we over.", "Geen probleem."],
  readBack: ["staat genoteerd.", "perfect.", "helder.", "genoteerd."],
  size: (m3: string) => `${m3} kuub, goede keuze.`,
  other: ["Helder.", "Dank je.", "Oké.", "Mooi.", ""],
};
