import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  CATEGORIES,
  FRESHNESS_DEFAULT_DAYS,
  FRESHNESS_OLDER_DAYS,
  PREFERENCES_STORAGE_KEY,
  PROFILE_STORAGE_KEY,
  buildReportIssueUrl,
  formatPostedAge,
  getAppliedIds,
  hasSharedFilterParams,
  loadPreferences,
  parseSearchQuery,
  savePreferences,
  shouldShowOnboarding,
  summarizePreferences,
  cloneDefaultFilters,
  createTrackerStore,
  countNewToday,
  escapeCsvCell,
  exportMyListCsv,
  exportTrackerJson,
  extractFilterOptions,
  extractTagChips,
  filterPostings,
  filtersToSearchParams,
  formatShortDate,
  formatTimeAgo,
  getEffectiveDateMs,
  getFreshnessChip,
  getHiddenIds,
  getMyListItems,
  getPostingEligibility,
  getTrackerCounts,
  getUnverifiedReasons,
  groupIdenticalListings,
  isNewToday,
  markPostingStatus,
  mergeTrackerEntries,
  parseTrackerImportJson,
  preparePostings,
  readAndBumpLastVisit,
  safeHttpUrl,
  searchParamsToState,
  selectHighlights,
  splitBoardPostings,
  summarizeBoards,
  summarizeExclusions,
  updateEntryAppliedDate,
} from "./lib.js";

const NOW_ISO = "2026-12-16T08:40:00+00:00";
const NOW_MS = Date.parse(NOW_ISO);

function makeRow(overrides = {}) {
  return {
    id: "ashby:1",
    company: "Acme Robotics",
    title: "Software Engineering Intern",
    location: "San Francisco, CA",
    url: "https://jobs.ashbyhq.com/acme/1",
    ats: "ashby",
    first_seen_at: "2026-12-16T08:28:00+00:00",
    first_seen_exact: true,
    ats_published_at: "2026-12-15",
    term_guess: "summer_2027",
    role_family: "CS",
    us_flag: "US",
    tags: {},
    tag_status: "pending",
    ...overrides,
  };
}

function makeFakeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(k) {
      return map.has(k) ? map.get(k) : null;
    },
    setItem(k, v) {
      map.set(k, String(v));
    },
    removeItem(k) {
      map.delete(k);
    },
  };
}

function makeThrowingStorage() {
  return {
    getItem() {
      throw new Error("SecurityError: storage denied");
    },
    setItem() {
      throw new Error("QuotaExceededError");
    },
  };
}

