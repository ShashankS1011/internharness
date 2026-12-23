/**
 * InternHarness pure client-side logic (no DOM or global storage access).
 */

export const PAGE_SIZE = 100;
export const FRESHNESS_NEW_HOURS = 72;
export const FRESHNESS_DEFAULT_DAYS = 45;
export const FRESHNESS_OLDER_DAYS = 120;
export const TRACKER_STORAGE_KEY = "internharness:tracker:v1";
export const LAST_VISIT_STORAGE_KEY = "internharness:last_visit:v1";
export const PROFILE_STORAGE_KEY = "internharness:profile:v1";
export const PREFERENCES_STORAGE_KEY = "internharness:preferences:v1";

export const CATEGORIES = Object.freeze([
  "Software",
  "Data",
  "AI/ML",
  "Product",
  "Quant",
  "IT & Security",
  "Hardware & Embedded",
]);

export const US_STATES = Object.freeze({
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California",
  CO: "Colorado", CT: "Connecticut", DE: "Delaware", DC: "District of Columbia",
  FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois", IN: "Indiana",
  IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland",
  MA: "Massachusetts", MI: "Michigan", MN: "Minnesota", MS: "Mississippi", MO: "Missouri",
  MT: "Montana", NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey",
  NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota", OH: "Ohio",
  OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina",
  SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia",
  WA: "Washington", WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming",
});

export const WORK_MODE_LABELS = Object.freeze({
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "Onsite",
});

const EASTERN_DATE = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", dateStyle: "short" });
const NO_SPONSORSHIP = "No visa sponsorship";
const US_PERSONS_ONLY = "US citizens & green card holders only";
const EXPORT_CHECK = "Export-controlled: mostly US citizens & green card holders";
const CITIZENSHIP_LABELS = {
  required: ["US citizen required", "warn"],
  us_person: [US_PERSONS_ONLY, "warn"],
  export_check: [EXPORT_CHECK, "warn"],
  not_required: ["Citizenship not required", "ok"],
};
const SPONSORSHIP_LABELS = {
  not_offered: [NO_SPONSORSHIP, "warn"],
  offered: ["Sponsorship offered", "ok"],
  opt_cpt: ["OPT/CPT accepted", "ok"],
};

export const DEFAULT_FILTERS = Object.freeze({
  q: "",
  roles: Object.freeze([]),
  categories: Object.freeze([]),
  term: "",
  state: "",
  workMode: "",
  postedWithin: "",
  thisWeek: false,
  hideApplied: false,
  sort: "newest",
  usOnly: false,
  ats: "",
  hideCitizenOnly: false,
  hideNoSponsorship: false,
  classYear: "",
  degree: "",
  new24h: false,
  sinceLastVisit: false,
  includeOlder: false,
});

const MS_PER_MIN = 60_000;
const MS_PER_HOUR = 3_600_000;
const MS_PER_DAY = 86_400_000;

const SNAPSHOT_FIELDS = [
  "id",
  "company",
  "title",
  "location",
  "states",
  "category",
  "url",
  "ats",
  "first_seen_at",
  "first_seen_exact",
  "ats_published_at",
  "term_guess",
  "role_family",
  "us_flag",
  "tags",
  "tag_status",
];

const DEGREE_LABELS = {
  bachelors: "Bachelor's",
  masters: "Master's",
  phd: "PhD",
};

const VISA_SUMMARY_LABELS = {
  "citizen-permanent": "US citizen / PR",
  "opt-cpt": "F-1",
  sponsorship: "Needs sponsorship",
};

const US_POSITIVE_FLAGS = new Set(["us", "mixed", "yes", "true", "us_only"]);
const POSTED_WITHIN_OPTIONS = new Set(["7", "14", "30", "45", "120"]);
const LEGACY_FAMILY_TO_CATEGORY = {
  CS: "Software",
  "PM-tech": "Product",
  "AI/ML": "AI/ML",
  Data: "Data",
  Quant: "Quant",
};

const SEARCH_FILLER_WORDS = new Set([
  "intern", "interns", "internship", "internships", "coop", "co-op",
  "summer", "fall", "spring", "winter", "2025", "2026", "2027", "2028", "2029", "2030",
  "student", "program", "role", "roles", "job", "jobs", "position", "positions",
  "in", "at", "near", "for", "the", "a", "an", "of", "and", "or",
]);

const ROLE_CLUSTERS = [
  {
    id: "swe",
    canonical: "software engineer",
    category: "Software",
    triggers: [
      "swe", "sde", "software", "software engineer", "software engineering", "software developer",
      "software dev", "dev", "developer", "programmer", "coding", "backend", "back end", "back-end",
      "frontend", "front end", "front-end", "full stack", "fullstack", "full-stack", "mobile",
      "ios", "android", "web", "web developer", "platform", "infrastructure", "distributed systems",
      "systems", "compiler", "sdet", "qa", "qa automation", "solutions engineer", "forward deployed",
      "gameplay", "game developer", "game engineer", "engineer",
    ],
    exactTerms: [
      "software engineer", "software engineering", "software developer", "software development",
      "swe", "sde", "software",
    ],
    closeTerms: [
      "backend", "back-end", "back end", "frontend", "front-end", "front end",
      "full stack", "full-stack", "fullstack", "mobile", "ios", "android",
      "platform", "infrastructure", "web developer", "web development", "distributed systems",
      "developer", "programmer", "compiler", "sdet", "qa automation", "quality assurance",
      "solutions engineer", "forward deployed", "applications engineer", "application engineer",
      "release engineer", "gameplay", "game", "systems",
    ],
    relatedTerms: ["devops", "site reliability", "sre", "cloud", "embedded", "firmware", "automation"],
  },
  {
    id: "ml",
    canonical: "machine learning & AI",
    category: "AI/ML",
    triggers: [
      "ml", "ai", "ai/ml", "ml/ai", "machine learning", "deep learning", "llm", "llms", "nlp",
      "computer vision", "cv", "genai", "generative ai", "artificial intelligence",
      "applied scientist", "research scientist", "ai research", "ml research",
      "reinforcement learning", "multimodal", "agentic", "research",
    ],
    exactTerms: [
      "machine learning", "ml", "ai", "artificial intelligence", "deep learning",
      "llm", "nlp", "computer vision", "generative ai", "genai", "applied scientist",
      "ai research", "ml research",
    ],
    closeTerms: [
      "research scientist", "research engineer", "reinforcement learning", "foundation model",
      "multimodal", "agentic", "speech", "perception", "autonomy", "robot learning",
      "natural language", "research",
    ],
    relatedTerms: ["data science", "data scientist", "robotics"],
  },
  {
    id: "data",
    canonical: "data & analytics",
    category: "Data",
    triggers: [
      "data", "data science", "data scientist", "data analyst", "data analytics", "data engineer",
      "data engineering", "analytics", "analyst", "analytics engineer", "bi",
      "business intelligence", "sql", "biostatistics", "decision science", "product analyst",
    ],
    exactTerms: [
      "data analyst", "data analytics", "data science", "data scientist",
      "data engineer", "data engineering", "analytics engineer", "business intelligence",
      "analytics", "bi",
    ],
    closeTerms: [
      "data", "product analyst", "decision science", "biostatistics", "statistical",
      "bioinformatics", "data platform", "data pipeline", "data warehouse", "sql", "analyst",
    ],
    relatedTerms: ["machine learning", "ai", "quantitative"],
  },
  {
    id: "pm",
    canonical: "product management",
    category: "Product",
    triggers: [
      "pm", "product", "product manager", "product management", "apm", "tpm",
      "technical program manager", "technical product manager", "product owner", "program manager",
    ],
    exactTerms: [
      "product manager", "product management", "technical product", "technical program manager",
      "technical program management", "associate product manager", "apm", "tpm", "product owner",
    ],
    closeTerms: ["product analyst", "program manager", "product operations", "product strategy"],
    relatedTerms: ["product design", "ux"],
  },
  {
    id: "design",
    canonical: "product & UX design",
    category: "Product",
    triggers: [
      "ux", "ui", "ui/ux", "ux/ui", "product design", "product designer", "ux design",
      "ux designer", "ux research", "ux researcher", "interaction design", "design systems",
      "user experience", "designer",
    ],
    exactTerms: [
      "product design", "product designer", "ux design", "ux designer", "ui/ux", "ux/ui",
      "ux research", "ux researcher", "interaction design", "user experience", "design systems",
    ],
    closeTerms: ["ux", "ui", "visual design", "hci", "human computer interaction"],
    relatedTerms: ["product management", "frontend"],
  },
  {
    id: "quant",
    canonical: "quantitative trading & research",
    category: "Quant",
    triggers: [
      "quant", "quantitative", "trading", "trader", "quantitative researcher",
      "quantitative developer", "quantitative trader", "quantitative analyst",
      "systematic trading", "algorithmic trading", "algo trading",
    ],
    exactTerms: [
      "quantitative", "quant", "systematic trading", "algorithmic trading",
      "trading research", "quantitative researcher", "quantitative developer", "quantitative trader",
    ],
    closeTerms: ["trading", "trader", "strategist", "market making"],
    relatedTerms: ["machine learning", "data science", "software"],
  },
  {
    id: "security",
    canonical: "IT & security",
    category: "IT & Security",
    triggers: [
      "security", "cyber", "cybersecurity", "infosec", "appsec", "information security",
      "security engineer", "cloud", "devops", "sre", "site reliability", "network",
      "network engineer", "it", "information technology", "sysadmin", "help desk",
      "tech support", "devsecops", "pentest", "soc",
    ],
    exactTerms: [
      "cybersecurity", "security engineer", "security analyst", "information security",
      "infosec", "appsec", "cloud security", "devops", "sre", "site reliability",
      "cloud engineer", "network engineer", "information technology", "it intern",
      "it support", "help desk", "service desk",
    ],
    closeTerms: [
      "security", "cyber", "cloud", "infrastructure", "network", "systems admin",
      "sysadmin", "database admin", "iam", "threat", "soc", "it operations", "it",
    ],
    relatedTerms: ["platform", "systems", "backend"],
  },
  {
    id: "hardware",
    canonical: "hardware & embedded",
    category: "Hardware & Embedded",
    triggers: [
      "embedded", "firmware", "hardware", "electrical", "electrical engineer", "ee", "ece",
      "computer engineering", "robotics", "mechatronics", "fpga", "asic", "vlsi", "silicon",
      "rtl", "pcb", "analog", "rf", "semiconductor", "verification", "validation",
      "test engineer", "avionics", "autonomy",
    ],
    exactTerms: [
      "embedded", "firmware", "hardware engineer", "hardware engineering", "hardware design",
      "electrical engineer", "electrical engineering", "computer engineering", "robotics",
      "mechatronics", "fpga", "asic", "vlsi", "rtl", "silicon", "design verification",
      "formal verification", "analog design", "digital design", "rf engineer", "pcb",
    ],
    closeTerms: [
      "hardware", "electrical", "electronics", "semiconductor", "validation", "test engineer",
      "test engineering", "avionics", "autonomy", "gnc", "photonics", "quantum",
      "microcontroller", "rtos", "layout", "verification",
    ],
    relatedTerms: ["systems", "software", "computer vision"],
  },
];

