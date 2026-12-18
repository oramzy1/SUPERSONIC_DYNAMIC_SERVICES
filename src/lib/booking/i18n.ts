/** Languages for the guided booking. Screen and spoken texts are written in English in the code and
 * looked up here for Dutch; anything missing falls back to English. The questions themselves live
 * in steps.ts and steps.nl.ts. */
export type Lang = "en" | "nl";
export type Translate = (text: string, vars?: Record<string, string | number>) => string;

/** Used for speech recognition, the speaking voice and dates. */
export const locale = (lang: Lang = "en") => (lang === "nl" ? "nl-NL" : "en-GB");

const LANG_KEY = "sds_voice_lang";

/** The last choice, otherwise the browser's language. */
export function preferredLang(): Lang {
  try {
    const saved = localStorage.getItem(LANG_KEY);
    if (saved === "en" || saved === "nl") return saved;
  } catch {
    /* storage unavailable */
  }
  return typeof navigator !== "undefined" && /^nl\b/i.test(navigator.language) ? "nl" : "en";
}

export function rememberLang(lang: Lang) {
  try {
    localStorage.setItem(LANG_KEY, lang);
  } catch {
    /* storage unavailable */
  }
}

export const translator =
  (lang: Lang): Translate =>
  (text, vars) =>
    ((lang === "nl" && NL[text]) || text).replace(/\{(\w+)\}/g, (all, k) =>
      vars && k in vars ? String(vars[k]) : all,
    );