describe("preparePostings and filtering", () => {
  const sampleRows = [
    makeRow({
      id: "ashby:old-cit",
      company: "DefenseCo",
      title: "Robotics Intern",
      location: "Los Angeles, CA",
      ats: "ashby",
      first_seen_at: "2026-12-10T10:00:00+00:00",
      first_seen_exact: true,
      ats_published_at: "2026-12-10",
      term_guess: null,
      role_family: "Other",
      us_flag: "US",
      tag_status: "rules",
      tags: {
        citizenship: { v: "required", src: "rules", ev: "US citizenship required" },
        sponsorship: { v: "not_offered", src: "rules", ev: "No visa sponsorship" },
        class_years: { v: [2027], src: "rules", ev: "Graduating in 2027" },
        degree: { v: ["bachelors"], src: "rules", ev: "Pursuing a BS" },
        term: { v: "summer_2027", src: "rules", ev: "Summer 2027" },
      },
    }),
    makeRow({
      id: "greenhouse:fresh-open",
      company: "Frontier Lab",
      title: "ML Research Intern",
      location: "New York, NY",
      ats: "greenhouse",
      first_seen_at: "2026-12-16T08:00:00+00:00",
      first_seen_exact: true,
      ats_published_at: "2026-12-16T08:00:00Z",
      term_guess: "summer_2027",
      role_family: "AI/ML",
      us_flag: "US",
      tag_status: "model",
      tags: {
        citizenship: { v: "not_required", src: "model", ev: "Open to all work-authorized candidates" },
        sponsorship: { v: "offered", src: "model", ev: "Visa sponsorship available" },
        class_years: { v: [2027, 2028], src: "model", ev: "2027 or 2028 grad" },
        degree: { v: ["masters", "phd"], src: "model", ev: "MS or PhD students" },
        term: { v: "fall_2027", src: "model", ev: "Fall 2027" },
        work_mode: { v: "hybrid", src: "model", ev: "Hybrid in NYC" },
      },
    }),
    makeRow({
      id: "lever:pending-eu",
      company: "EuroTech",
      title: "Backend Software Intern",
      location: "Berlin, Germany",
      ats: "lever",
      first_seen_at: "2026-12-16T07:00:00+00:00",
      first_seen_exact: true,
      ats_published_at: null,
      term_guess: "winter_2027",
      role_family: "CS",
      us_flag: "Non-US",
      tag_status: "pending",
      tags: {},
    }),
    makeRow({
      id: "ashby:mixed-unknown",
      company: "GlobalSoft",
      title: "Product Intern",
      location: "Berlin, New York, London",
      ats: "ashby",
      first_seen_at: "2026-12-14T12:00:00+00:00",
      first_seen_exact: false,
      ats_published_at: "2026-12-14",
      term_guess: "summer_2027",
      role_family: "Other",
      us_flag: "Mixed",
      tag_status: "rules",
      tags: {
        citizenship: { v: "unknown", src: "rules", ev: "" },
        class_years: { v: [], src: "rules", ev: "" },
      },
    }),
  ];

  const prepared = preparePostings(sampleRows);

  it("sorts newest ats_published_at first, falling back to exact first_seen_at, else last", () => {
    const withUndatedInexact = preparePostings([
      ...sampleRows,
      makeRow({
        id: "workday:undated-inexact",
        first_seen_at: "2026-12-16T08:35:00+00:00",
        first_seen_exact: false,
        ats_published_at: null,
      }),
    ]);
    assert.deepEqual(
      withUndatedInexact.map((p) => p.id),
      [
        "greenhouse:fresh-open",
        "lever:pending-eu",
        "ashby:mixed-unknown",
        "ashby:old-cit",
        "workday:undated-inexact",
      ]
    );
  });

  it("applies default 45-day cutoff and extends to 120 days with Show older roles", () => {
    assert.equal(FRESHNESS_DEFAULT_DAYS, 45);
    assert.equal(FRESHNESS_OLDER_DAYS, 120);
    const rows = [
      makeRow({ id: "recent-pub", ats_published_at: "2026-12-01", first_seen_exact: false }),
      makeRow({ id: "recent-exact", ats_published_at: null, first_seen_at: "2026-12-10T00:00:00Z", first_seen_exact: true }),
      makeRow({ id: "within-45d", ats_published_at: "2026-11-05", first_seen_exact: true }),
      makeRow({ id: "old-60d", ats_published_at: "2026-10-15", first_seen_exact: true }),
      makeRow({ id: "too-old-140d", ats_published_at: "2026-07-25", first_seen_exact: true }),
      makeRow({ id: "undated-inexact", ats_published_at: null, first_seen_at: "2026-12-16T08:00:00Z", first_seen_exact: false }),
    ];
    const prepped = preparePostings(rows);

    const defaultRes = filterPostings(prepped, cloneDefaultFilters(), { nowMs: NOW_MS });
    assert.deepEqual(defaultRes.map((p) => p.id), ["recent-exact", "recent-pub", "within-45d", "undated-inexact"]);

    const olderRes = filterPostings(prepped, { ...cloneDefaultFilters(), includeOlder: true }, { nowMs: NOW_MS });
    assert.deepEqual(olderRes.map((p) => p.id), [
      "recent-exact",
      "recent-pub",
      "within-45d",
      "old-60d",
      "undated-inexact",
    ]);
  });

  it("lets new24h and sinceLastVisit include newly discovered postings with older ats_published_at", () => {
    const newlySeenOldReq = makeRow({
      id: "workday:old-req-new-today",
      ats: "workday",
      ats_published_at: "2026-11-10",
      first_seen_at: "2026-12-16T08:30:00Z",
      first_seen_exact: true,
    });
    const prepped = preparePostings([newlySeenOldReq]);
    const res24h = filterPostings(prepped, { ...cloneDefaultFilters(), new24h: true }, { nowMs: NOW_MS });
    assert.deepEqual(res24h.map((p) => p.id), ["workday:old-req-new-today"]);

    const resVisit = filterPostings(
      prepped,
      { ...cloneDefaultFilters(), sinceLastVisit: true },
      { nowMs: NOW_MS, lastVisitMs: Date.parse("2026-12-16T08:00:00Z") }
    );
    assert.deepEqual(resVisit.map((p) => p.id), ["workday:old-req-new-today"]);
  });

  it("refines same-day YYYY-MM-DD ats_published_at with exact first_seen_at timestamp", () => {
    const ghEarly = makeRow({
      id: "greenhouse:early",
      ats: "greenhouse",
      ats_published_at: "2026-12-16T01:00:00Z",
      first_seen_at: "2026-12-16T01:05:00Z",
      first_seen_exact: true,
    });
    const wdLater = makeRow({
      id: "workday:later",
      ats: "workday",
      ats_published_at: "2026-12-16",
      first_seen_at: "2026-12-16T08:30:00Z",
      first_seen_exact: true,
    });
    const prepped = preparePostings([ghEarly, wdLater]);
    assert.deepEqual(prepped.map((p) => p.id), ["workday:later", "greenhouse:early"]);
  });

  it("computes freshness chips (<72h green New, >90d amber evergreen, neutral otherwise)", () => {
    const newPub = makeRow({ ats_published_at: "2026-12-15T12:00:00Z", first_seen_exact: false });
    assert.deepEqual(getFreshnessChip(newPub, NOW_MS), { kind: "new", label: "New", tone: "ok" });

    const newExact = makeRow({ ats_published_at: null, first_seen_at: "2026-12-14T12:00:00Z", first_seen_exact: true });
    assert.deepEqual(getFreshnessChip(newExact, NOW_MS), { kind: "new", label: "New", tone: "ok" });

    const midAge = makeRow({ ats_published_at: "2026-11-20", first_seen_exact: true });
    assert.equal(getFreshnessChip(midAge, NOW_MS), null);

    const evergreen = makeRow({ ats_published_at: "2026-08-01", first_seen_exact: true });
    assert.deepEqual(getFreshnessChip(evergreen, NOW_MS), {
      kind: "evergreen",
      label: "Older listing, may collect resumes year-round",
      tone: "amber",
    });

    const unknownAge = makeRow({ ats_published_at: null, first_seen_at: "2026-12-16T08:30:00Z", first_seen_exact: false });
    assert.equal(getEffectiveDateMs(unknownAge), -Infinity);
    assert.equal(getFreshnessChip(unknownAge, NOW_MS), null);
  });

  it("filters by text query across company, title, and location", () => {
    const f = { ...cloneDefaultFilters(), q: "new york ml" };
    const res = filterPostings(prepared, f, { nowMs: NOW_MS });
    assert.deepEqual(res.map((p) => p.id), ["greenhouse:fresh-open"]);
  });

  it("filters by multi-select role family and ATS", () => {
    const f = { ...cloneDefaultFilters(), roles: ["CS", "AI/ML"] };
    assert.deepEqual(
      filterPostings(prepared, f, { nowMs: NOW_MS }).map((p) => p.id),
      ["greenhouse:fresh-open", "lever:pending-eu"]
    );
    const fAts = { ...f, ats: "lever" };
    assert.deepEqual(
      filterPostings(prepared, fAts, { nowMs: NOW_MS }).map((p) => p.id),
      ["lever:pending-eu"]
    );
  });

  it("filters term using tags.term and falls back to term_guess", () => {
    // tags.term overrides term_guess on fresh-open (fall_2027 instead of summer_2027)
    const fallRes = filterPostings(prepared, { ...cloneDefaultFilters(), term: "fall_2027" }, { nowMs: NOW_MS });
    assert.deepEqual(fallRes.map((p) => p.id), ["greenhouse:fresh-open"]);

    // pending row falls back to term_guess
    const winterRes = filterPostings(prepared, { ...cloneDefaultFilters(), term: "winter_2027" }, { nowMs: NOW_MS });
    assert.deepEqual(winterRes.map((p) => p.id), ["lever:pending-eu"]);

    // summer_2027 matches old-cit (tags.term) and mixed-unknown (term_guess)
    const summerRes = filterPostings(prepared, { ...cloneDefaultFilters(), term: "summer_2027" }, { nowMs: NOW_MS });
    assert.deepEqual(summerRes.map((p) => p.id), ["ashby:mixed-unknown", "ashby:old-cit"]);
  });

  it("filters US only using us_flag (includes US and Mixed, excludes Non-US)", () => {
    const res = filterPostings(prepared, { ...cloneDefaultFilters(), usOnly: true }, { nowMs: NOW_MS });
    assert.deepEqual(
      res.map((p) => p.id),
      ["greenhouse:fresh-open", "ashby:mixed-unknown", "ashby:old-cit"]
    );
  });

  it("eligibility toggles hide only explicitly disqualifying rows and mark unknown/pending unverified", () => {
    const f = {
      ...cloneDefaultFilters(),
      hideCitizenOnly: true,
      hideNoSponsorship: true,
      classYear: "2028",
      degree: "phd",
    };
    const res = filterPostings(prepared, f, { nowMs: NOW_MS });
    // old-cit is excluded (cit required, no sponsorship, 2027 only, bachelors only)
    // fresh-open passes all 4 verified tags
    // pending-eu and mixed-unknown stay visible with unverified reasons
    assert.deepEqual(
      res.map((p) => p.id),
      ["greenhouse:fresh-open", "lever:pending-eu", "ashby:mixed-unknown"]
    );

    assert.deepEqual(getUnverifiedReasons(res[0], f), []);
    assert.deepEqual(getUnverifiedReasons(res[1], f), ["citizenship", "sponsorship", "class year", "degree"]);
    assert.deepEqual(getUnverifiedReasons(res[2], f), ["citizenship", "sponsorship", "class year", "degree"]);
  });

  it("filters new in last 24h and new since last visit", () => {
    const res24 = filterPostings(prepared, { ...cloneDefaultFilters(), new24h: true }, { nowMs: NOW_MS });
    assert.deepEqual(res24.map((p) => p.id), ["greenhouse:fresh-open", "lever:pending-eu"]);

    const lastVisitMs = Date.parse("2026-12-16T07:30:00+00:00");
    const resVisit = filterPostings(
      prepared,
      { ...cloneDefaultFilters(), sinceLastVisit: true },
      { nowMs: NOW_MS, lastVisitMs }
    );
    assert.deepEqual(resVisit.map((p) => p.id), ["greenhouse:fresh-open"]);
  });

  it("excludes hidden rows unless includeHidden is true", () => {
    const hiddenIds = new Set(["greenhouse:fresh-open"]);
    const res = filterPostings(prepared, cloneDefaultFilters(), { nowMs: NOW_MS, hiddenIds });
    assert.equal(res.some((p) => p.id === "greenhouse:fresh-open"), false);

    const resInc = filterPostings(prepared, cloneDefaultFilters(), {
      nowMs: NOW_MS,
      hiddenIds,
      includeHidden: true,
    });
    assert.equal(resInc.length, 4);
  });

  it("extracts filter options cleanly", () => {
    const opts = extractFilterOptions(prepared);
    assert.deepEqual(opts.roles, ["AI/ML", "CS", "Other"]);
    assert.deepEqual(opts.atsList, ["ashby", "greenhouse", "lever"]);
    assert.deepEqual(opts.classYears, [2027, 2028]);
    assert.ok(opts.terms.includes("summer_2027"));
    assert.ok(opts.terms.includes("fall_2027"));
    assert.ok(opts.terms.includes("winter_2027"));
  });

  it("filters 7,000 synthetic rows in under 50 ms", () => {
    const roles = ["CS", "AI/ML", "Hardware", "Product", "Other"];
    const atsNames = ["ashby", "greenhouse", "lever"];
    const synthetic = [];
    for (let i = 0; i < 7000; i++) {
      const tagged = i % 2 === 0;
      synthetic.push({
        id: `${atsNames[i % 3]}:row-${i}`,
        company: `Company ${i % 400}`,
        title: i % 5 === 0 ? "Software Engineering Intern Summer 2027" : "Research Intern",
        location: i % 3 === 0 ? "San Francisco, CA" : "New York, NY",
        url: `https://example.com/jobs/${i}`,
        ats: atsNames[i % 3],
        first_seen_at: new Date(NOW_MS - i * 60_000).toISOString(),
        ats_published_at: "2026-12-01",
        term_guess: "summer_2027",
        role_family: roles[i % roles.length],
        us_flag: i % 4 === 0 ? "Non-US" : "US",
        tag_status: tagged ? "rules" : "pending",
        tags: tagged
          ? {
              citizenship: { v: i % 10 === 0 ? "required" : "unknown", src: "rules", ev: "quote" },
              sponsorship: { v: i % 8 === 0 ? "not_offered" : "offered", src: "rules", ev: "quote" },
              class_years: { v: i % 3 === 0 ? [2027] : [2027, 2028], src: "rules", ev: "quote" },
              degree: { v: ["bachelors", "masters"], src: "rules", ev: "quote" },
              term: { v: "summer_2027", src: "rules", ev: "Summer 2027" },
            }
          : {},
      });
    }
    const prepped = preparePostings(synthetic);
    const complexFilter = {
      ...cloneDefaultFilters(),
      q: "software san francisco",
      roles: ["CS", "AI/ML"],
      term: "summer_2027",
      usOnly: true,
      hideCitizenOnly: true,
      hideNoSponsorship: true,
      classYear: "2027",
      degree: "bachelors",
    };

    // Warmup + measure
    filterPostings(prepped, complexFilter, { nowMs: NOW_MS });
    const t0 = performance.now();
    const matched = filterPostings(prepped, complexFilter, { nowMs: NOW_MS });
    const elapsedMs = performance.now() - t0;

    assert.ok(matched.length > 0);
    assert.ok(elapsedMs < 50, `Expected < 50 ms on 7,000 rows, got ${elapsedMs.toFixed(2)} ms`);
  });
});