// Query location aliases (cities, metros, state names, safe 2-letter codes).
const QUERY_LOCATIONS = [
  // Multi-word cities & metros first (longest match wins).
  ["new york city", "NY", "New York City", ["new york", "nyc", "manhattan", "brooklyn"]],
  ["new york", "NY", "New York", ["new york", "nyc", "manhattan", "brooklyn"]],
  ["san francisco", "CA", "San Francisco", ["san francisco", "bay area"]],
  ["bay area", "CA", "Bay Area", ["bay area", "san francisco", "palo alto", "mountain view", "sunnyvale", "san jose", "menlo park", "cupertino", "santa clara"]],
  ["silicon valley", "CA", "Silicon Valley", ["silicon valley", "palo alto", "mountain view", "sunnyvale", "san jose", "santa clara", "cupertino", "menlo park"]],
  ["los angeles", "CA", "Los Angeles", ["los angeles", "santa monica", "culver city", "el segundo", "burbank", "pasadena"]],
  ["san diego", "CA", "San Diego", ["san diego"]],
  ["san jose", "CA", "San Jose", ["san jose"]],
  ["palo alto", "CA", "Palo Alto", ["palo alto"]],
  ["mountain view", "CA", "Mountain View", ["mountain view"]],
  ["santa clara", "CA", "Santa Clara", ["santa clara"]],
  ["menlo park", "CA", "Menlo Park", ["menlo park"]],
  ["redwood city", "CA", "Redwood City", ["redwood city"]],
  ["san mateo", "CA", "San Mateo", ["san mateo"]],
  ["san antonio", "TX", "San Antonio", ["san antonio"]],
  ["fort worth", "TX", "Fort Worth", ["fort worth"]],
  ["washington dc", "DC", "Washington, DC", ["washington", "district of columbia"]],
  ["washington d.c.", "DC", "Washington, DC", ["washington", "district of columbia"]],
  ["district of columbia", "DC", "Washington, DC", ["washington", "district of columbia"]],
  ["salt lake city", "UT", "Salt Lake City", ["salt lake city"]],
  ["kansas city", "MO", "Kansas City", ["kansas city"]],
  ["las vegas", "NV", "Las Vegas", ["las vegas"]],
  ["ann arbor", "MI", "Ann Arbor", ["ann arbor"]],
  ["st louis", "MO", "St. Louis", ["st louis", "saint louis"]],
  ["saint louis", "MO", "St. Louis", ["st louis", "saint louis"]],
  ["new orleans", "LA", "New Orleans", ["new orleans"]],
  ["scotts valley", "CA", "Scotts Valley", ["scotts valley"]],
  ["long beach", "CA", "Long Beach", ["long beach"]],
  ["santa monica", "CA", "Santa Monica", ["santa monica"]],
  ["chapel hill", "NC", "Chapel Hill", ["chapel hill"]],
  ["jersey city", "NJ", "Jersey City", ["jersey city"]],
  ["new haven", "CT", "New Haven", ["new haven"]],
  // Single-word US cities & metro abbreviations.
  ["nyc", "NY", "New York City", ["new york", "nyc", "manhattan", "brooklyn"]],
  ["manhattan", "NY", "Manhattan", ["manhattan", "new york", "nyc"]],
  ["brooklyn", "NY", "Brooklyn", ["brooklyn", "new york", "nyc"]],
  ["sf", "CA", "San Francisco", ["san francisco", "bay area"]],
  ["seattle", "WA", "Seattle", ["seattle", "bellevue", "redmond"]],
  ["bellevue", "WA", "Bellevue", ["bellevue"]],
  ["redmond", "WA", "Redmond", ["redmond"]],
  ["boston", "MA", "Boston", ["boston", "cambridge", "somerville", "waltham"]],
  ["chicago", "IL", "Chicago", ["chicago"]],
  ["austin", "TX", "Austin", ["austin"]],
  ["dallas", "TX", "Dallas", ["dallas", "plano", "irving"]],
  ["houston", "TX", "Houston", ["houston"]],
  ["plano", "TX", "Plano", ["plano"]],
  ["atlanta", "GA", "Atlanta", ["atlanta"]],
  ["denver", "CO", "Denver", ["denver", "boulder"]],
  ["boulder", "CO", "Boulder", ["boulder"]],
  ["miami", "FL", "Miami", ["miami"]],
  ["orlando", "FL", "Orlando", ["orlando"]],
  ["tampa", "FL", "Tampa", ["tampa"]],
  ["phoenix", "AZ", "Phoenix", ["phoenix", "scottsdale", "tempe"]],
  ["scottsdale", "AZ", "Scottsdale", ["scottsdale"]],
  ["pittsburgh", "PA", "Pittsburgh", ["pittsburgh"]],
  ["philadelphia", "PA", "Philadelphia", ["philadelphia"]],
  ["philly", "PA", "Philadelphia", ["philadelphia"]],
  ["detroit", "MI", "Detroit", ["detroit", "dearborn", "ann arbor"]],
  ["minneapolis", "MN", "Minneapolis", ["minneapolis"]],
  ["raleigh", "NC", "Raleigh", ["raleigh", "durham", "cary"]],
  ["charlotte", "NC", "Charlotte", ["charlotte"]],
  ["nashville", "TN", "Nashville", ["nashville"]],
  ["indianapolis", "IN", "Indianapolis", ["indianapolis"]],
  ["columbus", "OH", "Columbus", ["columbus"]],
  ["cincinnati", "OH", "Cincinnati", ["cincinnati"]],
  ["cleveland", "OH", "Cleveland", ["cleveland"]],
  ["baltimore", "MD", "Baltimore", ["baltimore"]],
  ["irvine", "CA", "Irvine", ["irvine"]],
  ["sunnyvale", "CA", "Sunnyvale", ["sunnyvale"]],
  ["cupertino", "CA", "Cupertino", ["cupertino"]],
  ["milpitas", "CA", "Milpitas", ["milpitas"]],
  ["berkeley", "CA", "Berkeley", ["berkeley"]],
  ["oakland", "CA", "Oakland", ["oakland"]],
  ["sacramento", "CA", "Sacramento", ["sacramento"]],
  ["milwaukee", "WI", "Milwaukee", ["milwaukee"]],
  ["madison", "WI", "Madison", ["madison"]],
  ["portland", "OR", "Portland", ["portland"]],
  ["kalamazoo", "MI", "Kalamazoo", ["kalamazoo"]],
  ["boise", "ID", "Boise", ["boise"]],
  ["honolulu", "HI", "Honolulu", ["honolulu"]],
  ["albuquerque", "NM", "Albuquerque", ["albuquerque"]],
  // Full state names.
  ...Object.entries(US_STATES)
    .filter(([code]) => code !== "NY" && code !== "DC")
    .sort((a, b) => b[1].length - a[1].length)
    .map(([code, name]) => [name.toLowerCase(), code, name, [name.toLowerCase()]]),
];

// 2-letter state codes that do not collide with common English words or tech acronyms.
const SAFE_QUERY_STATE_CODES = new Set([
  "AK", "AL", "AR", "AZ", "CA", "CT", "DC", "FL", "GA", "IA", "IL", "KS", "KY",
  "MA", "MD", "MI", "MN", "MO", "MS", "MT", "NC", "ND", "NE", "NH", "NJ", "NM",
  "NV", "NY", "OH", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VA", "VT", "WA",
  "WI", "WV", "WY",
]);

const STATE_NAME_LOWER_TO_CODE = Object.fromEntries(
  Object.entries(US_STATES).map(([code, name]) => [name.toLowerCase(), code])
);

export function cloneDefaultFilters() {
  return {
    ...DEFAULT_FILTERS,
    roles: [],
    categories: [],
  };
}

function allowedValues(items, allowed) {
  return Array.isArray(items) ? [...new Set(items.filter((item) => allowed.includes(item)))] : [];
}

export function cleanPreferences(source) {
  const where = ["states", "remote"].includes(source?.where) ? source.where : "anywhere";
  return {
    categories: allowedValues(source?.categories, CATEGORIES),
    gradYear: typeof source?.gradYear === "string" && /^20\d{2}$/.test(source.gradYear) ? source.gradYear : "",
    degree: Object.hasOwn(DEGREE_LABELS, source?.degree) ? source.degree : "",
    visa: Object.hasOwn(VISA_SUMMARY_LABELS, source?.visa) ? source.visa : "",
    where,
    states: allowedValues(source?.states, Object.keys(US_STATES)),
  };
}

