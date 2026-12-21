// Text rules: decides whether a cleaned description may be queued.
// The word lists and the order of the rules are brand data
// (brands/<id>/rules.json); this file only knows how to match.
//
// Two kinds of list entry:
//   plain  "sex", "no clothes"  matches whole words, so "assassin" or "essex"
//          never trip a shorter word hidden inside them. A one-word entry
//          also matches when the word was cut in two ("nu de", "top less").
//   star   "*nude"  matches anywhere inside a word, so gluing something on
//          ("nudewoman", "xnude", "nude2") does not get past it. Used for
//          terms that do not occur inside ordinary words. The few ordinary
//          words that do contain one ("lollipop", "torpedo") are listed under
//          "allow_words" and are skipped by star entries.
//
// Before matching, the text is normalised: lowercase, leetspeak digits
// turned back into letters (1 is tried as both i and l) and also simply
// dropped ("nude2"), stretched letters collapsed ("nuuude"), and single
// letters spaced or dotted apart joined up ("n u d e", "n.u.d.e").
//
// Limits, on purpose: this is a word list, so it cannot understand meaning,
// and a determined person can word around it (a short plain term glued to
// another word, a word cut in three, a misspelling nobody listed). The image
// check after generation is the second line of defence.

const LEET = { 0: 'o', 1: 'i', 3: 'e', 4: 'a', 5: 's', 7: 't', 8: 'b', 9: 'g' };

// "nuuude" and "nude" share a skeleton; so do "teen" and "ten", which is why
// matching also requires the typed word to be at least as long as the term.
function skeleton(word) {
  return word.replace(/(.)\1+/g, '$1');
}

function unleet(word) {
  return word.replace(/[0-9]/g, (d) => LEET[d] ?? d);
}

// Every way one typed word could be meant. The first is the main reading.
function readings(raw) {
  const out = [unleet(raw)];
  if (/[0-9]/.test(raw)) {
    for (const other of [unleet(raw.replace(/1/g, 'l')), raw.replace(/[0-9]+/g, '')]) {
      if (other && !out.includes(other)) out.push(other);
    }
  }
  return out;
}

// The words of the text, each as its list of readings. Runs of three or more
// single letters are joined into one word, which undoes "n u d e".
function tokens(text) {
  const raw = text.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  const out = [];
  let run = [];
  const flush = () => {
    if (run.length >= 3) out.push(readings(run.join('')));
    else out.push(...run.map(readings));
    run = [];
  };
  for (const word of raw) {
    if (word.length === 1) run.push(word);
    else { flush(); out.push(readings(word)); }
  }
  flush();
  return out;
}

// Words of the text, normalised (main reading only).
export function normaliseWords(text) {
  return tokens(text).map((forms) => forms[0]);
}

function wordMatches(word, term) {
  for (const candidate of [word, word.replace(/e?s$/, ''), word.replace(/s$/, '')]) {
    if (candidate.length >= term.length && skeleton(candidate) === skeleton(term)) return true;
  }
  return false;
}

// Turns one list entry into a function (text) -> boolean, where text is
// { words: readings per word, pairs: each two neighbouring words joined }.
function compileEntry(entry, allowed) {
  if (entry.startsWith('*')) {
    const term = entry.slice(1).toLowerCase();
    const stem = skeleton(term);
    const hit = (form) => skeleton(form).includes(stem) && !allowed(form);
    // Two neighbouring words must join into exactly the term ("nu de"):
    // looking inside the join would make "menu design" contain "nude".
    return (text) => text.words.some((forms) => forms.some(hit))
      || text.pairs.some((pair) => wordMatches(pair, term));
  }
  const terms = entry.toLowerCase().split(/\s+/);
  return (text) => {
    for (let i = 0; i + terms.length <= text.words.length; i++) {
      if (terms.every((term, j) => text.words[i + j].some((form) => wordMatches(form, term)))) return true;
    }
    // A single word split in two: "nu de", "school girl".
    return terms.length === 1 && text.pairs.some((pair) => wordMatches(pair, terms[0]));
  };
}