describe("URL query string state round-trip", () => {
  it("serializes and parses all filter parameters and view losslessly", () => {
    const original = {
      ...cloneDefaultFilters(),
      q: "san francisco swe",
      categories: ["AI/ML", "Software"],
      roles: ["AI/ML", "CS"],
      term: "summer_2027",
      state: "CA",
      workMode: "remote",
      postedWithin: "14",
      thisWeek: true,
      hideApplied: true,
      sort: "best",
      usOnly: true,
      ats: "ashby",
      hideCitizenOnly: true,
      hideNoSponsorship: true,
      classYear: "2028",
      degree: "masters",
      new24h: true,
      sinceLastVisit: true,
      includeOlder: true,
    };
    const qs = filtersToSearchParams(original, "mylist").toString();
    assert.ok(qs.includes("older=1"));
    const parsed = searchParamsToState(qs);
    assert.equal(parsed.view, "mylist");
    assert.deepEqual(parsed.filters, original);
  });

  it("produces empty query string for default state and ignores invalid params", () => {
    const qs = filtersToSearchParams(cloneDefaultFilters(), "feed").toString();
    assert.equal(qs, "");

    const parsed = searchParamsToState("?year=notayear&view=invalid&us=0");
    assert.equal(parsed.view, "feed");
    assert.equal(parsed.filters.classYear, "");
    assert.equal(parsed.filters.usOnly, false);
  });
});