export function loadPreferences(storage) {
  try {
    if (!storage) return { profile: cleanPreferences(), completed: false, ok: false };
    const savedRaw = storage.getItem(PREFERENCES_STORAGE_KEY);
    const saved = savedRaw ? JSON.parse(savedRaw) : null;
    const legacyRaw = saved ? null : storage.getItem(PROFILE_STORAGE_KEY);
    const legacy = legacyRaw ? JSON.parse(legacyRaw) : null;
    return {
      profile: cleanPreferences(saved?.profile ?? legacy),
      completed: saved?.completed === true,
      ok: true,
    };
  } catch {
    return { profile: cleanPreferences(), completed: false, ok: false };
  }
}

export function savePreferences(storage, profile, { completed = true } = {}) {
  try {
    if (!storage) return false;
    storage.setItem(
      PREFERENCES_STORAGE_KEY,
      JSON.stringify({ profile: cleanPreferences(profile), completed: Boolean(completed) })
    );
    return true;
  } catch {
    return false;
  }
}

export function summarizePreferences(profile) {
  const { categories, gradYear, degree, visa, where, states } = cleanPreferences(profile);
  const catText =
    categories.length > 2
      ? `${categories.slice(0, 2).join(", ")} +${categories.length - 2}`
      : categories.join(", ");
  const location =
    where === "remote"
      ? "Remote only"
      : where === "states" && states.length > 0
        ? states.length > 3
          ? `${states.slice(0, 3).join(", ")} +${states.length - 3}`
          : states.join(", ")
        : "";
  return [catText, gradYear, DEGREE_LABELS[degree], VISA_SUMMARY_LABELS[visa], location]
    .filter(Boolean)
    .join(" · ") || "Edit preferences";
}

export function hasSharedFilterParams(searchInput) {
  const params =
    searchInput instanceof URLSearchParams
      ? searchInput
      : new URLSearchParams(typeof searchInput === "string" ? searchInput : "");
  const sharedKeys = [
    "q", "cat", "role", "term", "state", "mode", "days", "week", "older",
    "sort", "us", "ats", "no_cit", "no_spon", "year", "deg", "new24h", "since_visit", "view",
  ];
  for (const key of sharedKeys) {
    const val = params.get(key);
    if (val && val.trim()) return true;
  }
  return false;
}

export function shouldShowOnboarding(prefsResult, searchInput = "") {
  if (prefsResult?.completed) return false;
  if (hasSharedFilterParams(searchInput)) return false;
  return true;
}

export function safeHttpUrl(raw) {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

export function normalizeTerm(raw) {
  if (typeof raw !== "string") return "";
  const cleaned = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (!cleaned || cleaned === "unknown") return "";
  return cleaned;
}

export function formatTerm(term) {
  const norm = normalizeTerm(term);
  if (!norm) return "";
  return norm
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function formatDegree(deg) {
  if (typeof deg !== "string") return "";
  const key = deg.trim().toLowerCase();
  return DEGREE_LABELS[key] || (key ? key.charAt(0).toUpperCase() + key.slice(1) : "");
}

export function isUsFlag(usFlag) {
  if (typeof usFlag !== "string") return false;
  return US_POSITIVE_FLAGS.has(usFlag.trim().toLowerCase());
}

export function formatTimeAgo(isoString, nowMs = Date.now()) {
  if (typeof isoString !== "string" || !isoString.trim()) return "unknown";
  const ts = Date.parse(isoString);
  if (!Number.isFinite(ts)) return "unknown";
  const diffMs = nowMs - ts;
  if (diffMs < MS_PER_MIN) return "just now";
  if (diffMs < MS_PER_HOUR) {
    const mins = Math.floor(diffMs / MS_PER_MIN);
    return `${mins} min ago`;
  }
  if (diffMs < MS_PER_DAY) {
    const hrs = Math.floor(diffMs / MS_PER_HOUR);
    return `${hrs} hr ago`;
  }
  const days = Math.floor(diffMs / MS_PER_DAY);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

export function formatPostedAge(rowOrPrepared, nowMs = Date.now()) {
  const posting =
    rowOrPrepared && typeof rowOrPrepared === "object" && "raw" in rowOrPrepared
      ? rowOrPrepared
      : preparePosting(rowOrPrepared);
  const ts = posting.sortMs;
  if (!Number.isFinite(ts)) return "";
  const today = EASTERN_DATE.format(nowMs);
  const published = posting.raw.ats_published_at;
  const isTodayDate = /^\d{4}-\d{2}-\d{2}$/.test(published)
    ? Number.isFinite(posting.publishedMs) &&
      EASTERN_DATE.format(posting.publishedMs + 12 * MS_PER_HOUR) === today
    : ts <= nowMs && EASTERN_DATE.format(ts) === today;
  if (isTodayDate) return "Posted today";
  const diffMs = Math.max(0, nowMs - ts);
  if (diffMs < MS_PER_DAY) {
    const hrs = Math.max(1, Math.floor(diffMs / MS_PER_HOUR));
    return hrs === 1 ? "Posted 1 hr ago" : `Posted ${hrs} hr ago`;
  }
  const days = Math.floor(diffMs / MS_PER_DAY);
  return days === 1 ? "Posted 1 day ago" : `Posted ${days} days ago`;
}

export function formatShortDate(isoOrDate) {
  if (typeof isoOrDate !== "string" || !isoOrDate.trim()) return "";
  const s = isoOrDate.trim();
  const ymd = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  const dt = ymd
    ? new Date(Date.UTC(Number(ymd[1]), Number(ymd[2]) - 1, Number(ymd[3])))
    : new Date(s);
  if (!Number.isFinite(dt.getTime())) return "";
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${months[dt.getUTCMonth()]} ${dt.getUTCDate()}, ${dt.getUTCFullYear()}`;
}

export function todayIsoDate(nowMs = Date.now()) {
  const dt = new Date(nowMs);
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function summarizeBoards(meta) {
  const okMap = meta && typeof meta.boards_ok === "object" && meta.boards_ok ? meta.boards_ok : {};
  const totalMap = meta && typeof meta.boards_total === "object" && meta.boards_total ? meta.boards_total : {};
  const keys = Array.from(new Set([...Object.keys(totalMap), ...Object.keys(okMap)])).sort();
  let ok = 0;
  let total = 0;
  const byAts = [];
  for (const ats of keys) {
    const aOk = Number.isFinite(okMap[ats]) ? okMap[ats] : 0;
    const aTotal = Number.isFinite(totalMap[ats]) ? totalMap[ats] : 0;
    ok += aOk;
    total += aTotal;
    byAts.push({ ats, ok: aOk, total: aTotal });
  }
  return { ok, total, byAts };
}

export function extractTagChips(row) {
  const tags = row && typeof row.tags === "object" && row.tags ? row.tags : {};
  const chips = [];

  const cit = tags.citizenship;
  if (cit && typeof cit === "object" && CITIZENSHIP_LABELS[cit.v]) {
    const [label, tone] = CITIZENSHIP_LABELS[cit.v];
    chips.push({
      key: "citizenship",
      label,
      valueText: String(cit.v),
      src: cit.src || "unknown",
      ev: typeof cit.ev === "string" ? cit.ev : "",
      tone,
    });
  }

  const spon = tags.sponsorship;
  if (spon && typeof spon === "object" && SPONSORSHIP_LABELS[spon.v]) {
    const [label, tone] = SPONSORSHIP_LABELS[spon.v];
    chips.push({
      key: "sponsorship",
      label,
      valueText: String(spon.v),
      src: spon.src || "unknown",
      ev: typeof spon.ev === "string" ? spon.ev : "",
      tone,
    });
  }

  const yrs = tags.class_years;
  if (yrs && typeof yrs === "object" && Array.isArray(yrs.v) && yrs.v.length > 0) {
    const sorted = [...yrs.v].map(Number).filter(Number.isFinite).sort((a, b) => a - b);
    if (sorted.length > 0) {
      chips.push({
        key: "class_years",
        label: `Class of ${sorted.join(" / ")}`,
        valueText: sorted.join(", "),
        src: yrs.src || "unknown",
        ev: typeof yrs.ev === "string" ? yrs.ev : "",
        tone: "neutral",
      });
    }
  }

  const deg = tags.degree;
  if (deg && typeof deg === "object" && Array.isArray(deg.v) && deg.v.length > 0) {
    const formatted = deg.v.map(formatDegree).filter(Boolean);
    if (formatted.length > 0) {
      chips.push({
        key: "degree",
        label: formatted.join(" / "),
        valueText: deg.v.join(", "),
        src: deg.src || "unknown",
        ev: typeof deg.ev === "string" ? deg.ev : "",
        tone: "neutral",
      });
    }
  }

  const term = tags.term;
  if (term && typeof term === "object" && term.v && term.v !== "unknown") {
    const formatted = formatTerm(term.v);
    if (formatted) {
      chips.push({
        key: "term",
        label: formatted,
        valueText: String(term.v),
        src: term.src || "unknown",
        ev: typeof term.ev === "string" ? term.ev : "",
        tone: "neutral",
      });
    }
  }

  const mode = tags.work_mode;
  if (mode && typeof mode === "object" && mode.v && mode.v !== "unknown") {
    const label = WORK_MODE_LABELS[String(mode.v).toLowerCase()] || String(mode.v);
    chips.push({
      key: "work_mode",
      label,
      valueText: String(mode.v),
      src: mode.src || "unknown",
      ev: typeof mode.ev === "string" ? mode.ev : "",
      tone: "neutral",
    });
  }

  return chips;
}

export function buildReportIssueUrl(repo, row, chip = null) {
  const safeRepo = typeof repo === "string" && repo.trim() ? repo.trim() : "arnoldokoye/internharness";
  const id = row?.id ?? "unknown";
  const url = row?.url ?? "";
  const company = row?.company ?? "";
  const title = row?.title ?? "";

  let tagField = "all / pending";
  let valueField = row?.tag_status || "pending";
  let sourceLine = "";

  if (chip && chip.key) {
    tagField = chip.key;
    valueField = chip.valueText || chip.label || "unknown";
    sourceLine = `\n- **Source:** ${chip.src || "unknown"}\n- **Evidence quote:** ${chip.ev || "(none)"}`;
  } else {
    const chips = extractTagChips(row);
    if (chips.length > 0) {
      tagField = chips.map((c) => c.key).join(", ");
      valueField = chips.map((c) => `${c.key}=${c.valueText}`).join("; ");
    }
  }

  const issueTitle = chip && chip.key
    ? `Wrong tag (${chip.key}): ${company} - ${title}`.slice(0, 120)
    : `Wrong tag: ${company} - ${title}`.slice(0, 120);

  const body = [
    "### Wrong tag report",
    "",
    `- **Posting ID:** \`${id}\``,
    `- **URL:** ${url}`,
    `- **Tag:** ${tagField}`,
    `- **Current value:** ${valueField}${sourceLine}`,
    "",
    "**What should it be?**",
    "",
  ].join("\n");

  const params = new URLSearchParams({
    title: issueTitle,
    body,
  });
  return `https://github.com/${safeRepo}/issues/new?${params.toString()}`;
}

export function getEffectiveDateMs(row) {
  if (!row || typeof row !== "object") return -Infinity;
  if (typeof row.ats_published_at === "string" && row.ats_published_at.trim()) {
    const trimmedPub = row.ats_published_at.trim();
    const pubMs = Date.parse(trimmedPub);
    if (Number.isFinite(pubMs)) {
      if (
        /^\d{4}-\d{2}-\d{2}$/.test(trimmedPub) &&
        row.first_seen_exact === true &&
        typeof row.first_seen_at === "string" &&
        row.first_seen_at.trim()
      ) {
        const seenMs = Date.parse(row.first_seen_at.trim());
        if (Number.isFinite(seenMs) && new Date(seenMs).toISOString().slice(0, 10) === trimmedPub) {
          return Math.max(pubMs, seenMs);
        }
      }
      return pubMs;
    }
  }
  if (row.first_seen_exact === true && typeof row.first_seen_at === "string" && row.first_seen_at.trim()) {
    const seenMs = Date.parse(row.first_seen_at.trim());
    if (Number.isFinite(seenMs)) return seenMs;
  }
  return -Infinity;
}

export function getFreshnessChip(rowOrPrepared, nowMs = Date.now()) {
  const ts =
    rowOrPrepared && typeof rowOrPrepared === "object" && "sortMs" in rowOrPrepared
      ? rowOrPrepared.sortMs
      : getEffectiveDateMs(rowOrPrepared);
  if (!Number.isFinite(ts)) return null;
  const ageMs = nowMs - ts;
  if (ageMs < FRESHNESS_NEW_HOURS * MS_PER_HOUR) {
    return {
      kind: "new",
      label: "New",
      tone: "ok",
    };
  }
  if (ageMs > FRESHNESS_OLDER_DAYS * MS_PER_DAY) {
    return {
      kind: "evergreen",
      label: "Older listing, may collect resumes year-round",
      tone: "amber",
    };
  }
  return null;
}

export function isNewToday(posting, nowMs = Date.now()) {
  const today = EASTERN_DATE.format(nowMs);
  const seenToday = (ms) => Number.isFinite(ms) && ms <= nowMs && EASTERN_DATE.format(ms) === today;
  const published = posting.raw.ats_published_at;
  const publishedToday = /^\d{4}-\d{2}-\d{2}$/.test(published)
    ? Number.isFinite(posting.publishedMs) &&
      EASTERN_DATE.format(posting.publishedMs + 12 * MS_PER_HOUR) === today
    : seenToday(posting.publishedMs);
  return publishedToday || (posting.firstSeenExact && seenToday(posting.firstSeenMs));
}

export function countNewToday(postings, nowMs = Date.now()) {
  const byFamily = new Map();
  const byCategory = new Map();
  let total = 0;
  for (const posting of postings) {
    if (!isNewToday(posting, nowMs)) continue;
    total++;
    if (posting.roleFamily) {
      byFamily.set(posting.roleFamily, (byFamily.get(posting.roleFamily) || 0) + 1);
    }
    if (posting.category) {
      byCategory.set(posting.category, (byCategory.get(posting.category) || 0) + 1);
    }
  }
  return { total, byFamily, byCategory };
}

function extractStatesFromLocationText(location) {
  if (typeof location !== "string" || !location.trim()) return [];
  const found = new Set();
  const commaRe = /,\s*([A-Z]{2})(?=[\s,;:/)|-]|$)/g;
  let m;
  while ((m = commaRe.exec(location)) !== null) {
    if (Object.hasOwn(US_STATES, m[1])) found.add(m[1]);
  }
  const lower = location.toLowerCase();
  for (const [name, code] of Object.entries(STATE_NAME_LOWER_TO_CODE)) {
    if (new RegExp(`\\b${escapeRegExp(name)}\\b`).test(lower)) {
      found.add(code);
    }
  }
  if (/\b(?:nyc|manhattan|brooklyn)\b/.test(lower)) found.add("NY");
  if (/\b(?:san francisco|bay area|silicon valley|palo alto|mountain view|sunnyvale|santa clara|san jose|los angeles|san diego|irvine)\b/.test(lower)) found.add("CA");
  if (/\b(?:seattle|bellevue|redmond)\b/.test(lower)) found.add("WA");
  if (/\b(?:boston|somerville|waltham)\b/.test(lower)) found.add("MA");
  if (/\b(?:chicago)\b/.test(lower)) found.add("IL");
  if (/\b(?:austin|dallas|houston|plano)\b/.test(lower)) found.add("TX");
  if (/\bwashington\s*,?\s*d\.?\s*c\.?\b/.test(lower)) found.add("DC");
  return Array.from(found).sort();
}

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function tokenizeWords(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[^a-z0-9/+.#-]+/g, " ")
    .split(/\s+/)
    .filter(Boolean);
}

// Damerau-Levenshtein distance with early exit when > maxDist.
export function editDistance(a, b, maxDist = 2) {
  if (a === b) return 0;
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > maxDist) return maxDist + 1;
  const prev2 = new Array(lb + 1);
  let prev = new Array(lb + 1);
  let curr = new Array(lb + 1);
  for (let j = 0; j <= lb; j++) prev[j] = j;
  for (let i = 1; i <= la; i++) {
    curr[0] = i;
    let rowMin = curr[0];
    const ca = a.charCodeAt(i - 1);
    for (let j = 1; j <= lb; j++) {
      const cost = ca === b.charCodeAt(j - 1) ? 0 : 1;
      let val = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && ca === b.charCodeAt(j - 2) && a.charCodeAt(i - 2) === b.charCodeAt(j - 1)) {
        val = Math.min(val, prev2[j - 2] + 1);
      }
      curr[j] = val;
      if (val < rowMin) rowMin = val;
    }
    if (rowMin > maxDist) return maxDist + 1;
    for (let j = 0; j <= lb; j++) prev2[j] = prev[j];
    const tmp = prev;
    prev = curr;
    curr = tmp;
  }
  return prev[lb];
}

