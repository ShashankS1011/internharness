/**
 * InternHarness pure client-side logic (no DOM or global storage access).
 */

export const PAGE_SIZE = 100;
export const FRESHNESS_NEW_HOURS = 72;
export const FRESHNESS_DEFAULT_DAYS = 30;
export const FRESHNESS_OLDER_DAYS = 90;
export const TRACKER_STORAGE_KEY = "internharness:tracker:v1";
export const LAST_VISIT_STORAGE_KEY = "internharness:last_visit:v1";
export const PROFILE_STORAGE_KEY = "internharness:profile:v1";

const EASTERN_DATE = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", dateStyle: "short" });
const NO_SPONSORSHIP = "No visa sponsorship";

export const DEFAULT_FILTERS = Object.freeze({
  q: "",
  roles: Object.freeze([]),
  term: "",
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

const WORK_MODE_LABELS = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "Onsite",
};

const US_POSITIVE_FLAGS = new Set(["us", "mixed", "yes", "true", "us_only"]);

export function cloneDefaultFilters() {
  return {
    ...DEFAULT_FILTERS,
    roles: [],
  };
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
  if (cit && typeof cit === "object" && cit.v && cit.v !== "unknown") {
    chips.push({
      key: "citizenship",
      label: cit.v === "required" ? "US citizen required" : "Citizenship not required",
      valueText: String(cit.v),
      src: cit.src || "unknown",
      ev: typeof cit.ev === "string" ? cit.ev : "",
      tone: cit.v === "required" ? "warn" : "ok",
    });
  }

  const spon = tags.sponsorship;
  if (spon && typeof spon === "object" && spon.v && spon.v !== "unknown") {
    chips.push({
      key: "sponsorship",
      label: spon.v === "not_offered" ? NO_SPONSORSHIP : "Sponsorship offered",
      valueText: String(spon.v),
      src: spon.src || "unknown",
      ev: typeof spon.ev === "string" ? spon.ev : "",
      tone: spon.v === "not_offered" ? "warn" : "ok",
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
  // A board's date-only value is a calendar date without a time zone.
  const publishedToday = /^\d{4}-\d{2}-\d{2}$/.test(published)
    ? Number.isFinite(posting.publishedMs) &&
      EASTERN_DATE.format(posting.publishedMs + 12 * MS_PER_HOUR) === today
    : seenToday(posting.publishedMs);
  return publishedToday || (posting.firstSeenExact && seenToday(posting.firstSeenMs));
}

export function countNewToday(postings, nowMs = Date.now()) {
  const byFamily = new Map();
  let total = 0;
  for (const posting of postings) {
    if (!isNewToday(posting, nowMs)) continue;
    total++;
    byFamily.set(posting.roleFamily, (byFamily.get(posting.roleFamily) || 0) + 1);
  }
  return { total, byFamily };
}

export function preparePosting(row) {
  const tags = row && typeof row.tags === "object" && row.tags ? row.tags : {};
  const isPending = row.tag_status === "pending";
  const tagTerm = normalizeTerm(tags.term?.v);
  const guessTerm = normalizeTerm(row.term_guess);
  const effectiveTerm = tagTerm || guessTerm;

  const citV = tags.citizenship?.v;
  const citRequired = citV === "required";
  const citUnverified = isPending || !citV || citV === "unknown";

  const sponV = tags.sponsorship?.v;
  const noSponsorship = sponV === "not_offered";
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

  const firstSeenMs = Date.parse(row.first_seen_at);
  const publishedMs = typeof row.ats_published_at === "string" ? Date.parse(row.ats_published_at) : NaN;
  const firstSeenExact = row.first_seen_exact === true;
  const sortMs = getEffectiveDateMs(row);

  return {
    id: String(row.id || ""),
    raw: row,
    searchText: `${row.company || ""} ${row.title || ""} ${row.location || ""}`.toLowerCase(),
    roleFamily: String(row.role_family || ""),
    ats: String(row.ats || ""),
    term: effectiveTerm,
    isUs: isUsFlag(row.us_flag),
    firstSeenMs: Number.isFinite(firstSeenMs) ? firstSeenMs : -Infinity,
    firstSeenExact,
    publishedMs: Number.isFinite(publishedMs) ? publishedMs : -Infinity,
    sortMs,
    isPending,
    citRequired,
    citUnverified,
    noSponsorship,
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
  // Sort by ats_published_at (fallback first_seen_at when first_seen_exact, else last), newest first.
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
  const termSet = new Set();
  const atsSet = new Set();
  const yearSet = new Set();
  const degreeSet = new Set(["bachelors", "masters", "phd"]);

  for (let i = 0; i < preparedPostings.length; i++) {
    const p = preparedPostings[i];
    if (p.roleFamily) roleSet.add(p.roleFamily);
    if (p.term) termSet.add(p.term);
    if (p.ats) atsSet.add(p.ats);
    if (p.classYears) {
      for (let j = 0; j < p.classYears.length; j++) {
        yearSet.add(p.classYears[j]);
      }
    }
    if (p.degrees) {
      for (let j = 0; j < p.degrees.length; j++) {
        degreeSet.add(p.degrees[j]);
      }
    }
  }

  return {
    roles: Array.from(roleSet).sort((a, b) => a.localeCompare(b)),
    terms: Array.from(termSet).sort((a, b) => a.localeCompare(b)),
    atsList: Array.from(atsSet).sort((a, b) => a.localeCompare(b)),
    classYears: Array.from(yearSet).sort((a, b) => a - b),
    degrees: Array.from(degreeSet),
  };
}

export function getUnverifiedReasons(prepared, filters, profile = {}) {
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
  if (filters.degree && prepared.degrees === null) {
    reasons.push("degree");
  }
  if (profile.major) reasons.push("major");
  return reasons;
}

function classYearConflict(posting, year) {
  return Number.isFinite(year) && posting.classYears !== null && !posting.classYears.includes(year);
}

export function getPostingEligibility(posting, profile, filters = DEFAULT_FILTERS) {
  const { visa, gradYear } = profile;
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
  if (classYearConflict(posting, Number(gradYear || NaN)) || classYearConflict(posting, Number(filters.classYear || NaN))) {
    return conflict("Graduation year outside range", tags.class_years, "wrong grad year");
  }
  if (filters.degree && posting.degrees !== null && !posting.degrees.includes(filters.degree)) {
    const graduateOnly = posting.degrees.every((degree) => degree === "masters" || degree === "phd");
    const reason = graduateOnly ? "graduate students only" : "different degree required";
    return conflict("Degree requirement differs", tags.degree, reason);
  }
  if (!visa) return null;
  if (posting.citRequired) {
    return answer("warn", "US citizen required", tags.citizenship);
  }
  if (posting.sponUnverified) {
    const label = posting.isPending ? "Visa eligibility unverified" : "Posting does not mention visa";
    return answer("warn", label);
  }
  if (posting.noSponsorship && visa !== "citizen-permanent") {
    return answer("warn", NO_SPONSORSHIP, tags.sponsorship);
  }
  if (visa === "opt-cpt") {
    return answer("warn", "Check OPT/CPT eligibility", tags.sponsorship);
  }
  return answer("ok", "You can apply", tags.sponsorship);
}

export function splitBoardPostings(postings, tracker, status, profile, filters) {
  const visible = [];
  const excluded = [];
  for (const posting of postings) {
    if (status && tracker[posting.id]?.status !== status) continue;
    const eligibility = getPostingEligibility(posting, profile, filters);
    (eligibility?.tone === "excluded" ? excluded : visible).push({ posting, eligibility });
  }
  return { visible, excluded };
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
  const families = new Set(selectedFamilies.length ? selectedFamilies : ["CS", "Data", "AI/ML"]);
  const us = [];
  const fallback = [];
  for (const item of visible) {
    if (!families.has(item.posting.roleFamily)) continue;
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
    includeHidden = false,
  } = options;

  const qRaw = typeof filters.q === "string" ? filters.q.trim().toLowerCase() : "";
  const tokens = qRaw ? qRaw.split(/\s+/) : null;
  const tokenCount = tokens ? tokens.length : 0;

  const roles = Array.isArray(filters.roles) && filters.roles.length > 0 ? filters.roles : null;
  const roleSet = roles ? new Set(roles) : null;

  const term = filters.term ? normalizeTerm(filters.term) : "";
  const usOnly = Boolean(filters.usOnly);
  const ats = filters.ats ? String(filters.ats) : "";

  const hideCitizenOnly = Boolean(filters.hideCitizenOnly);
  const hideNoSponsorship = Boolean(filters.hideNoSponsorship);

  const classYearNum = filters.classYear ? Number(filters.classYear) : NaN;

  const degree = filters.degree ? String(filters.degree).trim().toLowerCase() : "";

  const new24h = Boolean(filters.new24h);
  const cutoff24h = nowMs - MS_PER_DAY;
  const includeOlder = Boolean(filters.includeOlder);
  const cutoff30d = nowMs - FRESHNESS_DEFAULT_DAYS * MS_PER_DAY;

  const checkSinceVisit = Boolean(filters.sinceLastVisit) && Number.isFinite(lastVisitMs);
  const checkHidden = !includeHidden && hiddenIds && hiddenIds.size > 0;

  const result = [];
  const len = preparedPostings.length;

  for (let i = 0; i < len; i++) {
    const p = preparedPostings[i];

    if (checkHidden && hiddenIds.has(p.id)) continue;
    if (!includeOlder && !new24h && !checkSinceVisit && p.sortMs !== -Infinity && p.sortMs < cutoff30d) continue;
    if (usOnly && !p.isUs) continue;
    if (ats && p.ats !== ats) continue;
    if (roleSet && !roleSet.has(p.roleFamily)) continue;
    if (term && p.term !== term) continue;

    if (hideCitizenOnly && p.citRequired) continue;
    if (hideNoSponsorship && p.noSponsorship) continue;

    if (classYearConflict(p, classYearNum)) continue;
    if (degree && p.degrees !== null && !p.degrees.includes(degree)) {
      continue;
    }

    if (new24h && p.sortMs < cutoff24h && !(p.firstSeenExact && p.firstSeenMs >= cutoff24h)) continue;
    if (checkSinceVisit && p.firstSeenMs <= lastVisitMs) continue;

    if (tokenCount > 0) {
      let matched = true;
      const hay = p.searchText;
      for (let t = 0; t < tokenCount; t++) {
        if (!hay.includes(tokens[t])) {
          matched = false;
          break;
        }
      }
      if (!matched) continue;
    }

    result.push(p);
  }

  return result;
}

export function filtersToSearchParams(filters, view = "feed") {
  const params = new URLSearchParams();
  if (view === "mylist") params.set("view", "mylist");
  if (filters.q && filters.q.trim()) params.set("q", filters.q.trim());
  if (Array.isArray(filters.roles) && filters.roles.length > 0) {
    const uniqueSorted = Array.from(new Set(filters.roles.filter(Boolean))).sort();
    for (const r of uniqueSorted) {
      params.append("role", r);
    }
  }
  if (filters.term) params.set("term", normalizeTerm(filters.term));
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
  const roles = params.getAll("role").map((r) => r.trim()).filter(Boolean);
  filters.roles = Array.from(new Set(roles));
  filters.term = normalizeTerm(params.get("term") || "");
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
  if (Array.isArray(filters.roles) && filters.roles.length > 0) count++;
  if (filters.term) count++;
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

export function snapshotPosting(row) {
  const snap = {};
  for (const key of SNAPSHOT_FIELDS) {
    if (key === "tags") {
      snap.tags = row && typeof row.tags === "object" && row.tags ? structuredCloneSafe(row.tags) : {};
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
    if (!storage || typeof storage.getItem !== "function") {
      return { entries: {}, storageOk: false };
    }
    try {
      const raw = storage.getItem(TRACKER_STORAGE_KEY);
      if (!raw) return { entries: {}, storageOk: true };
      const parsed = JSON.parse(raw);
      const source = parsed && typeof parsed === "object" && parsed.entries && typeof parsed.entries === "object"
        ? parsed.entries
        : parsed;
      const entries = {};
      if (source && typeof source === "object" && !Array.isArray(source)) {
        for (const [id, entry] of Object.entries(source)) {
          const clean = normalizeTrackerEntry(id, entry);
          if (clean) entries[clean.snapshot.id] = clean;
        }
      }
      return { entries, storageOk: true };
    } catch {
      return { entries: {}, storageOk: false };
    }
  }

  function save(entries) {
    if (!storage || typeof storage.setItem !== "function") {
      return { ok: false, error: "Storage unavailable" };
    }
    try {
      const payload = JSON.stringify({
        schema: "internharness-tracker-v1",
        entries,
      });
      storage.setItem(TRACKER_STORAGE_KEY, payload);
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : "Storage write failed" };
    }
  }

  return { load, save };
}

export function markPostingStatus(entries, posting, status, opts = {}) {
  const id = posting?.id;
  if (!id) return entries;
  const next = { ...entries };
  if (!status) {
    delete next[id];
    return next;
  }
  const nowMs = Number.isFinite(opts.nowMs) ? opts.nowMs : Date.now();
  const existing = entries[id];
  const appliedAt =
    status === "applied"
      ? (opts.appliedAt || (existing && existing.appliedAt) || todayIsoDate(nowMs))
      : null;

  next[id] = {
    status,
    updatedAt: new Date(nowMs).toISOString(),
    appliedAt,
    snapshot: snapshotPosting(posting),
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
  const hidden = new Set();
  if (!entries || typeof entries !== "object") return hidden;
  for (const [id, entry] of Object.entries(entries)) {
    if (entry && entry.status === "hidden") hidden.add(id);
  }
  return hidden;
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

    const livePrepared = liveById instanceof Map ? liveById.get(id) : null;
    const row = livePrepared ? livePrepared.raw : entry.snapshot;
    items.push({
      id,
      entry,
      row,
      closed: !livePrepared,
    });
  }

  items.sort((a, b) => {
    const aMs = Date.parse(a.entry.updatedAt) || 0;
    const bMs = Date.parse(b.entry.updatedAt) || 0;
    if (bMs !== aMs) return bMs - aMs;
    return a.id.localeCompare(b.id);
  });
  return items;
}

export function exportTrackerJson(entries, nowIso = new Date().toISOString()) {
  return JSON.stringify(
    {
      schema: "internharness-tracker-v1",
      exported_at: nowIso,
      entries,
    },
    null,
    2
  );
}

export function parseTrackerImportJson(jsonText) {
  if (typeof jsonText !== "string" || !jsonText.trim()) {
    return { ok: false, error: "File is empty." };
  }
  let parsed;
  try {
    parsed = JSON.parse(jsonText);
  } catch {
    return { ok: false, error: "Invalid JSON file." };
  }

  const normalized = {};
  if (Array.isArray(parsed)) {
    for (const item of parsed) {
      const id = item?.id || item?.snapshot?.id;
      const clean = normalizeTrackerEntry(id, item);
      if (clean) normalized[clean.snapshot.id] = clean;
    }
  } else if (parsed && typeof parsed === "object") {
    const rawMap = parsed.entries && typeof parsed.entries === "object" && !Array.isArray(parsed.entries)
      ? parsed.entries
      : parsed;
    for (const [id, item] of Object.entries(rawMap)) {
      if (id === "schema" || id === "exported_at") continue;
      const clean = normalizeTrackerEntry(id, item);
      if (clean) normalized[clean.snapshot.id] = clean;
    }
  } else {
    return { ok: false, error: "Unsupported JSON structure." };
  }

  const count = Object.keys(normalized).length;
  if (count === 0) {
    return { ok: false, error: "No valid tracker entries found in JSON." };
  }
  return { ok: true, entries: normalized, count };
}

export function mergeTrackerEntries(currentEntries, importedEntries) {
  const merged = { ...currentEntries };
  let added = 0;
  let updated = 0;
  for (const [id, entry] of Object.entries(importedEntries)) {
    if (id in merged) updated++;
    else added++;
    merged[id] = entry;
  }
  return { entries: merged, added, updated };
}

export function escapeCsvCell(value) {
  if (value === null || value === undefined) return "";
  let str = String(value);
  if (/^[=+\-@\t\r]/.test(str)) {
    str = `'${str}`;
  }
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function exportMyListCsv(myListItems) {
  const header = [
    "status",
    "applied_at",
    "closed",
    "company",
    "title",
    "location",
    "role_family",
    "term",
    "ats",
    "first_seen_at",
    "ats_published_at",
    "url",
    "id",
  ];
  const lines = [header.join(",")];
  for (const item of myListItems) {
    const r = item.row || {};
    const term = normalizeTerm(r.tags?.term?.v) || normalizeTerm(r.term_guess);
    const cols = [
      item.entry?.status || "",
      item.entry?.appliedAt || "",
      item.closed ? "yes" : "no",
      r.company || "",
      r.title || "",
      r.location || "",
      r.role_family || "",
      term,
      r.ats || "",
      r.first_seen_at || "",
      r.ats_published_at || "",
      safeHttpUrl(r.url) || "",
      r.id || item.id || "",
    ];
    lines.push(cols.map(escapeCsvCell).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}

export function readAndBumpLastVisit(storage, nowMs = Date.now()) {
  if (!storage || typeof storage.getItem !== "function" || typeof storage.setItem !== "function") {
    return { previousVisitMs: null, storageOk: false };
  }
  let previousVisitMs = null;
  let storageOk = true;
  try {
    const raw = storage.getItem(LAST_VISIT_STORAGE_KEY);
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed) && parsed > 0) {
        previousVisitMs = parsed;
      } else {
        const parsedIso = Date.parse(raw);
        if (Number.isFinite(parsedIso) && parsedIso > 0) previousVisitMs = parsedIso;
      }
    }
  } catch {
    storageOk = false;
  }
  try {
    storage.setItem(LAST_VISIT_STORAGE_KEY, String(nowMs));
  } catch {
    storageOk = false;
  }
  return { previousVisitMs, storageOk };
}