describe("tracker storage, closed snapshots, import/export, and last visit", () => {
  it("persists to fake storage, retains closed snapshots, and supports JSON export/import", () => {
    const fake = makeFakeStorage();
    const store = createTrackerStore(fake);

    const r1 = makeRow({ id: "ashby:open-1", company: "OpenCo", title: "SWE Intern" });
    const r2 = makeRow({ id: "ashby:closed-2", company: "ClosedCo", title: "ML Intern" });
    const r3 = makeRow({ id: "ashby:hide-3", company: "HiddenCo", title: "Ops Intern" });

    let entries = store.load().entries;
    entries = markPostingStatus(entries, r1, "saved", { nowMs: NOW_MS - 10_000 });
    entries = markPostingStatus(entries, r2, "applied", { nowMs: NOW_MS, appliedAt: "2026-12-15" });
    entries = markPostingStatus(entries, r3, "hidden", { nowMs: NOW_MS });

    const saveRes = store.save(entries);
    assert.equal(saveRes.ok, true);

    const reloaded = store.load();
    assert.equal(reloaded.storageOk, true);
    assert.deepEqual(getTrackerCounts(reloaded.entries), {
      saved: 1,
      applied: 1,
      hidden: 1,
      myList: 2,
    });
    assert.deepEqual(Array.from(getHiddenIds(reloaded.entries)), ["ashby:hide-3"]);

    // Only r1 is still live; r2 should appear as closed using its saved snapshot
    const livePrepared = preparePostings([r1]);
    const liveMap = new Map(livePrepared.map((p) => [p.id, p]));
    const myList = getMyListItems(reloaded.entries, liveMap, "active");
    assert.equal(myList.length, 2);
    const closedItem = myList.find((x) => x.id === "ashby:closed-2");
    assert.equal(closedItem.closed, true);
    assert.equal(closedItem.row.company, "ClosedCo");
    assert.equal(closedItem.entry.appliedAt, "2026-12-15");

    // Edit applied date
    const updated = updateEntryAppliedDate(reloaded.entries, "ashby:closed-2", "2026-12-16", NOW_MS + 1000);
    assert.equal(updated["ashby:closed-2"].appliedAt, "2026-12-16");

    // Export and re-import JSON
    const exported = exportTrackerJson(updated, NOW_ISO);
    const parsed = parseTrackerImportJson(exported);
    assert.equal(parsed.ok, true);
    assert.equal(parsed.count, 3);

    const merged = mergeTrackerEntries({ "ashby:open-1": updated["ashby:open-1"] }, parsed.entries);
    assert.equal(merged.added, 2);
    assert.equal(merged.updated, 1);
  });

  it("handles throwing/unavailable storage gracefully without throwing", () => {
    const broken = createTrackerStore(makeThrowingStorage());
    const loaded = broken.load();
    assert.equal(loaded.storageOk, false);
    assert.deepEqual(loaded.entries, {});

    const saved = broken.save({});
    assert.equal(saved.ok, false);

    const visit = readAndBumpLastVisit(makeThrowingStorage(), NOW_MS);
    assert.equal(visit.previousVisitMs, null);
    assert.equal(visit.storageOk, false);
  });

  it("reads previous visit timestamp and writes current timestamp", () => {
    const fake = makeFakeStorage();
    const first = readAndBumpLastVisit(fake, NOW_MS - 60_000);
    assert.equal(first.previousVisitMs, null);
    assert.equal(first.storageOk, true);

    const second = readAndBumpLastVisit(fake, NOW_MS);
    assert.equal(second.previousVisitMs, NOW_MS - 60_000);
    assert.equal(second.storageOk, true);
  });

  it("rejects invalid import JSON cleanly", () => {
    assert.equal(parseTrackerImportJson("not json").ok, false);
    assert.equal(parseTrackerImportJson("{}").ok, false);
  });
});

describe("CSV escaping and export", () => {
  it("escapes commas, quotes, and newlines per RFC 4180", () => {
    assert.equal(escapeCsvCell("plain"), "plain");
    assert.equal(escapeCsvCell(null), "");
    assert.equal(escapeCsvCell("San Francisco, CA"), '"San Francisco, CA"');
    assert.equal(escapeCsvCell('Said "hello"'), '"Said ""hello"""');
    assert.equal(escapeCsvCell("Line 1\nLine 2"), '"Line 1\nLine 2"');
    assert.equal(escapeCsvCell("Line 1\r\nLine 2"), '"Line 1\r\nLine 2"');
    assert.equal(escapeCsvCell('=HYPERLINK("http://evil.example","Intern")'), '"\'=HYPERLINK(""http://evil.example"",""Intern"")"');
    assert.equal(escapeCsvCell("+1+1"), "'+1+1");
    assert.equal(escapeCsvCell("-1+1"), "'-1+1");
    assert.equal(escapeCsvCell("@SUM(A1:A2)"), "'@SUM(A1:A2)");
  });

  it("exports my list items to valid CSV with closed status", () => {
    const row = makeRow({
      id: "ashby:csv-1",
      company: 'Acme, "Inc."',
      title: "SWE Intern",
      location: "Austin, TX",
    });
    const csv = exportMyListCsv([
      {
        id: row.id,
        row,
        closed: true,
        entry: { status: "applied", appliedAt: "2026-12-16" },
      },
    ]);
    const lines = csv.trim().split("\r\n");
    assert.equal(lines.length, 2);
    assert.ok(lines[0].startsWith("status,applied_at,closed,company,title"));
    assert.ok(lines[1].includes('applied,2026-12-16,yes,"Acme, ""Inc.""",SWE Intern,"Austin, TX"'));
  });
});