function fuzzyMatchWord(token, candidates) {
  if (!token) return false;
  const maxDist = token.length >= 7 ? 2 : token.length >= 4 ? 1 : 0;
  for (let i = 0; i < candidates.length; i++) {
    const c = candidates[i];
    if (c === token) return true;
    if (token.length >= 3 && c.startsWith(token)) return true;
    if (maxDist > 0 && Math.abs(c.length - token.length) <= maxDist && editDistance(token, c, maxDist) <= maxDist) {
      return true;
    }
  }
  return false;
}

function hasTerm(text, words, term) {
  if (term.includes(" ") || term.includes("-") || term.includes("/")) {
    return text.includes(term);
  }
  if (term.length <= 2) {
    return words.includes(term);
  }
  return new RegExp(`\\b${escapeRegExp(term)}`, "i").test(text);
}

export function parseSearchQuery(rawQuery) {
  const raw = typeof rawQuery === "string" ? rawQuery.trim() : "";
  if (!raw) {
    return {
      raw: "",
      roleTokens: [],
      rawTokens: [],
      clusters: [],
      locationState: "",
      locationLabel: "",
      locationTerms: [],
      queryRemote: false,
      hint: "",
    };
  }

  let working = raw.toLowerCase().replace(/[,;]+/g, " ").replace(/\s+/g, " ").trim();
  let locationState = "";
  let locationLabel = "";
  let locationTerms = [];
  let queryRemote = false;

  if (/\bremote\b/.test(working)) {
    queryRemote = true;
    working = working.replace(/\bremote\b/g, " ").replace(/\s+/g, " ").trim();
  }

  // Extract US city / full state name from query (longest match first).
  for (const [phrase, stateCode, label, terms] of QUERY_LOCATIONS) {
    const re = new RegExp(`(?:^|\\s)${escapeRegExp(phrase)}(?=$|\\s)`, "i");
    if (re.test(working)) {
      locationState = stateCode;
      locationLabel = label;
      locationTerms = terms;
      working = working.replace(re, " ").replace(/\s+/g, " ").trim();
      break;
    }
  }

  // Check safe 2-letter US state codes (e.g. "swe intern ny", "data intern tx").
  if (!locationState && working) {
    const parts = working.split(" ");
    for (let i = parts.length - 1; i >= 0; i--) {
      const up = parts[i].toUpperCase();
      if (parts[i].length === 2 && SAFE_QUERY_STATE_CODES.has(up)) {
        locationState = up;
        locationLabel = US_STATES[up];
        locationTerms = [US_STATES[up].toLowerCase()];
        parts.splice(i, 1);
        working = parts.join(" ").trim();
        break;
      }
    }
  }

  const rawTokens = tokenizeWords(working);
  const roleTokens = rawTokens.filter((t) => !SEARCH_FILLER_WORDS.has(t));
  const rolePhrase = roleTokens.join(" ");

  // Match role clusters (exact phrase/token first, then typo-tolerant match).
  const matchedClusters = [];
  const seenClusterIds = new Set();

  if (roleTokens.length > 0) {
    for (const cluster of ROLE_CLUSTERS) {
      let hit = false;
      for (const trig of cluster.triggers) {
        if (trig.includes(" ") || trig.includes("-") || trig.includes("/")) {
          if (rolePhrase.includes(trig)) {
            hit = true;
            break;
          }
          // Typo tolerance on multi-word phrases of same word count.
          const trigWords = trig.split(/[\s-]+/);
          if (trigWords.length === roleTokens.length) {
            const allClose = trigWords.every((tw, idx) => {
              const qt = roleTokens[idx];
              const md = tw.length >= 7 ? 2 : tw.length >= 4 ? 1 : 0;
              return qt === tw || (md > 0 && editDistance(qt, tw, md) <= md);
            });
            if (allClose) {
              hit = true;
              break;
            }
          }
        } else if (roleTokens.includes(trig)) {
          hit = true;
          break;
        } else if (trig.length >= 4) {
          const md = trig.length >= 7 ? 2 : 1;
          if (roleTokens.some((qt) => qt.length >= 4 && editDistance(qt, trig, md) <= md)) {
            hit = true;
            break;
          }
        }
      }
      if (hit && !seenClusterIds.has(cluster.id)) {
        seenClusterIds.add(cluster.id);
        matchedClusters.push(cluster);
      }
    }
  }

  // Prefer specific clusters when "engineer" is combined with ML/Data/Hardware/Security.
  let clusters = matchedClusters;
  if (
    clusters.length > 1 &&
    clusters.some((c) => c.id === "swe") &&
    !roleTokens.some((t) => ["swe", "sde", "software", "backend", "frontend", "fullstack", "mobile", "ios", "android", "web"].includes(t))
  ) {
    clusters = clusters.filter((c) => c.id !== "swe");
  }
  // Prefer Design over PM when query explicitly says "product design" / "ux" / "ui".
  if (
    clusters.length > 1 &&
    clusters.some((c) => c.id === "design") &&
    clusters.some((c) => c.id === "pm") &&
    !roleTokens.some((t) => ["pm", "apm", "tpm", "manager", "management", "owner"].includes(t))
  ) {
    clusters = clusters.filter((c) => c.id !== "pm");
  }

  let hint = "";
  if (clusters.length > 0) {
    const names = clusters.slice(0, 2).map((c) => `'${c.canonical}'`).join(" & ");
    const locSuffix = locationLabel
      ? ` in ${locationLabel}`
      : queryRemote
        ? " (Remote)"
        : "";
    hint = `Showing roles similar to ${names}${locSuffix}`;
  } else if (locationLabel) {
    hint = roleTokens.length > 0
      ? `Showing '${roleTokens.join(" ")}' roles in ${locationLabel}`
      : `Showing roles in ${locationLabel}`;
  } else if (queryRemote && roleTokens.length === 0) {
    hint = "Showing remote roles";
  }

  return {
    raw,
    roleTokens,
    rawTokens,
    clusters,
    locationState,
    locationLabel,
    locationTerms,
    queryRemote,
    hint,
  };
}