export const NL: Record<string, string> = {
  // Intro
  "Hi {name}, let's book together": "Hoi {name}, we regelen het samen",
  "Let's book together": "We regelen het samen",
  "I'll ask the same questions as our quote form, one at a time. Just talk to me: read out an option, say your postcode, describe the job. Tapping and typing still work whenever you prefer.":
    "Ik stel dezelfde vragen als ons offerteformulier, één voor één. Praat gewoon met me: lees een optie voor, zeg je postcode, beschrijf de klus. Tikken en typen kan ook altijd.",
  "You have a booking in progress. Pick up where you left off?":
    "Je was al bezig met een aanvraag. Verdergaan waar je gebleven was?",
  "Continue by voice": "Verder met praten",
  "Start talking": "Begin met praten",
  "Continue, read to me": "Verder, lees me voor",
  "Read questions to me": "Lees de vragen voor",
  "Continue by tap & type": "Verder met tikken en typen",
  "I'd rather tap & type": "Liever tikken en typen",
  "Start over": "Opnieuw beginnen",
  "Voice answers are turned into text by your browser's speech service (Google in Chrome, Apple in Safari). We only keep the text answers. See our":
    "Gesproken antwoorden worden tekst via de spraakdienst van je browser (Google in Chrome, Apple in Safari). Wij bewaren alleen de tekst. Zie ons",
  "privacy policy": "privacybeleid",
  "Microphone access is blocked, so I'll read the questions and you can tap or type the answers.":
    "De microfoon is geblokkeerd. Ik lees de vragen voor en jij tikt of typt de antwoorden.",
  "This browser can't listen yet, so I'll read the questions and you can tap or type the answers.":
    "Deze browser kan nog niet luisteren. Ik lees de vragen voor en jij tikt of typt de antwoorden.",
  "Use the classic form instead": "Liever het gewone formulier",
  "Please sign in to request your quote.": "Log in om je offerte aan te vragen.",

  // Controls
  "Unmute assistant": "Geluid van de assistent aan",
  "Mute assistant": "Geluid van de assistent uit",
  "Exit to the classic form": "Terug naar het gewone formulier",
  "Question {i} of {n}": "Vraag {i} van {n}",
  "Stop listening": "Stop met luisteren",
  "Answer by voice": "Antwoord met je stem",
  "Listening, tap to stop": "Ik luister, tik om te stoppen",
  "Speak instead of typing": "Praten in plaats van typen",
  "Listening…": "Ik luister…",
  "Listening… read out your choice": "Ik luister… lees je keuze voor",
  "Say it instead": "Zeg het liever",
  "(or tap the mic and say it)": "(of tik op de microfoon en zeg het)",
  Mic: "Microfoon",
  Back: "Terug",
  Skip: "Overslaan",
  Continue: "Verder",
  Correct: "Klopt",
  Edit: "Aanpassen",
  "Yes, use these": "Ja, gebruik deze",
  "Use different details": "Andere gegevens gebruiken",
  "Choose a video": "Kies een video",
  "Video added": "Video toegevoegd",
  "Uploading…": "Uploaden…",
  "MP4, MOV or WebM": "MP4, MOV of WebM",
  "Failed to upload video. Please try again.":
    "De video uploaden is niet gelukt. Probeer het opnieuw.",
  "Saving this in a moment. Say “no” or the right answer to change it":
    "Ik sla dit zo op. Zeg “nee” of het juiste antwoord om het te wijzigen",
  "I heard": "Ik hoorde",

  // Spoken replies
  "Got that. Keep talking to add more, or I'll save it in a moment.":
    "Begrepen. Praat gerust verder, anders sla ik het zo op.",
  "Got it. Anything to add?": "Begrepen. Nog iets toe te voegen?",
  "{shown}. I'll save that, unless you say no.": "{shown}. Dat sla ik op, tenzij je nee zegt.",
  "Okay, tell me again.": "Oké, zeg het nog eens.",
  "Hmm, which one was that? You can read out any of the options.":
    "Hmm, welke was dat? Je kunt een van de opties voorlezen.",
  "Did you mean {x}, or {y}?": "Bedoelde je {x}, of {y}?",
  "Which of these would you like? Read any of them out, or say none.":
    "Welke wil je hebben? Lees ze voor, of zeg: geen.",
  " and ": " en ",
  "Added {names}.": "{names} toegevoegd.",
  "Removed {names}.": "{names} verwijderd.",
  "Anything else, or shall we carry on?": "Nog iets, of gaan we verder?",
  "Shall I use those details? Just say yes, or different details.":
    "Zal ik die gegevens gebruiken? Zeg ja, of andere gegevens.",
  "Tap the box to add a video, or just say skip.":
    "Tik op het vak om een video toe te voegen, of zeg: overslaan.",
  "Take your time. Just read out the one you want, like “{first}”.":
    "Rustig aan. Lees gewoon voor welke je wilt, zoals “{first}”.",
  "Take your time. Just read out the one you want.": "Rustig aan. Lees gewoon voor welke je wilt.",
  "Take your time. Or say skip if you'd rather leave this one.":
    "Rustig aan. Of zeg: overslaan, als je deze liever leeg laat.",
  "Take your time. Just say it whenever you're ready, or type it if that's easier.":
    "Rustig aan. Zeg het als je er klaar voor bent, of typ het als dat makkelijker is.",
  "I can't hear you at the moment. Have a look at the message on screen.":
    "Ik kan je nu niet horen. Kijk even naar de melding op je scherm.",
  "I'll pause for now. Tap the microphone whenever you're ready.":
    "Ik wacht even. Tik op de microfoon als je er klaar voor bent.",
  "Sorry, which date was that? Something like “the fourteenth of March” works.":
    "Sorry, welke datum was dat? Zeg bijvoorbeeld “veertien maart”.",
  "I couldn't make out an email address. Try spelling it out, letter by letter.":
    "Ik kon er geen e-mailadres uit halen. Probeer het letter voor letter te spellen.",
  "I didn't get the whole number. Could you say it again, digit by digit?":
    "Ik heb niet het hele nummer gehoord. Kun je het nog eens zeggen, cijfer voor cijfer?",
  "That didn't sound like a postcode. Could you say it again? Four numbers, then two letters.":
    "Dat klonk niet als een postcode. Kun je het nog eens zeggen? Vier cijfers en dan twee letters.",
  "Sorry, could you say that again?": "Sorry, kun je dat nog eens zeggen?",
  "I couldn't tell which option that was. Try reading it out, or tap it.":
    "Ik kon niet horen welke optie dat was. Lees hem voor, of tik erop.",
  "I couldn't tell which options you meant. Tap them instead.":
    "Ik kon niet horen welke opties je bedoelde. Tik ze liever aan.",

  // Review
  "Check your request": "Controleer je aanvraag",
  "Tap any answer to change it, or just tell me.":
    "Tik op een antwoord om het te wijzigen, of zeg het gewoon.",
  "Tap any answer to change it.": "Tik op een antwoord om het te wijzigen.",
  "Say “send it”, or what to change": "Zeg “versturen”, of wat je wilt wijzigen",
  "Send my request": "Verstuur mijn aanvraag",
  "Sending…": "Versturen…",
  "That's everything!": "Dat was alles!",
  "Have a quick look. Say send it when you're happy, or tell me what to change.":
    "Kijk het nog even na. Zeg: versturen, als het klopt, of vertel me wat je wilt wijzigen.",
  "Say send it when you're happy, or tell me what to change, like the date.":
    "Zeg: versturen, als het klopt, of vertel me wat je wilt wijzigen, zoals de datum.",
  "Sending it now. Thank you!": "Ik verstuur het nu. Dank je wel!",
  "Sure, let's change this: {label}.": "Prima, dit passen we aan: {label}.",
  "Different details": "Andere gegevens",
  Added: "Toegevoegd",
  Service: "Dienst",
  "From postcode": "Van postcode",
  "From address": "Van adres",
  "To postcode": "Naar postcode",
  "To address": "Naar adres",
  Date: "Datum",
  "End / delivery date": "Eind- / bezorgdatum",
  "Unit size": "Grootte opslagruimte",
  "Total weight": "Totaal gewicht",
  "Extra services": "Extra diensten",
  Details: "Omschrijving",
  Video: "Video",
  "Contact details": "Contactgegevens",
  Name: "Naam",
  Email: "E-mail",
  Company: "Bedrijf",
  Phone: "Telefoon",

  // Checks (steps.ts and schema.ts)
  "Please answer this one before we continue.": "Beantwoord deze vraag voordat we verdergaan.",
  "Please choose one of the options.": "Kies een van de opties.",
  "Please choose a service.": "Kies een dienst.",
  "Please enter a postcode.": "Vul een postcode in.",
  "Please enter a more complete address (min 10 characters).":
    "Vul een vollediger adres in (minimaal 10 tekens).",
  "Please enter a more complete destination address (min 10 characters).":
    "Vul een vollediger bestemmingsadres in (minimaal 10 tekens).",
  "This date can't be before the first date.": "Deze datum kan niet vóór de eerste datum liggen.",
  "Please add at least 15 characters describing your request.":
    "Beschrijf je aanvraag in minimaal 15 tekens.",
  "Please enter a name.": "Vul een naam in.",
  "Invalid email": "Ongeldig e-mailadres",
  Required: "Verplicht",
  "Please check your answers.": "Controleer je antwoorden.",

  // Microphone problems (useSpeech.ts)
  "Try again": "Opnieuw proberen",
  "Tap & type instead": "Liever tikken en typen",
  "Microphone access is blocked": "De microfoon is geblokkeerd",
  "Click the icon at the left of the address bar, set Microphone to Allow, then reload the page. On Windows, also check Settings → Privacy & security → Microphone → “Let desktop apps access your microphone”.":
    "Klik op het pictogram links in de adresbalk, zet Microfoon op Toestaan en laad de pagina opnieuw. Controleer in Windows ook Instellingen → Privacy en beveiliging → Microfoon → toegang voor bureaublad-apps.",
  "No microphone found": "Geen microfoon gevonden",
  "Check that a microphone is connected and not muted, and that Chrome is using it: chrome://settings/content/microphone.":
    "Controleer of er een microfoon is aangesloten, of het geluid aan staat en of Chrome hem gebruikt: chrome://settings/content/microphone.",
  "Chrome can't reach its speech service": "Chrome kan de spraakdienst niet bereiken",
  "Chrome sends speech to Google to turn it into text, so it needs internet access to Google. A VPN, firewall or ad blocker can block this. Try again, try Microsoft Edge, or tap and type instead.":
    "Chrome laat Google je spraak omzetten in tekst en heeft daarvoor verbinding met Google nodig. Een VPN, firewall of adblocker kan dat tegenhouden. Probeer het opnieuw, probeer Microsoft Edge, of tik en typ.",
  "Speech recognition isn't available in this language here":
    "Spraakherkenning is hier niet beschikbaar in deze taal",
  "Try the latest Chrome or Edge, or tap and type instead.":
    "Probeer de nieuwste Chrome of Edge, of tik en typ.",
  "Your microphone works, but no words are coming back":
    "Je microfoon werkt, maar er komt geen tekst terug",
  "Chrome can hear you, but its speech service isn't returning text. This usually means it can't reach Google (VPN, firewall, or a Chrome build without Google services such as Brave or Chromium). Try Microsoft Edge, or tap and type.":
    "Chrome hoort je wel, maar de spraakdienst stuurt geen tekst terug. Meestal is Google dan niet bereikbaar (door een VPN, firewall, of een browser zonder Google-diensten zoals Brave of Chromium). Probeer Microsoft Edge, of tik en typ.",
  "I can't hear any sound from your microphone": "Ik hoor geen geluid uit je microfoon",
  "If you're speaking, Chrome may be using the wrong or a muted microphone. Click the microphone icon in the address bar to pick the right one, check it isn't muted, and on Windows check Settings → Privacy & security → Microphone.":
    "Als je wel praat, gebruikt Chrome misschien de verkeerde of een gedempte microfoon. Klik op het microfoonpictogram in de adresbalk om de juiste te kiezen, controleer of het geluid aan staat, en kijk in Windows bij Instellingen → Privacy en beveiliging → Microfoon.",
};