describe("time-ago, dates, URLs, chips, boards, and report links", () => {
  it("formats time-ago across ranges", () => {
    assert.equal(formatTimeAgo("2026-12-16T08:39:40+00:00", NOW_MS), "just now");
    assert.equal(formatTimeAgo("2026-12-16T08:28:00+00:00", NOW_MS), "12 min ago");
    assert.equal(formatTimeAgo("2026-12-16T05:40:00+00:00", NOW_MS), "3 hr ago");
    assert.equal(formatTimeAgo("2026-12-15T08:40:00+00:00", NOW_MS), "1 day ago");
    assert.equal(formatTimeAgo("2026-12-11T08:40:00+00:00", NOW_MS), "5 days ago");
    assert.equal(formatTimeAgo("invalid", NOW_MS), "unknown");
  });

  it("formats YYYY-MM-DD and ISO dates without timezone shift", () => {
    assert.equal(formatShortDate("2026-12-15"), "Dec 15, 2026");
    assert.equal(formatShortDate("2026-12-02T16:54:52.509+00:00"), "Dec 2, 2026");
    assert.equal(formatShortDate(null), "");
  });

  it("allows only http/https apply URLs", () => {
    assert.equal(safeHttpUrl("https://jobs.ashbyhq.com/test/1"), "https://jobs.ashbyhq.com/test/1");
    assert.equal(safeHttpUrl("http://example.com/apply"), "http://example.com/apply");
    assert.equal(safeHttpUrl("javascript:alert(1)"), null);
    assert.equal(safeHttpUrl("data:text/html,hi"), null);
    assert.equal(safeHttpUrl("not a url"), null);
  });

  it("builds GitHub issue report links prefilled with id, url, tag, and value", () => {
    const row = makeRow({
      id: "ashby:rep-1",
      company: "Hadrian",
      title: "Robotics Intern",
      url: "https://jobs.ashbyhq.com/hadrian/1",
      tag_status: "rules",
      tags: {
        citizenship: { v: "required", src: "rules", ev: "citizenship required" },
      },
    });
    const chips = extractTagChips(row);
    assert.equal(chips.length, 1);

    const chipReport = buildReportIssueUrl("arnoldokoye/internharness", row, chips[0]);
    const parsed = new URL(chipReport);
    assert.equal(parsed.origin + parsed.pathname, "https://github.com/arnoldokoye/internharness/issues/new");
    const body = parsed.searchParams.get("body");
    assert.ok(body.includes("ashby:rep-1"));
    assert.ok(body.includes("https://jobs.ashbyhq.com/hadrian/1"));
    assert.ok(body.includes("citizenship"));
    assert.ok(body.includes("required"));
  });

  it("summarizes boards_ok and boards_total", () => {
    const s = summarizeBoards({
      generated_at: NOW_ISO,
      boards_ok: { ashby: 45, greenhouse: 10 },
      boards_total: { ashby: 47, greenhouse: 10 },
    });
    assert.equal(s.ok, 55);
    assert.equal(s.total, 57);
    assert.deepEqual(s.byAts, [
      { ats: "ashby", ok: 45, total: 47 },
      { ats: "greenhouse", ok: 10, total: 10 },
    ]);
  });
});


describe("board freshness", () => {
  const now = Date.parse("2026-12-17T03:00:00Z"); // Still December 16 Eastern.
  const prepared = (row) => preparePostings([makeRow(row)])[0];

  it("reads Eastern calendar dates and literal board dates", () => {
    assert.equal(isNewToday(prepared({ ats_published_at: "2026-12-16" }), now), true);
    assert.equal(isNewToday(prepared({ ats_published_at: null, first_seen_at: "2026-12-16T04:59:59Z" }), now), false);
    assert.equal(isNewToday(prepared({ ats_published_at: null, first_seen_at: "2026-12-17T02:59:59Z" }), now), true);
  });

  it("ignores backfilled, missing, invalid, and future timestamps", () => {
    for (const published of [null, "unknown", "2026-12-17T04:00:00Z"]) {
      assert.equal(isNewToday(prepared({ ats_published_at: published, first_seen_exact: false }), now), false);
    }
  });

  it("counts each new posting once in the total and its family", () => {
    const postings = preparePostings([
      makeRow({ id: "a", ats_published_at: "2026-12-16" }),
      makeRow({ id: "b", role_family: "Data", ats_published_at: "2026-12-16" }),
      makeRow({ id: "c", role_family: "Data", first_seen_exact: false }),
      makeRow({ id: "d", ats_published_at: "2026-12-16" }),
    ]);
    const counts = countNewToday(postings, now);
    assert.equal(counts.total, 3);
    assert.deepEqual(counts.byFamily, new Map([["CS", 2], ["Data", 1]]));
  });
});

describe("board highlights", () => {
  const rows = preparePostings([
    makeRow({ id: "other", role_family: "Other", ats_published_at: "2026-12-16" }),
    makeRow({ id: "quant", role_family: "Quant", ats_published_at: "2026-12-16" }),
    makeRow({ id: "software-abroad", us_flag: "Non-US", ats_published_at: "2026-12-16" }),
    makeRow({ id: "data-us", role_family: "Data" }),
    makeRow({ id: "ai-mixed", role_family: "AI/ML", us_flag: "Mixed" }),
    makeRow({ id: "software-us", ats_published_at: "2026-12-14" }),
  ]);
  const ids = (items) => items.map(({ posting }) => posting.id);
  const visible = (roles) => {
    const filters = { ...cloneDefaultFilters(), roles };
    const matches = filterPostings(rows, filters, { nowMs: NOW_MS });
    return splitBoardPostings(matches, {}, "", {}, filters).visible;
  };

  it("defaults to technical families and keeps US matches ahead of newer foreign roles", () => {
    assert.deepEqual(ids(selectHighlights(visible([]), [], 3)), ["ai-mixed", "data-us", "software-us"]);
    assert.deepEqual(ids(selectHighlights(visible([]), [], 1)), ["ai-mixed"]);
    assert.deepEqual(ids(selectHighlights(visible([]), [], 4)), [
      "ai-mixed", "data-us", "software-us", "software-abroad",
    ]);
    assert.equal(visible([]).length, 6);
  });

  it("changes the match set and highlights as family selections are added or removed", () => {
    assert.deepEqual(ids(visible(["CS"])), ["software-abroad", "software-us"]);
    assert.deepEqual(ids(selectHighlights(visible(["CS"]), ["CS"], 3)), ["software-us", "software-abroad"]);
    const roles = ["CS", "Other"];
    assert.equal(visible(roles).length, 3);
    assert.deepEqual(ids(selectHighlights(visible(roles), roles, 3)), ["other", "software-us", "software-abroad"]);
    assert.deepEqual(ids(selectHighlights(visible(["Quant"]), ["Quant"], 3)), ["quant"]);
    assert.equal(visible([]).length, 6);
  });
});