export function scoreSearchMatch(posting, parsedQuery) {
  if (!parsedQuery || !parsedQuery.raw) return 1;

  // Location check from query (hard filter when a US city/state or remote was specified).
  let locationBoost = 0;
  if (parsedQuery.locationState) {
    const stateMatch = posting.states.includes(parsedQuery.locationState);
    const termMatch = parsedQuery.locationTerms.some((t) => posting.locationLower.includes(t));
    if (!stateMatch && !termMatch) return 0;
    locationBoost = termMatch ? 20 : 10;
  }
  if (parsedQuery.queryRemote) {
    if (posting.workMode !== "remote" && !posting.searchText.includes("remote")) return 0;
    locationBoost += 10;
  }

  // If the query was only a location or "remote" (or filler words), return location match.
  if (parsedQuery.roleTokens.length === 0) {
    if (parsedQuery.locationState || parsedQuery.queryRemote) {
      return 50 + locationBoost;
    }
    // Fallback for filler-only queries like "summer 2027": check raw tokens against searchText + term.
    const allHit = parsedQuery.rawTokens.every(
      (t) => posting.searchText.includes(t) || posting.term.includes(t)
    );
    return allHit ? 50 : 0;
  }

  let bestScore = 0;
  const title = posting.titleLower;
  const titleWords = posting.titleWords;
  const company = posting.companyLower;
  const companyWords = posting.companyWords;
  const phrase = parsedQuery.roleTokens.join(" ");

  const matchesDirect = (hay, words, needle) =>
    needle.length <= 3 ? hasTerm(hay, words, needle) : hay.includes(needle);

  // 1. Direct exact phrase or all-tokens match (handles company names and exact titles).
  if (phrase.length >= 2 && matchesDirect(title, titleWords, phrase)) {
    bestScore = Math.max(bestScore, 130);
  } else if (phrase.length >= 2 && matchesDirect(company, companyWords, phrase)) {
    bestScore = Math.max(bestScore, 115);
  } else {
    let directHits = 0;
    let fuzzyHits = 0;
    for (const tok of parsedQuery.roleTokens) {
      if (
        matchesDirect(title, titleWords, tok) ||
        matchesDirect(company, companyWords, tok) ||
        (tok.length > 3 && posting.locationLower.includes(tok))
      ) {
        directHits++;
      } else if (fuzzyMatchWord(tok, titleWords) || fuzzyMatchWord(tok, companyWords)) {
        fuzzyHits++;
      }
    }
    if (directHits === parsedQuery.roleTokens.length) {
      bestScore = Math.max(bestScore, 110);
    } else if (directHits + fuzzyHits === parsedQuery.roleTokens.length) {
      bestScore = Math.max(bestScore, 95);
    }
  }

  // 2. Role-cluster expansion (returns similar roles ranked by closeness).
  if (parsedQuery.clusters.length > 0) {
    for (const cluster of parsedQuery.clusters) {
      let clusterScore = 0;
      if (cluster.exactTerms.some((t) => hasTerm(title, titleWords, t))) {
        clusterScore = 100;
      } else if (cluster.closeTerms.some((t) => hasTerm(title, titleWords, t))) {
        clusterScore = 76;
      } else if (posting.category === cluster.category) {
        clusterScore = 60;
      } else if (cluster.relatedTerms.some((t) => hasTerm(title, titleWords, t))) {
        clusterScore = 44;
      }
      if (clusterScore > 0) {
        // Specificity bonus when non-filler query tokens appear directly in the title.
        let tokenBonus = 0;
        for (const tok of parsedQuery.roleTokens) {
          if (hasTerm(title, titleWords, tok)) tokenBonus += 15;
        }
        bestScore = Math.max(bestScore, clusterScore + Math.min(30, tokenBonus));
      }
    }
  }

  if (bestScore <= 0) return 0;
  return bestScore + locationBoost;
}

export function preparePosting(row) {
  const tags = row && typeof row.tags === "object" && row.tags ? row.tags : {};
  const isPending = row.tag_status === "pending";
  const tagTerm = normalizeTerm(tags.term?.v);
  const guessTerm = normalizeTerm(row.term_guess);
  const effectiveTerm = tagTerm || guessTerm;

  const citV = tags.citizenship?.v;
  const citRequired = citV === "required";
  const usPersonsOnly = citV === "us_person";
  const exportCheck = citV === "export_check";
  const citUnverified = isPending || !citV || citV === "unknown";

  const sponV = tags.sponsorship?.v;
  const noSponsorship = sponV === "not_offered";
  const optCptOnly = sponV === "opt_cpt";
  const sponUnverified = isPending || !sponV || sponV === "unknown";

  let classYears = null;
  if (!isPending && Array.isArray(tags.class_years?.v) && tags.class_years.v.length > 0) {
    const parsed = tags.class_years.v.map(Number).filter(Number.isFinite);
    if (parsed.length > 0) classYears = parsed;
  }

  let degrees = null;
  if (!isPending && Array.isArray(tags.degree?.v) && tags.degree.v.length > 0) {
    const parsed = tags.degree.v
      .map((d) => String(d).trim().toLowerCase())
      .filter(Boolean);
    if (parsed.length > 0) degrees = parsed;
  }

  const rawWorkMode = typeof tags.work_mode?.v === "string" ? tags.work_mode.v.trim().toLowerCase() : "";
  const titleLower = String(row.title || "").toLowerCase();
  const companyLower = String(row.company || "").toLowerCase();
  const locationLower = String(row.location || "").toLowerCase();
  let workMode = Object.hasOwn(WORK_MODE_LABELS, rawWorkMode) ? rawWorkMode : "";
  if (!workMode) {
    if (/\bremote\b/.test(locationLower) || /\(\s*remote\s*\)|\bremote\b/.test(titleLower)) {
      workMode = "remote";
    } else if (/\bhybrid\b/.test(locationLower)) {
      workMode = "hybrid";
    } else if (/\bon[- ]?site\b/.test(locationLower)) {
      workMode = "onsite";
    }
  }

  const states = Array.isArray(row.states)
    ? row.states.filter((s) => typeof s === "string" && Object.hasOwn(US_STATES, s)).sort()
    : extractStatesFromLocationText(row.location || "");

  const category =
    typeof row.category === "string" && row.category.trim()
      ? row.category.trim()
      : LEGACY_FAMILY_TO_CATEGORY[row.role_family] || String(row.role_family || "");

  const firstSeenMs = Date.parse(row.first_seen_at);
  const publishedMs = typeof row.ats_published_at === "string" ? Date.parse(row.ats_published_at) : NaN;
  const firstSeenExact = row.first_seen_exact === true;
  const sortMs = getEffectiveDateMs(row);

  return {
    id: String(row.id || ""),
    raw: row,
    searchText: `${companyLower} ${titleLower} ${locationLower}`,
    titleLower,
    companyLower,
    locationLower,
    titleWords: tokenizeWords(titleLower),
    companyWords: tokenizeWords(companyLower),
    roleFamily: String(row.role_family || category || ""),
    category,
    states,
    workMode,
    ats: String(row.ats || ""),
    term: effectiveTerm,
    isUs: "us_flag" in row ? isUsFlag(row.us_flag) : true,
    firstSeenMs: Number.isFinite(firstSeenMs) ? firstSeenMs : -Infinity,
    firstSeenExact,
    publishedMs: Number.isFinite(publishedMs) ? publishedMs : -Infinity,
    sortMs,
    isPending,
    citRequired,
    usPersonsOnly,
    exportCheck,
    citUnverified,
    noSponsorship,
    optCptOnly,
    sponUnverified,
    classYears,
    degrees,
  };
}