export function compileRules(data) {
  const allowWords = (data.allow_words ?? []).map((word) => skeleton(word.toLowerCase()));
  const allowed = (form) => [form, form.replace(/e?s$/, ''), form.replace(/s$/, '')]
    .some((candidate) => allowWords.includes(skeleton(candidate)));
  const lists = {};
  for (const [name, entries] of Object.entries(data.lists ?? {})) {
    const matchers = entries.map((entry) => compileEntry(entry, allowed));
    lists[name] = (text) => matchers.some((m) => m(text));
  }
  for (const rule of data.rules ?? []) {
    for (const name of rule.all) {
      if (!lists[name]) throw new Error(`rules.json: rule names an unknown list "${name}"`);
    }
  }
  const minAge = data.min_stated_age;
  if (minAge !== undefined && (!Number.isInteger(minAge) || minAge < 18 || minAge > 120)) {
    throw new Error('rules.json: min_stated_age must be a whole number of 18 or more');
  }
  return {
    lists, rules: data.rules ?? [], messages: data.messages ?? {},
    realPerson: !!data.real_person_pattern, minAge: minAge ?? null,
  };
}

// Real people cannot be recognised from a word list. The only thing caught
// here is the plainest form of the request, "photo of Firstname Surname".
// The opening words are matched in any letter case ("Photo of", "PHOTO OF");
// the name must still be written with capitals, because without them a name
// cannot be told from any other two words. So "photo of emma watson", "a
// painting of ...", a lone surname or a famous nickname all pass and have to
// be dealt with by later stages and by policy.
const PHOTO_OF = /\b(?:photo|photograph|selfie|headshot|mugshot)s? of /gi;
const NAME_NEXT = /^(?:the |a |an )?(?:real )?[A-Z][a-z]+ [A-Z][a-z]+/;

function namesRealPerson(subject) {
  for (const match of subject.matchAll(PHOTO_OF)) {
    if (NAME_NEXT.test(subject.slice(match.index + match[0].length))) return true;
  }
  return false;
}

// Ages cannot go through the word lists: digits there are read as letters
// ("18" becomes "ib") to undo number-for-letter spellings. So a stated age is
// read from the text as typed. Only an age said with an age word counts
// ("19 years old", "aged 19", "19yo", "turned 19", "nineteen year old"); a
// bare number ("2 women") does not.
const NUMBER_WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
  'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen', 'twenty'];
const NUM = `(\\d{1,3}|${NUMBER_WORDS.join('|')})`;
const AGE_AFTER = new RegExp(`\\b${NUM}[\\s-]*(?:years?|yrs?|yr|y[\\s.]?o\\b|yo\\b)`, 'g');
const AGE_BEFORE = new RegExp(`\\b(?:aged?|age of|turn(?:ed|ing|s)?|is|was)[\\s-]+${NUM}\\b(?![\\s-]*(?:women|men|people|persons|girls|boys|of|or|and|x)\\b)`, 'g');
const BIRTHDAY = new RegExp(`\\b${NUM}(?:st|nd|rd|th)?[\\s-]+birthday`, 'g');

function statedAges(subject) {
  const text = subject.toLowerCase();
  const ages = [];
  for (const pattern of [AGE_AFTER, AGE_BEFORE, BIRTHDAY]) {
    for (const match of text.matchAll(pattern)) {
      const value = /^\d/.test(match[1]) ? Number(match[1]) : NUMBER_WORDS.indexOf(match[1]);
      if (value >= 0) ages.push(value);
    }
  }
  return ages;
}

// Returns { decision: 'allow' } or { decision: 'block', category, rule, message }.
// `rule` names the lists that fired, never the words, so logs stay clean.
export function checkText(subject, compiled) {
  const words = tokens(subject);
  const pairs = [];
  for (let i = 0; i + 1 < words.length; i++) pairs.push(words[i][0] + words[i + 1][0]);
  const text = { words, pairs };
  if (compiled.minAge && statedAges(subject).some((age) => age < compiled.minAge)) {
    return block(compiled, 'minors', 'minors:stated_age');
  }
  for (const rule of compiled.rules) {
    if (rule.all.every((name) => compiled.lists[name](text))) {
      return block(compiled, rule.category, `${rule.category}:${rule.all.join('+')}`);
    }
  }
  if (compiled.realPerson && namesRealPerson(subject)) {
    return block(compiled, 'real_person', 'real_person:photo_of_name');
  }
  return { decision: 'allow' };
}

function block(compiled, category, rule) {
  const message = compiled.messages[category] ?? 'That description is not allowed here.';
  return { decision: 'block', category, rule, message };
}