describe("board eligibility and status", () => {
  const sponsorship = { v: "not_offered", src: "rules", ev: "We cannot provide visa sponsorship." };
  const citizenship = { v: "required", src: "rules", ev: "US citizenship is required." };
  const classYears = { v: [2028], src: "rules", ev: "Candidates must graduate in 2028." };
  const rows = preparePostings([
    makeRow({ id: "no-sponsor", tag_status: "done", tags: { sponsorship } }),
    makeRow({ id: "citizen", tag_status: "done", tags: { citizenship } }),
    makeRow({ id: "grad", tag_status: "done", tags: { class_years: classYears } }),
    makeRow({ id: "unverified" }),
  ]);
  const find = (id) => rows.find((row) => row.id === id);

  it("collapses confirmed conflicts and retains their exact quotes", () => {
    const board = splitBoardPostings(rows, {}, "", { visa: "sponsorship", gradYear: "2027" });
    assert.deepEqual(board.visible.map(({ posting }) => posting.id), ["unverified"]);
    assert.deepEqual(board.excluded.map(({ posting, eligibility }) => [posting.id, eligibility.quote]), [
      ["citizen", citizenship.ev], ["grad", classYears.ev], ["no-sponsor", sponsorship.ev],
    ]);
    assert.equal(board.excluded[2].eligibility.label, "No visa sponsorship");
    assert.equal(extractTagChips(find("no-sponsor").raw)[0].label, "No visa sponsorship");
  });

  it("keeps uncertain visa and major requirements visible", () => {
    const noSponsor = find("no-sponsor");
    assert.equal(getPostingEligibility(noSponsor, { visa: "opt-cpt" }).tone, "warn");
    assert.equal(getPostingEligibility(noSponsor, { visa: "citizen-permanent" }).tone, "ok");
    assert.equal(getPostingEligibility(find("unverified"), { visa: "sponsorship" }).label, "Visa eligibility unverified");
    assert.equal(getPostingEligibility(find("grad"), { visa: "sponsorship" }).label, "Posting does not mention visa");
    assert.deepEqual(getUnverifiedReasons(find("unverified"), {}, { major: "Engineering" }), ["major"]);
  });

  it("omits the strip without a visa choice while keeping confirmed conflicts", () => {
    for (const row of rows) {
      assert.equal(getPostingEligibility(row, {}), null);
      assert.equal(getPostingEligibility(row, { visa: "" }), null);
    }
    assert.equal(getPostingEligibility(find("grad"), { gradYear: "2027" }).tone, "excluded");
    assert.equal(getPostingEligibility(find("citizen"), {}, { hideCitizenOnly: true }).tone, "excluded");
    assert.equal(getPostingEligibility(find("no-sponsor"), {}, { hideNoSponsorship: true }).tone, "excluded");
  });

  it("summarizes the most common conflict in plain words", () => {
    const graduate = preparePostings([
      makeRow({ tag_status: "done", tags: { degree: { v: ["masters", "phd"] } } }),
    ])[0];
    const profile = { visa: "sponsorship", gradYear: "2027" };
    const filters = { ...cloneDefaultFilters(), degree: "bachelors" };
    const { excluded } = splitBoardPostings([...rows, graduate], {}, "", profile, filters);
    assert.deepEqual(excluded.map(({ eligibility }) => eligibility.reason), [
      "needs US citizenship", "wrong grad year", "no visa sponsorship", "graduate students only",
    ]);
    assert.equal(summarizeExclusions([...excluded, excluded[2]]), "no visa sponsorship");
    assert.equal(summarizeExclusions([...excluded, excluded[1]]), "wrong grad year");
    assert.equal(summarizeExclusions([...excluded, excluded[0]]), "needs US citizenship");
    assert.equal(summarizeExclusions([...excluded, excluded[3]]), "graduate students only");
    assert.equal(summarizeExclusions([]), "");
  });

  it("filters by tracker status before grouping eligible and excluded matches", () => {
    const tracker = { "no-sponsor": { status: "saved" }, unverified: { status: "applied" } };
    const profile = { visa: "sponsorship" };
    const saved = splitBoardPostings(rows, tracker, "saved", profile);
    assert.equal(saved.visible.length, 0);
    assert.deepEqual(saved.excluded.map(({ posting }) => posting.id), ["no-sponsor"]);
    const applied = splitBoardPostings(rows, tracker, "applied", profile);
    assert.equal(applied.excluded.length, 0);
    assert.deepEqual(applied.visible.map(({ posting }) => posting.id), ["unverified"]);
  });
});