export function preparePostings(rawPostings) {
  if (!Array.isArray(rawPostings)) return [];
  const prepared = new Array(rawPostings.length);
  for (let i = 0; i < rawPostings.length; i++) {
    prepared[i] = preparePosting(rawPostings[i]);
  }
  prepared.sort((a, b) => {
    if (a.sortMs !== b.sortMs) {
      if (a.sortMs === -Infinity) return 1;
      if (b.sortMs === -Infinity) return -1;
      return b.sortMs - a.sortMs;
    }
    if (a.id < b.id) return -1;
    if (a.id > b.id) return 1;
    return 0;
  });
  return prepared;
}

export function extractFilterOptions(preparedPostings) {
  const roleSet = new Set();
  const categorySet = new Set();
  const stateSet = new Set();
  const termSet = new Set();
  const atsSet = new Set();
  const yearSet = new Set();
  const degreeSet = new Set(["bachelors", "masters", "phd"]);

  for (let i = 0; i < preparedPostings.length; i++) {
    const p = preparedPostings[i];
    if (p.roleFamily) roleSet.add(p.roleFamily);
    if (p.category) categorySet.add(p.category);
    for (let s = 0; s < p.states.length; s++) stateSet.add(p.states[s]);
    if (p.term) termSet.add(p.term);
    if (p.ats) atsSet.add(p.ats);
    if (p.classYears) {
      for (let j = 0; j < p.classYears.length; j++) yearSet.add(p.classYears[j]);
    }
    if (p.degrees) {
      for (let j = 0; j < p.degrees.length; j++) degreeSet.add(p.degrees[j]);
    }
  }

  return {
    roles: Array.from(roleSet).sort((a, b) => a.localeCompare(b)),
    categories: CATEGORIES.filter((c) => categorySet.has(c)),
    states: Array.from(stateSet).sort((a, b) => a.localeCompare(b)),
    terms: Array.from(termSet).sort((a, b) => a.localeCompare(b)),
    atsList: Array.from(atsSet).sort((a, b) => a.localeCompare(b)),
    classYears: Array.from(yearSet).sort((a, b) => a - b),
    degrees: Array.from(degreeSet),
  };
}

export function getUnverifiedReasons(prepared, filters = {}, profile = {}) {
  const reasons = [];
  if (filters.hideCitizenOnly && prepared.citUnverified) {
    reasons.push("citizenship");
  }
  if (filters.hideNoSponsorship && prepared.sponUnverified) {
    reasons.push("sponsorship");
  }
  if ((filters.classYear || profile.gradYear) && prepared.classYears === null) {
    reasons.push("class year");
  }
  if ((filters.degree || profile.degree) && prepared.degrees === null) {
    reasons.push("degree");
  }
  if (profile.major) reasons.push("major");
  return reasons;
}

function classYearConflict(posting, year) {
  return Number.isFinite(year) && posting.classYears !== null && !posting.classYears.includes(year);
}

export function getPostingEligibility(posting, profile = {}, filters = DEFAULT_FILTERS) {
  const { visa, gradYear, degree: profileDegree } = profile;
  const tags = posting.raw.tags || {};
  const studentVisa = visa === "sponsorship" || visa === "opt-cpt";
  const answer = (tone, label, tag) => ({
    tone, label, quote: typeof tag?.ev === "string" ? tag.ev : "",
  });
  const conflict = (label, tag, reason) => ({ ...answer("excluded", label, tag), reason });

  if ((visa === "sponsorship" || filters.hideNoSponsorship) && posting.noSponsorship) {
    return conflict(NO_SPONSORSHIP, tags.sponsorship, "no visa sponsorship");
  }
  if ((studentVisa || filters.hideCitizenOnly) && posting.citRequired) {
    return conflict("US citizen required", tags.citizenship, "needs US citizenship");
  }
  if (studentVisa && posting.usPersonsOnly) {
    return conflict(US_PERSONS_ONLY, tags.citizenship, "US citizens and green card holders only");
  }
  if (classYearConflict(posting, Number(gradYear || NaN)) || classYearConflict(posting, Number(filters.classYear || NaN))) {
    return conflict("Graduation year outside range", tags.class_years, "wrong grad year");
  }
  const activeDegree = filters.degree || profileDegree || "";
  if (activeDegree && posting.degrees !== null && !posting.degrees.includes(activeDegree)) {
    const graduateOnly = posting.degrees.every((degree) => degree === "masters" || degree === "phd");
    const reason = graduateOnly ? "graduate students only" : "different degree required";
    return conflict("Degree requirement differs", tags.degree, reason);
  }
  if (!visa) return null;
  if (posting.citRequired) {
    return answer("warn", "US citizen required", tags.citizenship);
  }
  if (posting.exportCheck && visa !== "citizen-permanent") {
    return answer("warn", EXPORT_CHECK, tags.citizenship);
  }
  if (posting.sponUnverified) {
    const label = posting.isPending ? "Visa eligibility unverified" : "Posting does not mention visa";
    return answer("warn", label);
  }
  if (posting.noSponsorship && visa !== "citizen-permanent") {
    return answer("warn", NO_SPONSORSHIP, tags.sponsorship);
  }
  if (posting.optCptOnly && visa !== "citizen-permanent") {
    const label = visa === "opt-cpt" ? "OPT/CPT accepted" : "OPT/CPT only: sponsorship not stated";
    return answer(visa === "opt-cpt" ? "ok" : "warn", label, tags.sponsorship);
  }
  if (visa === "opt-cpt") {
    return answer("warn", "Check OPT/CPT eligibility", tags.sponsorship);
  }
  return answer("ok", "You can apply", tags.sponsorship);
}

export function splitBoardPostings(postings, tracker, status, profile, filters = DEFAULT_FILTERS) {
  const visible = [];
  const excluded = [];
  for (const posting of postings) {
    if (status && tracker[posting.id]?.status !== status) continue;
    const eligibility = getPostingEligibility(posting, profile, filters);
    (eligibility?.tone === "excluded" ? excluded : visible).push({ posting, eligibility });
  }
  return { visible, excluded };
}

function normalizeListingField(value) {
  return String(value || "").trim().replace(/\s+/g, " ").toLowerCase();
}

/**
 * Collapse board items whose company, title, and location are identical
 * apart from letter case and repeated whitespace. The first item in each
 * group stays as the representative row, group order follows first
 * appearance, and every original item is kept in `listings` so callers can
 * still reach each original link. Items missing any of the three fields are
 * never grouped, since there is not enough detail to call them identical.
 */
export function groupIdenticalListings(items) {
  if (!Array.isArray(items)) return [];
  const groups = [];
  const byKey = new Map();
  for (const item of items) {
    const posting = item?.posting ?? item;
    if (!posting || typeof posting !== "object") continue;
    const row = posting.raw ?? posting;
    const parts = [row.company, row.title, row.location].map(normalizeListingField);
    const key = parts.every(Boolean) ? JSON.stringify(parts) : null;
    const existing = key ? byKey.get(key) : null;
    if (existing) {
      existing.listings.push(item);
      existing.count = existing.listings.length;
      continue;
    }
    const base = item?.posting ? item : { posting };
    const group = { ...base, listings: [item], count: 1 };
    groups.push(group);
    if (key) byKey.set(key, group);
  }
  return groups;
}

export function summarizeExclusions(excluded) {
  const counts = new Map();
  for (const { eligibility: { reason } } of excluded) {
    counts.set(reason, (counts.get(reason) || 0) + 1);
  }
  let mainReason = "";
  let most = 0;
  for (const [reason, count] of counts) {
    if (count > most) {
      most = count;
      mainReason = reason;
    }
  }
  return mainReason;
}

export function selectHighlights(visible, selectedFamilies, limit) {
  const families = new Set(selectedFamilies.length ? selectedFamilies : ["CS", "Data", "AI/ML", "Software"]);
  const us = [];
  const fallback = [];
  for (const item of visible) {
    if (!families.has(item.posting.roleFamily) && !families.has(item.posting.category)) continue;
    if (item.posting.isUs) {
      us.push(item);
      if (us.length === limit) return us;
    } else if (fallback.length < limit) {
      fallback.push(item);
    }
  }
  return us.concat(fallback.slice(0, limit - us.length));
}

export function hasActiveEligibilityFilters(filters) {
  return Boolean(
    filters.hideCitizenOnly ||
    filters.hideNoSponsorship ||
    filters.classYear ||
    filters.degree
  );
}