describe("role search expansion, typo tolerance, and location parsing", () => {
  const rows = preparePostings([
    makeRow({ id: "swe-exact", title: "Software Engineer Intern", category: "Software", location: "San Francisco, CA", states: ["CA"], ats_published_at: "2026-12-10" }),
    makeRow({ id: "sde", title: "SDE Intern", category: "Software", location: "Seattle, WA", states: ["WA"], ats_published_at: "2026-12-11" }),
    makeRow({ id: "backend", title: "Backend Developer Intern", category: "Software", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-12" }),
    makeRow({ id: "frontend", title: "Frontend Engineering Intern", category: "Software", location: "Austin, TX", states: ["TX"], ats_published_at: "2026-12-13" }),
    makeRow({ id: "fullstack", title: "Full Stack Intern", category: "Software", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-14" }),
    makeRow({ id: "mobile", title: "iOS Mobile Engineer Intern", category: "Software", location: "Boston, MA", states: ["MA"], ats_published_at: "2026-12-14" }),
    makeRow({ id: "platform", title: "Platform Infrastructure Intern", category: "Software", location: "Chicago, IL", states: ["IL"], ats_published_at: "2026-12-15" }),
    makeRow({ id: "ml-eng", title: "Machine Learning Engineer Intern", category: "AI/ML", location: "San Francisco, CA", states: ["CA"], ats_published_at: "2026-12-15" }),
    makeRow({ id: "llm-res", title: "LLM Research Intern (NLP & Computer Vision)", category: "AI/ML", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-14" }),
    makeRow({ id: "da-nyc", title: "Data Analyst Intern", category: "Data", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-11" }),
    makeRow({ id: "ds-nyc", title: "Data Science Intern", category: "Data", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-15" }),
    makeRow({ id: "de-nyc", title: "Data Engineer Intern", category: "Data", location: "Brooklyn, NY", states: ["NY"], ats_published_at: "2026-12-15" }),
    makeRow({ id: "da-sf", title: "Data Analyst Intern", category: "Data", location: "San Francisco, CA", states: ["CA"], ats_published_at: "2026-12-16" }),
    makeRow({ id: "pm", title: "Associate Product Manager Intern", category: "Product", location: "New York, NY", states: ["NY"], ats_published_at: "2026-12-15" }),
    makeRow({ id: "quant", title: "Quantitative Trading Intern", category: "Quant", location: "Chicago, IL", states: ["IL"], ats_published_at: "2026-12-15" }),
  ]);

  it("expands 'swe intern' to software, SDE, backend, frontend, full stack, mobile, platform, infrastructure ranked by closeness", () => {
    const parsed = parseSearchQuery("swe intern");
    assert.equal(parsed.hint, "Showing roles similar to 'software engineer'");
    const res = filterPostings(rows, { ...cloneDefaultFilters(), q: "swe intern", sort: "best" }, { nowMs: NOW_MS });
    const ids = res.map((p) => p.id);
    for (const expected of ["swe-exact", "sde", "backend", "frontend", "fullstack", "mobile", "platform"]) {
      assert.ok(ids.includes(expected), `Expected ${expected} in swe intern matches`);
    }
    assert.ok(!ids.includes("pm"));
    assert.ok(!ids.includes("da-nyc"));
    // Exact SWE/SDE/Software titles rank ahead of broader backend/mobile/platform roles.
    assert.ok(ids.indexOf("swe-exact") < ids.indexOf("mobile"));
    assert.ok(ids.indexOf("sde") < ids.indexOf("platform"));
  });

  it("expands 'ml intern' to machine learning, LLM, NLP, and computer vision roles", () => {
    const parsed = parseSearchQuery("ml intern");
    assert.equal(parsed.hint, "Showing roles similar to 'machine learning & AI'");
    const res = filterPostings(rows, { ...cloneDefaultFilters(), q: "ml intern", sort: "best" }, { nowMs: NOW_MS });
    const ids = res.map((p) => p.id);
    assert.ok(ids.includes("ml-eng"));
    assert.ok(ids.includes("llm-res"));
    assert.ok(!ids.includes("pm"));
  });

  it("matches short acronyms like 'pm' on word boundaries instead of inside 'Development'", () => {
    const extra = preparePostings([
      makeRow({ id: "sw-dev", title: "Software Development Intern", category: "Software", location: "San Francisco, CA", states: ["CA"] }),
      makeRow({ id: "pm-ca", title: "Product Management Intern", category: "Product", location: "San Francisco, CA", states: ["CA"] }),
    ]);
    const res = filterPostings(extra, { ...cloneDefaultFilters(), q: "pm intern california", sort: "best" }, { nowMs: NOW_MS });
    assert.deepEqual(res.map((p) => p.id), ["pm-ca"]);
  });

  it("expands 'data analyst intern nyc' and filters to NY while ranking Data Analyst first", () => {
    const parsed = parseSearchQuery("data analyst intern nyc");
    assert.equal(parsed.locationState, "NY");
    assert.equal(parsed.hint, "Showing roles similar to 'data & analytics' in New York City");
    const res = filterPostings(rows, { ...cloneDefaultFilters(), q: "data analyst intern nyc", sort: "best" }, { nowMs: NOW_MS });
    const ids = res.map((p) => p.id);
    assert.equal(ids[0], "da-nyc");
    assert.ok(ids.includes("ds-nyc"));
    assert.ok(ids.includes("de-nyc"));
    assert.ok(!ids.includes("da-sf"), "San Francisco data analyst should be excluded by nyc");
  });

  it("tolerates small typos and ignores filler words like summer 2027", () => {
    const typo = parseSearchQuery("sofware intern summer 2027");
    assert.equal(typo.hint, "Showing roles similar to 'software engineer'");
    const res = filterPostings(rows, { ...cloneDefaultFilters(), q: "sofware intern summer 2027", sort: "best" }, { nowMs: NOW_MS });
    assert.ok(res.some((p) => p.id === "swe-exact"));
    assert.ok(res.some((p) => p.id === "backend"));
  });

  it("supports toggling between Newest and Best match sort on search results", () => {
    const best = filterPostings(rows, { ...cloneDefaultFilters(), q: "data analyst intern nyc", sort: "best" }, { nowMs: NOW_MS });
    assert.equal(best[0].id, "da-nyc");

    const newest = filterPostings(rows, { ...cloneDefaultFilters(), q: "data analyst intern nyc", sort: "newest" }, { nowMs: NOW_MS });
    assert.notEqual(newest[0].id, "da-nyc");
    assert.ok(newest[0].sortMs >= newest[newest.length - 1].sortMs);
  });
});

describe("onboarding preferences, persistence, quick toggles, and freshness age", () => {
  it("persists onboarding preferences, summarizes them, and skips on repeat visits or shared links", () => {
    const fake = makeFakeStorage();
    const initial = loadPreferences(fake);
    assert.equal(initial.completed, false);
    assert.equal(shouldShowOnboarding(initial, ""), true);
    assert.equal(shouldShowOnboarding(initial, "?q=swe+intern"), false);
    assert.equal(hasSharedFilterParams("?cat=Software"), true);
    assert.equal(hasSharedFilterParams(""), false);

    const profile = {
      categories: ["Software", "Data"],
      gradYear: "2027",
      degree: "bachelors",
      visa: "opt-cpt",
      where: "states",
      states: ["NY", "CA"],
    };
    assert.equal(savePreferences(fake, profile), true);
    assert.ok(fake.getItem(PREFERENCES_STORAGE_KEY));

    const reloaded = loadPreferences(fake);
    assert.equal(reloaded.completed, true);
    assert.deepEqual(reloaded.profile, profile);
    assert.equal(shouldShowOnboarding(reloaded, ""), false);
    assert.equal(summarizePreferences(reloaded.profile), "Software, Data · 2027 · Bachelor's · F-1 · NY, CA");
    assert.equal(summarizePreferences({}), "Edit preferences");
  });

  it("migrates legacy profile storage while still prompting onboarding once", () => {
    const fake = makeFakeStorage({
      [PROFILE_STORAGE_KEY]: JSON.stringify({ gradYear: "2028", visa: "sponsorship" }),
    });
    const loaded = loadPreferences(fake);
    assert.equal(loaded.completed, false);
    assert.equal(loaded.profile.gradYear, "2028");
    assert.equal(loaded.profile.visa, "sponsorship");
  });

  it("supports Remote, Posted this week, and Hide applied quick toggles plus posted age formatting", () => {
    const rows = preparePostings([
      makeRow({ id: "today-remote", ats_published_at: "2026-12-16", location: "Remote - US", states: [], tags: { work_mode: { v: "remote", src: "rules", ev: "Remote" } } }),
      makeRow({ id: "week-onsite", ats_published_at: "2026-12-13", location: "Austin, TX", states: ["TX"], tags: { work_mode: { v: "onsite", src: "rules", ev: "Onsite" } } }),
      makeRow({ id: "older-20d", ats_published_at: "2026-11-26", location: "Remote - US", states: [], tags: { work_mode: { v: "remote", src: "rules", ev: "Remote" } } }),
    ]);

    assert.equal(formatPostedAge(rows[0], NOW_MS), "Posted today");
    assert.equal(formatPostedAge(rows[1], NOW_MS), "Posted 3 days ago");

    const remoteOnly = filterPostings(rows, { ...cloneDefaultFilters(), workMode: "remote" }, { nowMs: NOW_MS });
    assert.deepEqual(remoteOnly.map((p) => p.id), ["today-remote", "older-20d"]);

    const thisWeek = filterPostings(rows, { ...cloneDefaultFilters(), thisWeek: true }, { nowMs: NOW_MS });
    assert.deepEqual(thisWeek.map((p) => p.id), ["today-remote", "week-onsite"]);

    const appliedIds = getAppliedIds({ "today-remote": { status: "applied" } });
    const hideApplied = filterPostings(rows, { ...cloneDefaultFilters(), hideApplied: true }, { nowMs: NOW_MS, appliedIds });
    assert.deepEqual(hideApplied.map((p) => p.id), ["week-onsite", "older-20d"]);
    assert.equal(CATEGORIES.length, 7);
  });
});

describe("export-control and OPT/CPT visa tags", () => {
  const usPerson = { v: "us_person", src: "rules", ev: "Must be a U.S. Person due to export controls." };
  const exportCheck = { v: "export_check", src: "rules", ev: "Must be a U.S. person or eligible for an export license." };
  const optCpt = { v: "opt_cpt", src: "rules", ev: "We welcome applicants eligible under CPT or OPT." };
  const rows = preparePostings([
    makeRow({ id: "us-person", tag_status: "rules", tags: { citizenship: usPerson } }),
    makeRow({ id: "export", tag_status: "rules", tags: { citizenship: exportCheck } }),
    makeRow({ id: "opt", tag_status: "rules", tags: { sponsorship: optCpt } }),
  ]);
  const find = (id) => rows.find((row) => row.id === id);

  it("labels each value with its quote", () => {
    assert.equal(extractTagChips(find("us-person").raw)[0].label, "US citizens & green card holders only");
    assert.equal(extractTagChips(find("export").raw)[0].tone, "warn");
    assert.equal(extractTagChips(find("opt").raw)[0].label, "OPT/CPT accepted");
  });

  it("excludes US-person roles only for students on a visa", () => {
    const board = splitBoardPostings(rows, {}, "", { visa: "sponsorship" });
    assert.deepEqual(board.excluded.map(({ posting }) => posting.id), ["us-person"]);
    assert.equal(board.excluded[0].eligibility.quote, usPerson.ev);
    const resident = splitBoardPostings(rows, {}, "", { visa: "citizen-permanent" });
    assert.equal(resident.excluded.length, 0);
  });

  it("tells OPT/CPT students yes and sponsorship seekers to check", () => {
    assert.equal(getPostingEligibility(find("opt"), { visa: "opt-cpt" }).tone, "ok");
    assert.equal(getPostingEligibility(find("opt"), { visa: "sponsorship" }).label, "OPT/CPT only: sponsorship not stated");
    assert.equal(getPostingEligibility(find("export"), { visa: "opt-cpt" }).tone, "warn");
  });
});

describe("identical listing grouping", () => {
  const boardItems = (rows) => splitBoardPostings(preparePostings(rows), {}, "", {}).visible;

  it("collapses identical company, title, and location into one row with every original link", () => {
    const items = boardItems([
      makeRow({ id: "ashby:1", url: "https://example.com/jobs/1", ats_published_at: "2026-12-16" }),
      makeRow({ id: "ashby:2", url: "https://example.com/jobs/2", ats_published_at: "2026-12-15" }),
      makeRow({
        id: "greenhouse:3",
        company: "  acme   robotics ",
        title: "software engineering intern",
        location: "San Francisco,  CA",
        url: "https://example.com/jobs/3",
        ats_published_at: "2026-12-14",
      }),
    ]);

    const groups = groupIdenticalListings(items);

    assert.equal(groups.length, 1);
    assert.equal(groups[0].posting.id, "ashby:1");
    assert.equal(groups[0].count, 3);
    assert.deepEqual(
      groups[0].listings.map(({ posting }) => posting.raw.url),
      [
        "https://example.com/jobs/1",
        "https://example.com/jobs/2",
        "https://example.com/jobs/3",
      ]
    );
    assert.equal(items.length, 3);
    assert.equal(items[0].listings, undefined);
  });

  it("keeps the first position when duplicates are not adjacent", () => {
    const groups = groupIdenticalListings(boardItems([
      makeRow({ id: "first", ats_published_at: "2026-12-16" }),
      makeRow({
        id: "other",
        company: "OtherCo",
        title: "Data Intern",
        location: "Austin, TX",
        ats_published_at: "2026-12-15",
      }),
      makeRow({ id: "duplicate", ats_published_at: "2026-12-14" }),
    ]));

    assert.deepEqual(groups.map((group) => group.posting.id), ["first", "other"]);
    assert.deepEqual(groups.map((group) => group.count), [2, 1]);
    assert.deepEqual(
      groups[0].listings.map(({ posting }) => posting.id),
      ["first", "duplicate"]
    );
  });

  it("does not group listings that differ in company, title, or location", () => {
    const groups = groupIdenticalListings(boardItems([
      makeRow({ id: "base" }),
      makeRow({ id: "company", company: "OtherCo" }),
      makeRow({ id: "title", title: "Data Engineering Intern" }),
      makeRow({ id: "location", location: "New York, NY" }),
    ]));

    assert.equal(groups.length, 4);
    assert.deepEqual(groups.map((group) => group.count), [1, 1, 1, 1]);
  });

  it("does not group listings with a missing company, title, or location", () => {
    const groups = groupIdenticalListings(boardItems([
      makeRow({ id: "blank-location-1", location: "" }),
      makeRow({ id: "blank-location-2", location: "  " }),
      makeRow({ id: "blank-title-1", title: "" }),
      makeRow({ id: "blank-title-2", title: " " }),
      makeRow({ id: "blank-company-1", company: "" }),
      makeRow({ id: "blank-company-2", company: " " }),
    ]));

    assert.equal(groups.length, 6);
    assert.ok(groups.every((group) => group.count === 1));
  });

  it("returns no groups for missing or empty input", () => {
    assert.deepEqual(groupIdenticalListings([]), []);
    assert.deepEqual(groupIdenticalListings(null), []);
    assert.deepEqual(groupIdenticalListings(undefined), []);
  });
});