export function filterPostings(preparedPostings, filters, options = {}) {
  const {
    nowMs = Date.now(),
    lastVisitMs = null,
    hiddenIds = null,
    appliedIds = null,
    includeHidden = false,
    profile = null,
  } = options;

  const parsedQuery = parseSearchQuery(filters.q || "");
  const hasQuery = Boolean(parsedQuery.raw);

  const roles = Array.isArray(filters.roles) && filters.roles.length > 0 ? filters.roles : null;
  const roleSet = roles ? new Set(roles) : null;

  const explicitCats = Array.isArray(filters.categories) && filters.categories.length > 0 ? filters.categories : null;
  const prefCats =
    !explicitCats && !hasQuery && Array.isArray(profile?.categories) && profile.categories.length > 0
      ? profile.categories
      : null;
  const catSet = explicitCats ? new Set(explicitCats) : prefCats ? new Set(prefCats) : null;

  const term = filters.term ? normalizeTerm(filters.term) : "";
  const usOnly = Boolean(filters.usOnly);
  const ats = filters.ats ? String(filters.ats) : "";

  const explicitState = filters.state ? String(filters.state).toUpperCase() : "";
  const prefStates =
    !explicitState && !parsedQuery.locationState && profile?.where === "states" && Array.isArray(profile?.states) && profile.states.length > 0
      ? new Set(profile.states)
      : null;

  const explicitWorkMode = filters.workMode ? String(filters.workMode).toLowerCase() : "";
  const effectiveWorkMode =
    explicitWorkMode || (!parsedQuery.locationState && profile?.where === "remote" ? "remote" : "");

  const hideCitizenOnly = Boolean(filters.hideCitizenOnly);
  const hideNoSponsorship = Boolean(filters.hideNoSponsorship);
  const classYearNum = filters.classYear ? Number(filters.classYear) : NaN;
  const degree = filters.degree ? String(filters.degree).trim().toLowerCase() : "";

  const new24h = Boolean(filters.new24h);
  const cutoff24h = nowMs - MS_PER_DAY;
  const thisWeek = Boolean(filters.thisWeek);
  const checkSinceVisit = Boolean(filters.sinceLastVisit) && Number.isFinite(lastVisitMs);

  // Cutoff logic: default 45 days; includeOlder extends to 120 days; explicit postedWithin overrides.
  let maxAgeDays = filters.includeOlder ? FRESHNESS_OLDER_DAYS : FRESHNESS_DEFAULT_DAYS;
  if (filters.postedWithin && POSTED_WITHIN_OPTIONS.has(String(filters.postedWithin))) {
    maxAgeDays = Number(filters.postedWithin);
  }
  if (thisWeek) {
    maxAgeDays = Math.min(maxAgeDays, 7);
  }
  const cutoffMs = nowMs - maxAgeDays * MS_PER_DAY;

  const checkHidden = !includeHidden && hiddenIds && hiddenIds.size > 0;
  const checkApplied = Boolean(filters.hideApplied) && appliedIds && appliedIds.size > 0;

  const scored = [];
  const len = preparedPostings.length;

  for (let i = 0; i < len; i++) {
    const p = preparedPostings[i];

    if (checkHidden && hiddenIds.has(p.id)) continue;
    if (checkApplied && appliedIds.has(p.id)) continue;

    if (!new24h && !checkSinceVisit && p.sortMs !== -Infinity && p.sortMs < cutoffMs) continue;
    if (usOnly && !p.isUs) continue;
    if (ats && p.ats !== ats) continue;
    if (roleSet && !roleSet.has(p.roleFamily)) continue;
    if (catSet && !catSet.has(p.category)) continue;
    if (term && p.term !== term) continue;

    if (explicitState && !p.states.includes(explicitState)) continue;
    if (prefStates && !p.states.some((st) => prefStates.has(st))) continue;
    if (effectiveWorkMode && p.workMode !== effectiveWorkMode) continue;

    if (hideCitizenOnly && p.citRequired) continue;
    if (hideNoSponsorship && p.noSponsorship) continue;

    if (classYearConflict(p, classYearNum)) continue;
    if (degree && p.degrees !== null && !p.degrees.includes(degree)) continue;

    if (new24h && p.sortMs < cutoff24h && !(p.firstSeenExact && p.firstSeenMs >= cutoff24h)) continue;
    if (checkSinceVisit && p.firstSeenMs <= lastVisitMs) continue;

    if (hasQuery) {
      const score = scoreSearchMatch(p, parsedQuery);
      if (score <= 0) continue;
      scored.push({ posting: p, score });
    } else {
      scored.push({ posting: p, score: 0 });
    }
  }

  const sortMode = filters.sort === "best" || (hasQuery && filters.sort !== "newest") ? "best" : "newest";
  if (sortMode === "best" && hasQuery) {
    scored.sort((a, b) => {
      if (a.score !== b.score) return b.score - a.score;
      if (a.posting.sortMs !== b.posting.sortMs) {
        if (a.posting.sortMs === -Infinity) return 1;
        if (b.posting.sortMs === -Infinity) return -1;
        return b.posting.sortMs - a.posting.sortMs;
      }
      return a.posting.id.localeCompare(b.posting.id);
    });
  } else if (sortMode === "best" && profile) {
    const prefCatSet = new Set(profile.categories || []);
    const prefStateSet = new Set(profile.states || []);
    scored.sort((a, b) => {
      const sa =
        (prefCatSet.has(a.posting.category) ? 2 : 0) +
        (a.posting.states.some((st) => prefStateSet.has(st)) ? 1 : 0);
      const sb =
        (prefCatSet.has(b.posting.category) ? 2 : 0) +
        (b.posting.states.some((st) => prefStateSet.has(st)) ? 1 : 0);
      if (sa !== sb) return sb - sa;
      if (a.posting.sortMs !== b.posting.sortMs) {
        if (a.posting.sortMs === -Infinity) return 1;
        if (b.posting.sortMs === -Infinity) return -1;
        return b.posting.sortMs - a.posting.sortMs;
      }
      return a.posting.id.localeCompare(b.posting.id);
    });
  }

  const result = new Array(scored.length);
  for (let i = 0; i < scored.length; i++) result[i] = scored[i].posting;
  return result;
}

export function filtersToSearchParams(filters, view = "feed") {
  const params = new URLSearchParams();
  if (view === "mylist") params.set("view", "mylist");
  if (filters.q && filters.q.trim()) params.set("q", filters.q.trim());
  if (Array.isArray(filters.categories) && filters.categories.length > 0) {
    for (const c of Array.from(new Set(filters.categories.filter(Boolean))).sort()) {
      params.append("cat", c);
    }
  }
  if (Array.isArray(filters.roles) && filters.roles.length > 0) {
    for (const r of Array.from(new Set(filters.roles.filter(Boolean))).sort()) {
      params.append("role", r);
    }
  }
  if (filters.term) params.set("term", normalizeTerm(filters.term));
  if (filters.state) params.set("state", String(filters.state).toUpperCase());
  if (filters.workMode) params.set("mode", String(filters.workMode).toLowerCase());
  if (filters.postedWithin) params.set("days", String(filters.postedWithin));
  if (filters.thisWeek) params.set("week", "1");
  if (filters.hideApplied) params.set("hide_applied", "1");
  if (filters.sort && filters.sort !== "newest") params.set("sort", filters.sort);
  if (filters.usOnly) params.set("us", "1");
  if (filters.ats) params.set("ats", filters.ats);
  if (filters.hideCitizenOnly) params.set("no_cit", "1");
  if (filters.hideNoSponsorship) params.set("no_spon", "1");
  if (filters.classYear) params.set("year", String(filters.classYear));
  if (filters.degree) params.set("deg", String(filters.degree).toLowerCase());
  if (filters.new24h) params.set("new24h", "1");
  if (filters.sinceLastVisit) params.set("since_visit", "1");
  if (filters.includeOlder) params.set("older", "1");
  return params;
}

export function searchParamsToState(searchInput) {
  const params =
    searchInput instanceof URLSearchParams
      ? searchInput
      : new URLSearchParams(typeof searchInput === "string" ? searchInput : "");

  const filters = cloneDefaultFilters();
  filters.q = (params.get("q") || "").trim();
  filters.categories = allowedValues(
    params.getAll("cat").map((c) => c.trim()),
    CATEGORIES
  );
  const roles = params.getAll("role").map((r) => r.trim()).filter(Boolean);
  filters.roles = Array.from(new Set(roles));
  filters.term = normalizeTerm(params.get("term") || "");

  const rawState = (params.get("state") || "").trim().toUpperCase();
  filters.state = Object.hasOwn(US_STATES, rawState) ? rawState : "";

  const rawMode = (params.get("mode") || "").trim().toLowerCase();
  filters.workMode = Object.hasOwn(WORK_MODE_LABELS, rawMode) ? rawMode : "";

  const rawDays = (params.get("days") || "").trim();
  filters.postedWithin = POSTED_WITHIN_OPTIONS.has(rawDays) ? rawDays : "";

  filters.thisWeek = params.get("week") === "1";
  filters.hideApplied = params.get("hide_applied") === "1";
  filters.sort = params.get("sort") === "best" ? "best" : "newest";

  filters.usOnly = params.get("us") === "1";
  filters.ats = (params.get("ats") || "").trim();
  filters.hideCitizenOnly = params.get("no_cit") === "1";
  filters.hideNoSponsorship = params.get("no_spon") === "1";

  const rawYear = (params.get("year") || "").trim();
  filters.classYear = /^\d{4}$/.test(rawYear) ? rawYear : "";

  const rawDeg = (params.get("deg") || "").trim().toLowerCase();
  filters.degree = rawDeg && /^[a-z0-9_-]{1,32}$/.test(rawDeg) ? rawDeg : "";

  filters.new24h = params.get("new24h") === "1";
  filters.sinceLastVisit = params.get("since_visit") === "1";
  filters.includeOlder = params.get("older") === "1";

  const view = params.get("view") === "mylist" ? "mylist" : "feed";
  return { filters, view };
}

export function countActiveFilters(filters) {
  let count = 0;
  if (filters.q && filters.q.trim()) count++;
  if (Array.isArray(filters.categories) && filters.categories.length > 0) count++;
  if (Array.isArray(filters.roles) && filters.roles.length > 0) count++;
  if (filters.term) count++;
  if (filters.state) count++;
  if (filters.workMode) count++;
  if (filters.postedWithin) count++;
  if (filters.thisWeek) count++;
  if (filters.hideApplied) count++;
  if (filters.usOnly) count++;
  if (filters.ats) count++;
  if (filters.hideCitizenOnly) count++;
  if (filters.hideNoSponsorship) count++;
  if (filters.classYear) count++;
  if (filters.degree) count++;
  if (filters.new24h) count++;
  if (filters.sinceLastVisit) count++;
  if (filters.includeOlder) count++;
  return count;
}

export function countSheetFilters(filters) {
  let count = 0;
  if (Array.isArray(filters.categories) && filters.categories.length > 0) count++;
  if (filters.term) count++;
  if (filters.state) count++;
  if (filters.workMode && filters.workMode !== "remote") count++;
  if (filters.postedWithin) count++;
  return count;
}

export function snapshotPosting(row) {
  const snap = {};
  for (const key of SNAPSHOT_FIELDS) {
    if (key === "tags") {
      snap.tags = row && typeof row.tags === "object" && row.tags ? structuredCloneSafe(row.tags) : {};
    } else if (key === "states") {
      snap.states = Array.isArray(row?.states) ? [...row.states] : [];
    } else if (key === "first_seen_exact") {
      snap.first_seen_exact = Boolean(row && row.first_seen_exact === true);
    } else if (row && key in row) {
      snap[key] = row[key];
    } else {
      snap[key] = key === "ats_published_at" || key === "term_guess" ? null : "";
    }
  }
  return snap;
}

function structuredCloneSafe(obj) {
  try {
    return JSON.parse(JSON.stringify(obj));
  } catch {
    return {};
  }
}

function normalizeTrackerEntry(id, entry) {
  if (!entry || typeof entry !== "object") return null;
  const status = entry.status;
  if (status !== "saved" && status !== "applied" && status !== "hidden") return null;
  const snapshot = entry.snapshot && typeof entry.snapshot === "object"
    ? snapshotPosting({ ...entry.snapshot, id: entry.snapshot.id || id })
    : snapshotPosting({ id });
  if (!snapshot.id) return null;
  const appliedAt =
    status === "applied" && typeof entry.appliedAt === "string" && /^\d{4}-\d{2}-\d{2}$/.test(entry.appliedAt)
      ? entry.appliedAt
      : status === "applied"
        ? todayIsoDate()
        : null;
  const updatedAt =
    typeof entry.updatedAt === "string" && Number.isFinite(Date.parse(entry.updatedAt))
      ? entry.updatedAt
      : new Date().toISOString();
  return {
    status,
    updatedAt,
    appliedAt,
    snapshot,
  };
}

export function createTrackerStore(storage) {
  function load() {
    if (!storage) return { entries: {}, storageOk: false };
    try {
      const raw = storage.getItem(TRACKER_STORAGE_KEY);
      if (!raw) return { entries: {}, storageOk: true };
      const parsed = JSON.parse(raw);
      const rawEntries = parsed && typeof parsed === "object" && parsed.entries && typeof parsed.entries === "object"
        ? parsed.entries
        : parsed && typeof parsed === "object"
          ? parsed
          : {};
      const entries = {};
      for (const [id, entry] of Object.entries(rawEntries)) {
        const norm = normalizeTrackerEntry(id, entry);
        if (norm) entries[id] = norm;
      }
      return { entries, storageOk: true };
    } catch {
      return { entries: {}, storageOk: false };
    }
  }

  function save(entries) {
    if (!storage) return { ok: false };
    try {
      const payload = {
        version: 1,
        entries: entries || {},
      };
      storage.setItem(TRACKER_STORAGE_KEY, JSON.stringify(payload));
      return { ok: true };
    } catch {
      return { ok: false };
    }
  }

  return { load, save };
}

export function readAndBumpLastVisit(storage, nowMs = Date.now()) {
  if (!storage) return { previousVisitMs: null, storageOk: false };
  let previousVisitMs = null;
  let storageOk = true;
  try {
    const raw = storage.getItem(LAST_VISIT_STORAGE_KEY);
    if (raw) {
      const parsed = Date.parse(raw);
      if (Number.isFinite(parsed)) previousVisitMs = parsed;
    }
  } catch {
    storageOk = false;
  }
  try {
    storage.setItem(LAST_VISIT_STORAGE_KEY, new Date(nowMs).toISOString());
  } catch {
    storageOk = false;
  }
  return { previousVisitMs, storageOk };
}

export function markPostingStatus(entries, row, status, options = {}) {
  const { nowMs = Date.now(), appliedAt = null } = options;
  const next = { ...entries };
  const id = String(row.id);
  if (!status) {
    delete next[id];
    return next;
  }
  const existing = next[id];
  const resolvedAppliedAt =
    status === "applied"
      ? appliedAt && /^\d{4}-\d{2}-\d{2}$/.test(appliedAt)
        ? appliedAt
        : existing?.appliedAt || todayIsoDate(nowMs)
      : null;
  next[id] = {
    status,
    updatedAt: new Date(nowMs).toISOString(),
    appliedAt: resolvedAppliedAt,
    snapshot: snapshotPosting(row),
  };
  return next;
}

export function updateEntryAppliedDate(entries, id, appliedAt, nowMs = Date.now()) {
  const existing = entries[id];
  if (!existing || existing.status !== "applied") return entries;
  if (typeof appliedAt !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(appliedAt)) return entries;
  return {
    ...entries,
    [id]: {
      ...existing,
      appliedAt,
      updatedAt: new Date(nowMs).toISOString(),
    },
  };
}

export function getHiddenIds(entries) {
  const set = new Set();
  for (const [id, entry] of Object.entries(entries || {})) {
    if (entry && entry.status === "hidden") set.add(id);
  }
  return set;
}

export function getAppliedIds(entries) {
  const set = new Set();
  for (const [id, entry] of Object.entries(entries || {})) {
    if (entry && entry.status === "applied") set.add(id);
  }
  return set;
}

export function getTrackerCounts(entries) {
  let saved = 0;
  let applied = 0;
  let hidden = 0;
  for (const entry of Object.values(entries || {})) {
    if (!entry) continue;
    if (entry.status === "saved") saved++;
    else if (entry.status === "applied") applied++;
    else if (entry.status === "hidden") hidden++;
  }
  return { saved, applied, hidden, myList: saved + applied };
}

export function getMyListItems(entries, liveById, tab = "active") {
  const items = [];
  for (const [id, entry] of Object.entries(entries || {})) {
    if (!entry) continue;
    if (tab === "active" && entry.status !== "saved" && entry.status !== "applied") continue;
    if (tab === "saved" && entry.status !== "saved") continue;
    if (tab === "applied" && entry.status !== "applied") continue;
    if (tab === "hidden" && entry.status !== "hidden") continue;
    const live = liveById instanceof Map ? liveById.get(id) : null;
    const row = live ? live.raw : entry.snapshot || { id };
    items.push({
      id,
      entry,
      row,
      closed: !live,
    });
  }
  items.sort((a, b) => {
    const aMs = Date.parse(a.entry.updatedAt || "") || 0;
    const bMs = Date.parse(b.entry.updatedAt || "") || 0;
    if (aMs !== bMs) return bMs - aMs;
    return a.id.localeCompare(b.id);
  });
  return items;
}

export function exportTrackerJson(entries, exportedAt = new Date().toISOString()) {
  return JSON.stringify(
    {
      version: 1,
      exported_at: exportedAt,
      entries: entries || {},
    },
    null,
    2
  );
}

export function parseTrackerImportJson(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    return { ok: false, error: "Empty file." };
  }
  let parsed;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    return { ok: false, error: "File is not valid JSON." };
  }
  if (!parsed || typeof parsed !== "object" || !parsed.entries || typeof parsed.entries !== "object") {
    return { ok: false, error: "JSON must contain an 'entries' object." };
  }
  const entries = {};
  let count = 0;
  for (const [id, entry] of Object.entries(parsed.entries)) {
    const norm = normalizeTrackerEntry(id, entry);
    if (norm) {
      entries[id] = norm;
      count++;
    }
  }
  return { ok: true, entries, count };
}

export function mergeTrackerEntries(existing, incoming) {
  const next = { ...(existing || {}) };
  let added = 0;
  let updated = 0;
  for (const [id, entry] of Object.entries(incoming || {})) {
    const norm = normalizeTrackerEntry(id, entry);
    if (!norm) continue;
    if (next[id]) updated++;
    else added++;
    next[id] = norm;
  }
  return { entries: next, added, updated };
}

export function escapeCsvCell(value) {
  if (value === null || value === undefined) return "";
  let s = String(value);
  if (/^[=+\-@\t\r]/.test(s)) {
    s = "'" + s;
  }
  if (/[",\r\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export function exportMyListCsv(items) {
  const headers = [
    "status",
    "applied_at",
    "closed",
    "company",
    "title",
    "location",
    "category",
    "term",
    "url",
    "first_seen_at",
    "id",
  ];
  const lines = [headers.join(",")];
  for (const item of items || []) {
    const row = item.row || {};
    const entry = item.entry || {};
    const term = formatTerm(row.tags?.term?.v || row.term_guess || "");
    const cells = [
      entry.status || "",
      entry.appliedAt || "",
      item.closed ? "yes" : "no",
      row.company || "",
      row.title || "",
      row.location || "",
      row.category || row.role_family || "",
      term,
      row.url || "",
      row.first_seen_at || "",
      item.id || row.id || "",
    ];
    lines.push(cells.map(escapeCsvCell).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}
