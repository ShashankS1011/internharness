import {
  PAGE_SIZE,
  PROFILE_STORAGE_KEY,
  buildReportIssueUrl,
  cloneDefaultFilters,
  countActiveFilters,
  createTrackerStore,
  countNewToday,
  exportMyListCsv,
  exportTrackerJson,
  extractFilterOptions,
  extractTagChips,
  filterPostings,
  filtersToSearchParams,
  formatDegree,
  formatShortDate,
  formatTerm,
  formatTimeAgo,
  getFreshnessChip,
  getHiddenIds,
  getMyListItems,
  getPostingEligibility,
  getTrackerCounts,
  getUnverifiedReasons,
  markPostingStatus,
  mergeTrackerEntries,
  parseTrackerImportJson,
  preparePostings,
  preparePosting,
  readAndBumpLastVisit,
  safeHttpUrl,
  searchParamsToState,
  selectHighlights,
  splitBoardPostings,
  summarizeBoards,
  todayIsoDate,
  updateEntryAppliedDate,
} from "./lib.js";

const REPO = "arnoldokoye/internharness";
const FEED_URL = "feed/v1.json";
const phone = window.matchMedia("(max-width: 640px)");
const familyLabels = new Map([
  ["CS", "Software"],
  ["Data", "Data"],
  ["AI/ML", "AI/ML"],
  ["PM-tech", "Product"],
  ["Quant", "Quant"],
  ["Other", "Other"],
]);

function getSafeStorage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

const storage = getSafeStorage();
const trackerStore = createTrackerStore(storage);

const state = {
  meta: null,
  prepared: [],
  liveById: new Map(),
  filtered: [],
  excluded: [],
  excludedCount: PAGE_SIZE,
  excludedOpen: false,
  layout: "highlights",
  boardStatus: "",
  openBoardDetails: new Set(),
  profile: { gradYear: "", major: "", visa: "" },
  visibleCount: PAGE_SIZE,
  filters: cloneDefaultFilters(),
  view: "feed",
  myListTab: "active",
  showHiddenInFeed: false,
  tracker: {},
  storageOk: true,
  previousVisitMs: null,
  feedLoaded: false,
  feedError: null,
};

const els = {
  brandLink: document.getElementById("brand-link"),
  repoFooterLink: document.getElementById("repo-footer-link"),
  navFeed: document.getElementById("nav-feed"),
  navMyList: document.getElementById("nav-mylist"),
  navMyListCount: document.getElementById("nav-mylist-count"),
  feedMeta: document.getElementById("feed-meta"),
  boardCount: document.getElementById("board-count"),
  profileFields: {
    gradYear: document.getElementById("profile-year"),
    major: document.getElementById("profile-major"),
    visa: document.getElementById("profile-visa"),
  },
  majorNote: document.getElementById("major-note"),
  shortlistLink: document.getElementById("shortlist-link"),
  boardWrap: document.getElementById("board-wrap"),
  boardRows: document.getElementById("board-rows"),
  boardStatus: document.getElementById("board-status"),
  boardStatusWrap: document.getElementById("board-status-wrap"),
  showHighlights: document.getElementById("show-highlights"),
  showList: document.getElementById("show-list"),
  excludedGroup: document.getElementById("excluded-group"),
  excludedSummary: document.getElementById("excluded-summary"),
  excludedContent: document.getElementById("excluded-content"),
  excludedPostings: document.getElementById("excluded-postings"),
  showMoreExcluded: document.getElementById("show-more-excluded"),
  storageWarning: document.getElementById("storage-warning"),
  errorBanner: document.getElementById("error-banner"),
  errorTitle: document.getElementById("error-title"),
  errorDetail: document.getElementById("error-detail"),
  retryBtn: document.getElementById("retry-btn"),

  feedView: document.getElementById("feed-view"),
  filterForm: document.getElementById("filter-form"),
  filterQ: document.getElementById("filter-q"),
  toggleFiltersBtn: document.getElementById("toggle-filters-btn"),
  activeFilterBadge: document.getElementById("active-filter-badge"),
  filterDrawer: document.getElementById("filter-drawer"),
  filterRoles: document.getElementById("filter-roles"),
  filterTerm: document.getElementById("filter-term"),
  filterAts: document.getElementById("filter-ats"),
  filterYear: document.getElementById("filter-year"),
  filterDegree: document.getElementById("filter-degree"),
  filterUs: document.getElementById("filter-us"),
  filterNoCit: document.getElementById("filter-no-cit"),
  filterNoSpon: document.getElementById("filter-no-spon"),
  filterNew24h: document.getElementById("filter-new24h"),
  filterSinceVisit: document.getElementById("filter-since-visit"),
  filterOlder: document.getElementById("filter-older"),
  sinceVisitText: document.getElementById("since-visit-text"),
  sinceVisitLabel: document.getElementById("since-visit-label"),
  resultsStatus: document.getElementById("results-status"),
  showHiddenWrap: document.getElementById("show-hidden-wrap"),
  toggleShowHidden: document.getElementById("toggle-show-hidden"),
  showHiddenText: document.getElementById("show-hidden-text"),
  copyLinkBtn: document.getElementById("copy-link-btn"),
  resetFiltersBtn: document.getElementById("reset-filters-btn"),
  postingList: document.getElementById("posting-list"),
  emptyFeed: document.getElementById("empty-feed"),
  emptyFeedMsg: document.getElementById("empty-feed-msg"),
  emptyResetBtn: document.getElementById("empty-reset-btn"),
  pagination: document.getElementById("pagination"),
  paginationInfo: document.getElementById("pagination-info"),
  showMoreBtn: document.getElementById("show-more-btn"),

  myListView: document.getElementById("mylist-view"),
  subtabs: Array.from(document.querySelectorAll(".subtab")),
  tabCountActive: document.getElementById("tab-count-active"),
  tabCountSaved: document.getElementById("tab-count-saved"),
  tabCountApplied: document.getElementById("tab-count-applied"),
  tabCountHidden: document.getElementById("tab-count-hidden"),
  exportJsonBtn: document.getElementById("export-json-btn"),
  exportCsvBtn: document.getElementById("export-csv-btn"),
  importJsonInput: document.getElementById("import-json-input"),
  myListFeedback: document.getElementById("mylist-feedback"),
  myListList: document.getElementById("mylist-list"),
  emptyMyList: document.getElementById("empty-mylist"),
  emptyMyListMsg: document.getElementById("empty-mylist-msg"),
  backToFeedBtn: document.getElementById("back-to-feed-btn"),
};

function init() {
  els.repoFooterLink.href = `https://github.com/${REPO}`;

  const loaded = trackerStore.load();
  state.tracker = loaded.entries;
  state.storageOk = loaded.storageOk;

  const visit = readAndBumpLastVisit(storage, Date.now());
  state.previousVisitMs = visit.previousVisitMs;
  if (!visit.storageOk) state.storageOk = false;

  loadProfile();
  updateStorageWarning();
  configureSinceVisitControl();

  const urlState = searchParamsToState(window.location.search);
  state.filters = urlState.filters;
  state.view = urlState.view;

  if (countActiveFilters(state.filters) > 0) {
    setFilterDrawerOpen(true);
  }

  bindEvents();
  syncControlsFromFilters();
  updateTrackerCountsUI();
  renderViewVisibility();
  loadFeed();
}

function updateStorageWarning(customMsg = "") {
  if (customMsg) {
    els.storageWarning.textContent = customMsg;
    els.storageWarning.hidden = false;
    return;
  }
  if (!state.storageOk) {
    els.storageWarning.textContent = "Local storage is unavailable — your changes will only last for this session.";
    els.storageWarning.hidden = false;
  } else {
    els.storageWarning.hidden = true;
  }
}

function configureSinceVisitControl() {
  if (Number.isFinite(state.previousVisitMs)) {
    const ago = formatTimeAgo(new Date(state.previousVisitMs).toISOString());
    els.filterSinceVisit.disabled = false;
    els.sinceVisitText.textContent = "New since my last visit";
    els.sinceVisitLabel.title = `Your last visit was ${ago}`;
  } else {
    els.filterSinceVisit.disabled = true;
    els.filterSinceVisit.checked = false;
    state.filters.sinceLastVisit = false;
    els.sinceVisitText.textContent = "New since my last visit (first visit)";
    els.sinceVisitLabel.title = "Available starting on your next visit.";
  }
}

function setFilterDrawerOpen(open) {
  els.filterDrawer.classList.toggle("is-open", open);
  els.toggleFiltersBtn.setAttribute("aria-expanded", String(open));
}

function syncUrlFromState() {
  try {
    const params = filtersToSearchParams(state.filters, state.view);
    const qs = params.toString();
    const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, "", nextUrl);
  } catch {
    // Ignore history API errors in restricted environments.
  }
}

async function loadFeed() {
  state.feedError = null;
  els.errorBanner.hidden = true;
  els.feedMeta.textContent = "Loading feed…";
  els.resultsStatus.textContent = "Loading postings…";

  try {
    const response = await fetch(FEED_URL, { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`Feed request failed with HTTP ${response.status} ${response.statusText || ""}`.trim());
    }
    const data = await response.json();
    if (!data || typeof data !== "object" || !Array.isArray(data.postings)) {
      throw new Error("Feed JSON is missing a valid postings array.");
    }

    state.meta = data.meta || null;
    state.prepared = preparePostings(data.postings);
    state.liveById = new Map();
    for (const p of state.prepared) {
      state.liveById.set(p.id, p);
    }
    state.feedLoaded = true;
    state.feedError = null;

    populateDynamicFilterOptions();
    updateFamilyCounts();
    syncControlsFromFilters();
    applyFiltersAndRender(true);
    if (state.view === "mylist") {
      renderMyList();
    }
  } catch (err) {
    state.feedError = err && err.message ? err.message : "Network error while loading feed.";
    els.errorBanner.hidden = false;
    els.errorTitle.textContent = "Could not load the internship feed.";
    els.errorDetail.textContent = `${state.feedError} Check that feed/v1.json is reachable and retry. Your saved list is still available in My list.`;
    els.feedMeta.textContent = "Feed unavailable";
    els.resultsStatus.textContent = "Unable to display live postings.";
    state.feedLoaded = false;
    els.postingList.replaceChildren();
    els.boardWrap.hidden = true;
    els.excludedGroup.hidden = true;
    els.boardCount.textContent = "";
    els.pagination.hidden = true;
    els.emptyFeed.hidden = true;
  }
}

function updateFamilyCounts() {
  const { total, byFamily } = countNewToday(state.prepared);
  for (const chip of els.filterRoles.querySelectorAll("[data-family]")) {
    const family = chip.dataset.family;
    const label = familyLabels.get(family) || family;
    const count = byFamily.get(family);
    chip.textContent = count ? `${label} · ${count.toLocaleString()} today` : label;
  }
  renderFeedMeta(total);
}

function renderFeedMeta(newToday) {
  const generatedAt = state.meta?.generated_at;
  const boards = summarizeBoards(state.meta);
  els.feedMeta.replaceChildren(`${newToday.toLocaleString()} new today · `);
  if (Number.isFinite(Date.parse(generatedAt))) {
    const time = document.createElement("time");
    time.dateTime = generatedAt;
    time.title = `Feed generated at ${generatedAt}`;
    time.textContent = `checked ${formatTimeAgo(generatedAt)}`;
    els.feedMeta.append(time);
  } else {
    els.feedMeta.append("check time unavailable");
  }
  els.feedMeta.append(" · company job boards");

  els.boardCount.textContent = boards.total > 0
    ? ` Checked ${boards.ok.toLocaleString()} of ${boards.total.toLocaleString()} boards.`
    : "";
  els.boardCount.title = boards.byAts.map(({ ats, ok, total }) => `${ats}: ${ok}/${total}`).join(", ");
}

function loadProfile() {
  try {
    const saved = JSON.parse(storage?.getItem(PROFILE_STORAGE_KEY) || "{}");
    for (const [key, input] of Object.entries(els.profileFields)) {
      const value = saved?.[key];
      const valid = key === "gradYear"
        ? typeof value === "string" && /^20\d{2}$/.test(value)
        : [...input.options].some((option) => option.value === value);
      if (valid) state.profile[key] = value;
    }
  } catch {
    state.storageOk = false;
  }

  const currentYear = new Date().getFullYear();
  const years = new Set(Array.from({ length: 9 }, (_, index) => currentYear - 2 + index));
  if (state.profile.gradYear) years.add(Number(state.profile.gradYear));
  populateSelect(els.profileFields.gradYear, "Any year", [...years].sort((a, b) => a - b)
    .map((year) => ({ value: String(year), label: String(year) })));
  for (const [key, input] of Object.entries(els.profileFields)) input.value = state.profile[key];
  els.majorNote.hidden = !state.profile.major;
}

function saveProfile() {
  for (const [key, input] of Object.entries(els.profileFields)) state.profile[key] = input.value;
  els.majorNote.hidden = !state.profile.major;
  try {
    storage?.setItem(PROFILE_STORAGE_KEY, JSON.stringify(state.profile));
  } catch {
    state.storageOk = false;
    updateStorageWarning();
  }
  applyFiltersAndRender(true);
}

function populateDynamicFilterOptions() {
  const opts = extractFilterOptions(state.prepared);

  // Merge URL-requested role values so shared links don't lose selections.
  const allRoles = new Set([...familyLabels.keys(), ...opts.roles, ...state.filters.roles]);
  const roleFrag = document.createDocumentFragment();
  for (const role of allRoles) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "role-pill";
    chip.dataset.family = role;
    roleFrag.append(chip);
  }
  els.filterRoles.replaceChildren(roleFrag);

  // Terms
  const allTerms = Array.from(new Set([...opts.terms, ...(state.filters.term ? [state.filters.term] : [])])).sort();
  populateSelect(
    els.filterTerm,
    "All terms",
    allTerms.map((t) => ({ value: t, label: formatTerm(t) }))
  );

  // ATS
  const allAts = Array.from(new Set([...opts.atsList, ...(state.filters.ats ? [state.filters.ats] : [])])).sort();
  populateSelect(
    els.filterAts,
    "All boards",
    allAts.map((a) => ({ value: a, label: a }))
  );

  // Preserve saved and shared years alongside feed years and upcoming classes.
  const yearSet = new Set([...els.profileFields.gradYear.options].map((option) => Number(option.value)).filter(Boolean));
  for (const year of opts.classYears) yearSet.add(year);
  if (state.filters.classYear && Number.isFinite(Number(state.filters.classYear))) {
    yearSet.add(Number(state.filters.classYear));
  }
  const sortedYears = Array.from(yearSet).sort((a, b) => a - b);
  populateSelect(
    els.filterYear,
    "Any grad year",
    sortedYears.map((y) => ({ value: String(y), label: `Class of ${y}` }))
  );

  // Degrees
  const degSet = new Set([...opts.degrees, ...(state.filters.degree ? [state.filters.degree] : [])]);
  populateSelect(
    els.filterDegree,
    "Any degree",
    Array.from(degSet).map((d) => ({ value: d, label: formatDegree(d) }))
  );
}

function populateSelect(selectEl, defaultLabel, items) {
  const frag = document.createDocumentFragment();
  const def = document.createElement("option");
  def.value = "";
  def.textContent = defaultLabel;
  frag.append(def);
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = item.value;
    opt.textContent = item.label;
    frag.append(opt);
  }
  selectEl.replaceChildren(frag);
}

function syncControlsFromFilters() {
  els.filterQ.value = state.filters.q;
  els.filterTerm.value = state.filters.term;
  els.filterAts.value = state.filters.ats;
  els.filterYear.value = state.filters.classYear;
  els.filterDegree.value = state.filters.degree;
  els.filterUs.checked = state.filters.usOnly;
  els.filterNoCit.checked = state.filters.hideCitizenOnly;
  els.filterNoSpon.checked = state.filters.hideNoSponsorship;
  els.filterNew24h.checked = state.filters.new24h;
  els.filterSinceVisit.checked = state.filters.sinceLastVisit && !els.filterSinceVisit.disabled;
  els.filterOlder.checked = state.filters.includeOlder;

  for (const chip of els.filterRoles.querySelectorAll("[data-family]")) {
    chip.setAttribute("aria-pressed", String(state.filters.roles.includes(chip.dataset.family)));
  }

  const activeCount = countActiveFilters(state.filters);
  els.resetFiltersBtn.hidden = activeCount === 0;
  els.activeFilterBadge.hidden = activeCount === 0;
  els.activeFilterBadge.textContent = String(activeCount);
}

function readFiltersFromControls() {
  const checkedRoles = [];
  for (const chip of els.filterRoles.querySelectorAll('[aria-pressed="true"]')) {
    checkedRoles.push(chip.dataset.family);
  }
  state.filters = {
    q: els.filterQ.value.trim(),
    roles: checkedRoles,
    term: els.filterTerm.value,
    usOnly: els.filterUs.checked,
    ats: els.filterAts.value,
    hideCitizenOnly: els.filterNoCit.checked,
    hideNoSponsorship: els.filterNoSpon.checked,
    classYear: els.filterYear.value,
    degree: els.filterDegree.value,
    new24h: els.filterNew24h.checked,
    sinceLastVisit: els.filterSinceVisit.checked && !els.filterSinceVisit.disabled,
    includeOlder: els.filterOlder.checked,
  };
  const activeCount = countActiveFilters(state.filters);
  els.resetFiltersBtn.hidden = activeCount === 0;
  els.activeFilterBadge.hidden = activeCount === 0;
  els.activeFilterBadge.textContent = String(activeCount);
}

function applyFiltersAndRender(resetPage = true) {
  if (!state.feedLoaded) return;
  const hiddenIds = getHiddenIds(state.tracker);
  const matched = filterPostings(state.prepared, {
    ...state.filters,
    classYear: "",
    degree: "",
    hideCitizenOnly: false,
    hideNoSponsorship: false,
  }, {
    nowMs: Date.now(),
    lastVisitMs: state.previousVisitMs,
    hiddenIds,
    includeHidden: state.showHiddenInFeed,
  });
  const { visible, excluded } = splitBoardPostings(
    matched, state.tracker, state.layout === "list" ? state.boardStatus : "", state.profile, state.filters
  );
  state.filtered = visible;
  state.excluded = excluded;

  if (resetPage) {
    state.visibleCount = PAGE_SIZE;
    state.excludedCount = PAGE_SIZE;
    state.excludedOpen = false;
    state.openBoardDetails.clear();
  }

  const list = state.layout === "list";
  els.postingList.hidden = list;
  els.boardWrap.hidden = !list || visible.length === 0;
  if (list) {
    els.postingList.replaceChildren();
    renderBoardRows(0, Math.min(state.visibleCount, visible.length), true);
  } else {
    els.boardRows.replaceChildren();
    const highlights = selectHighlights(visible, state.filters.roles, phone.matches ? 1 : 3);
    els.postingList.replaceChildren(...highlights.map((item) => createFeedCard(item)));
  }
  renderExcluded();
  updateFeedStatusAndPagination();
}

function updateFeedStatusAndPagination() {
  const total = state.prepared.length;
  const matched = state.filtered.length;
  const shown = Math.min(state.visibleCount, matched);
  const hiddenCount = getTrackerCounts(state.tracker).hidden;

  if (hiddenCount > 0) {
    els.showHiddenWrap.hidden = false;
    els.showHiddenText.textContent = `Show hidden (${hiddenCount})`;
    els.toggleShowHidden.checked = state.showHiddenInFeed;
  } else {
    els.showHiddenWrap.hidden = true;
    state.showHiddenInFeed = false;
  }

  if (matched === 0) {
    els.resultsStatus.textContent = `0 of ${total.toLocaleString()} postings`;
    els.emptyFeed.hidden = false;
    els.emptyFeedMsg.textContent =
      total === 0 ? "No open postings in the feed right now." : "No postings match your current filters.";
    if (state.excluded.length) els.emptyFeedMsg.textContent = "No matching roles meet your eligibility settings.";
    els.emptyResetBtn.hidden = countActiveFilters(state.filters) === 0 && !(state.layout === "list" && state.boardStatus);
    els.pagination.hidden = true;
  } else {
    const noHighlights = state.layout === "highlights" && !els.postingList.childElementCount;
    els.emptyFeed.hidden = !noHighlights;
    if (noHighlights) {
      els.emptyFeedMsg.textContent = "No highlights match your filters. Open List to see matching postings.";
      els.emptyResetBtn.hidden = countActiveFilters(state.filters) === 0;
    }
    els.resultsStatus.textContent =
      matched === total
        ? `${matched.toLocaleString()} open postings`
        : `${matched.toLocaleString()} of ${total.toLocaleString()} postings match`;

    if (state.layout === "list" && shown < matched) {
      const remaining = matched - shown;
      const nextStep = Math.min(PAGE_SIZE, remaining);
      els.pagination.hidden = false;
      els.paginationInfo.textContent = `Showing ${shown.toLocaleString()} of ${matched.toLocaleString()} matching postings`;
      els.showMoreBtn.textContent = `Show ${nextStep} more`;
    } else {
      els.pagination.hidden = true;
    }
  }
}

function createFeedCard({ posting, eligibility }, inBoardDetail = false) {
  return createPostingListItem({
    row: posting.raw,
    entry: state.tracker[posting.id] || null,
    unverifiedReasons: getUnverifiedReasons(posting, state.filters, state.profile),
    eligibility,
    closed: false,
    inMyList: false,
    inBoardDetail,
    nowMs: Date.now(),
  });
}

function renderExcluded() {
  const count = state.excluded.length;
  els.excludedGroup.hidden = !count;
  const reasons = new Set(state.excluded.map(({ eligibility }) => eligibility.label.toLowerCase()));
  const reason = reasons.size === 1 ? [...reasons][0] : "eligibility requirements";
  els.excludedSummary.textContent = `${count.toLocaleString()} hidden · ${reason}`;
  els.excludedSummary.setAttribute("aria-expanded", String(state.excludedOpen));
  els.excludedContent.hidden = !state.excludedOpen;
  const cards = state.excludedOpen ? state.excluded.slice(0, state.excludedCount).map((item) => createFeedCard(item)) : [];
  els.excludedPostings.replaceChildren(...cards);
  els.showMoreExcluded.hidden = count <= state.excludedCount;
}

function createPostingLink(row, eligibility, closed = false) {
  const safeUrl = safeHttpUrl(row.url);
  if (!safeUrl) {
    const disabled = document.createElement("span");
    disabled.className = "apply-disabled";
    disabled.textContent = "Link unavailable";
    return disabled;
  }

  const link = document.createElement("a");
  const canApply = !closed && eligibility.tone !== "excluded";
  link.className = canApply ? "apply-link btn btn-primary" : "report-link";
  link.href = safeUrl;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = closed ? "Original link ↗" : canApply ? "Apply ↗" : "View posting ↗";
  link.setAttribute("aria-label", `${link.textContent} · ${row.title} at ${row.company}`);
  return link;
}

function createEligibilityLine(row, eligibility) {
  const line = document.createElement("div");
  line.className = `eligibility-line eligibility--${eligibility.tone}`;
  const label = document.createElement("strong");
  label.textContent = eligibility.label;
  line.append(label);

  if (eligibility.quote) {
    const quote = document.createElement("details");
    quote.className = "eligibility-quote";
    const summary = document.createElement("summary");
    summary.textContent = `“${eligibility.quote}”`;
    quote.append(summary);
    line.append(quote);
  }

  const url = safeHttpUrl(row.url);
  if (url) {
    const source = document.createElement("a");
    source.href = url;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    source.textContent = "from the posting";
    line.append(source);
  }
  return line;
}

function renderBoardRows(start, end, replace) {
  const rows = document.createDocumentFragment();
  for (const item of state.filtered.slice(start, end)) {
    const { posting, eligibility } = item;
    const row = posting.raw;
    const tr = document.createElement("tr");
    tr.dataset.id = row.id;
    const company = tr.insertCell();
    company.textContent = row.company || "Unknown company";
    const role = tr.insertCell();
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "board-details-toggle";
    toggle.textContent = row.title || "Untitled role";
    toggle.setAttribute("aria-expanded", "false");
    role.append(toggle);
    const status = state.tracker[row.id]?.status;
    if (status === "saved" || status === "applied") {
      const badge = document.createElement("span");
      badge.className = "meta-badge";
      badge.textContent = status === "saved" ? "Saved" : "Applied";
      role.append(" ", badge);
    }
    tr.insertCell().textContent = row.location || "Not specified";
    const age = tr.insertCell();
    age.className = "board-time";
    if (Number.isFinite(posting.sortMs)) {
      const time = document.createElement("time");
      time.dateTime = new Date(posting.sortMs).toISOString();
      time.textContent = formatTimeAgo(time.dateTime);
      time.title = Number.isFinite(posting.publishedMs) ? "Posting age" : "Time since first seen";
      age.append(time);
    } else {
      age.textContent = "Unknown";
    }
    const chip = document.createElement("span");
    chip.className = `eligibility-chip eligibility--${eligibility.tone}`;
    chip.textContent = eligibility.label;
    tr.insertCell().append(chip);
    tr.insertCell().append(createPostingLink(row, eligibility));

    const details = document.createElement("tr");
    details.className = "board-details";
    details.id = `board-details-${start++}`;
    details.hidden = true;
    const detailCell = details.insertCell();
    detailCell.colSpan = 6;
    toggle.setAttribute("aria-controls", details.id);
    function setDetailsOpen(open) {
      if (open && !detailCell.hasChildNodes()) detailCell.append(createFeedCard(item, true).firstElementChild);
      details.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
    }
    setDetailsOpen(state.openBoardDetails.has(row.id));
    toggle.addEventListener("click", () => {
      if (details.hidden) state.openBoardDetails.add(row.id);
      else state.openBoardDetails.delete(row.id);
      setDetailsOpen(state.openBoardDetails.has(row.id));
    });
    rows.append(tr, details);
  }
  if (replace) els.boardRows.replaceChildren(rows);
  else els.boardRows.append(rows);
}

function createPostingListItem({ row, entry, unverifiedReasons, eligibility, closed, inMyList, inBoardDetail, nowMs }) {
  const li = document.createElement("li");
  const article = document.createElement("article");
  article.className = "posting-card";
  if (entry && entry.status === "hidden" && !inMyList) {
    article.classList.add("is-hidden-row");
  }
  article.dataset.id = row.id;

  // Top row: company + title + apply link
  const top = document.createElement("div");
  top.className = "posting-top";

  const heading = document.createElement("div");
  heading.className = "posting-heading";

  const companyRow = document.createElement("div");
  companyRow.className = "posting-company-row";

  const companySpan = document.createElement("span");
  companySpan.className = "posting-company";
  companySpan.textContent = row.company || "Unknown company";
  const initial = document.createElement("span");
  initial.className = "company-initial";
  initial.setAttribute("aria-hidden", "true");
  initial.textContent = Array.from(companySpan.textContent)[0].toUpperCase();
  companyRow.append(initial, companySpan);

  if (closed) {
    const closedBadge = document.createElement("span");
    closedBadge.className = "closed-badge";
    closedBadge.textContent = "Closed";
    closedBadge.title = "No longer present in the live feed; showing your saved copy.";
    companyRow.append(closedBadge);
  }

  const titleEl = document.createElement("h2");
  titleEl.className = "posting-title";
  titleEl.textContent = row.title || "Untitled role";

  heading.append(companyRow, titleEl);
  top.append(heading);

  article.append(top);

  // Meta row: location, role, ats, first seen, ats posted date
  const meta = document.createElement("div");
  meta.className = "posting-meta";

  if (row.location) {
    const loc = document.createElement("span");
    loc.className = "meta-item";
    loc.textContent = row.location;
    meta.append(loc);
  }

  if (row.role_family) {
    const roleBadge = document.createElement("span");
    roleBadge.className = "meta-badge";
    roleBadge.textContent = row.role_family;
    meta.append(roleBadge);
  }

  if (row.ats) {
    const atsBadge = document.createElement("span");
    atsBadge.className = "meta-badge";
    atsBadge.textContent = row.ats;
    meta.append(atsBadge);
  }

  if (row.first_seen_exact === true && row.first_seen_at) {
    const seenWrap = document.createElement("span");
    seenWrap.className = "meta-item";
    seenWrap.append("First seen ");
    const seenTime = document.createElement("time");
    seenTime.dateTime = row.first_seen_at;
    seenTime.title = `First seen ${row.first_seen_at}`;
    seenTime.textContent = formatTimeAgo(row.first_seen_at, nowMs);
    seenWrap.append(seenTime);
    meta.append(seenWrap);
  }

  if (row.ats_published_at) {
    const formattedPub = formatShortDate(row.ats_published_at);
    if (formattedPub) {
      const pubWrap = document.createElement("span");
      pubWrap.className = "meta-item";
      pubWrap.append("Posted ");
      const pubTime = document.createElement("time");
      pubTime.dateTime = row.ats_published_at;
      pubTime.title = `ATS posted date: ${row.ats_published_at}`;
      pubTime.textContent = formattedPub;
      pubWrap.append(pubTime);
      meta.append(pubWrap);
    }
  }

  article.append(meta, createEligibilityLine(row, eligibility));

  const more = document.createElement("details");
  more.className = "posting-more";
  const moreSummary = document.createElement("summary");
  moreSummary.textContent = "Posting details";
  more.append(moreSummary);

  // Freshness + tag chips + expandable evidence panel
  const freshnessChip = getFreshnessChip(row, nowMs);
  const chips = extractTagChips(row);
  const showPending = row.tag_status === "pending" && chips.length === 0;
  const hasUnverified = unverifiedReasons && unverifiedReasons.length > 0;

  if (freshnessChip || chips.length > 0 || showPending || hasUnverified) {
    const chipsRow = document.createElement("div");
    chipsRow.className = "chips-row";

    const evidenceBox = document.createElement("div");
    evidenceBox.className = "evidence-box";
    evidenceBox.hidden = true;
    let activeChipKey = null;

    if (freshnessChip) {
      const freshSpan = document.createElement("span");
      freshSpan.className = `chip chip--${freshnessChip.tone} chip--freshness`;
      freshSpan.textContent = freshnessChip.label;
      chipsRow.append(freshSpan);
    }

    if (hasUnverified) {
      const unvBtn = document.createElement("button");
      unvBtn.type = "button";
      unvBtn.className = "chip chip--unverified";
      unvBtn.setAttribute("aria-expanded", "false");
      const reasonList = unverifiedReasons.join(", ");
      unvBtn.textContent = "Unverified";
      unvBtn.title = `Unverified for active filters: ${reasonList}`;
      unvBtn.addEventListener("click", () => {
        toggleEvidencePanel(chipsRow, evidenceBox, unvBtn, "__unverified__", () => {
          const head = document.createElement("div");
          head.className = "evidence-head";
          const strong = document.createElement("strong");
          strong.textContent = "Unverified eligibility";
          const src = document.createElement("span");
          src.className = "evidence-source";
          src.textContent = row.tag_status === "pending" ? "status: pending" : "missing tag";
          head.append(strong, src);

          const p = document.createElement("p");
          p.className = "evidence-quote";
          p.textContent = `No verified tag yet for: ${reasonList}. Kept visible so you don't miss potentially eligible roles — verify on the job posting.`;

          evidenceBox.replaceChildren(head, p);
        });
      });
      chipsRow.append(unvBtn);
    }

    if (showPending) {
      const pend = document.createElement("span");
      pend.className = "chip chip--pending";
      pend.textContent = "Pending tags";
      pend.title = "Automated eligibility tagging has not run on this posting yet.";
      chipsRow.append(pend);
    }

    for (const chip of chips) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `chip chip--${chip.tone}`;
      btn.setAttribute("aria-expanded", "false");
      btn.textContent = chip.label;
      btn.title = chip.ev
        ? `[${chip.src}] "${chip.ev}" (click/tap for details)`
        : `[${chip.src}] (click/tap for details)`;

      btn.addEventListener("click", () => {
        toggleEvidencePanel(chipsRow, evidenceBox, btn, chip.key, () => {
          const head = document.createElement("div");
          head.className = "evidence-head";
          const strong = document.createElement("strong");
          strong.textContent = `${chip.key.replace("_", " ")}: ${chip.label}`;
          const src = document.createElement("span");
          src.className = "evidence-source";
          src.textContent = `source: ${chip.src}`;
          head.append(strong, src);

          const quote = document.createElement("p");
          quote.className = "evidence-quote";
          quote.textContent = chip.ev ? `"${chip.ev}"` : "No quote recorded.";

          const actions = document.createElement("div");
          actions.className = "evidence-actions";
          const hint = document.createElement("span");
          hint.textContent = chip.src === "rules" ? "Set by deterministic rules" : `Set by ${chip.src}`;

          const reportChipLink = document.createElement("a");
          reportChipLink.className = "report-link";
          reportChipLink.href = buildReportIssueUrl(REPO, row, chip);
          reportChipLink.target = "_blank";
          reportChipLink.rel = "noopener noreferrer";
          reportChipLink.textContent = "Report this tag ↗";

          actions.append(hint, reportChipLink);
          evidenceBox.replaceChildren(head, quote, actions);
        });
      });
      chipsRow.append(btn);
    }

    function toggleEvidencePanel(rowEl, boxEl, buttonEl, key, renderContent) {
      const closing = activeChipKey === key && !boxEl.hidden;
      for (const b of rowEl.querySelectorAll("button[aria-expanded]")) {
        b.setAttribute("aria-expanded", "false");
      }
      if (closing) {
        boxEl.hidden = true;
        activeChipKey = null;
      } else {
        renderContent();
        boxEl.hidden = false;
        buttonEl.setAttribute("aria-expanded", "true");
        activeChipKey = key;
      }
    }

    more.append(chipsRow, evidenceBox);
  }

  // Footer actions: Save, Applied (with date), Hide, Report wrong tag
  const actions = document.createElement("div");
  actions.className = "posting-actions";

  const trackerBtns = document.createElement("div");
  trackerBtns.className = "tracker-btns";

  const isSaved = entry?.status === "saved";
  const isApplied = entry?.status === "applied";
  const isHidden = entry?.status === "hidden";

  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "action-btn";
  saveBtn.setAttribute("aria-pressed", String(isSaved));
  saveBtn.textContent = isSaved ? "Saved" : "Save";
  saveBtn.dataset.action = "save";
  saveBtn.addEventListener("click", () => {
    handleMark(row, isSaved ? null : "saved", saveBtn.dataset.action);
  });
  trackerBtns.append(saveBtn);

  const appliedBtn = document.createElement("button");
  appliedBtn.type = "button";
  appliedBtn.className = "action-btn is-applied";
  appliedBtn.setAttribute("aria-pressed", String(isApplied));
  appliedBtn.textContent = isApplied && entry.appliedAt ? `Applied (${entry.appliedAt})` : "Applied";
  appliedBtn.dataset.action = "applied";
  appliedBtn.addEventListener("click", () => {
    handleMark(row, isApplied ? null : "applied", appliedBtn.dataset.action);
  });
  trackerBtns.append(appliedBtn);

  if (isApplied && inMyList) {
    const dateWrap = document.createElement("label");
    dateWrap.className = "applied-date-wrap";
    dateWrap.append("Date:");
    const dateInput = document.createElement("input");
    dateInput.type = "date";
    dateInput.className = "applied-date-input";
    dateInput.value = entry.appliedAt || todayIsoDate();
    dateInput.setAttribute("aria-label", `Applied date for ${row.title} at ${row.company}`);
    dateInput.addEventListener("change", () => {
      if (dateInput.value) {
        state.tracker = updateEntryAppliedDate(state.tracker, row.id, dateInput.value);
        persistTracker();
        renderMyList();
      }
    });
    dateWrap.append(dateInput);
    trackerBtns.append(dateWrap);
  }

  const hideBtn = document.createElement("button");
  hideBtn.type = "button";
  hideBtn.className = "action-btn";
  hideBtn.setAttribute("aria-pressed", String(isHidden));
  hideBtn.textContent = isHidden ? "Unhide" : "Hide";
  hideBtn.dataset.action = "hide";
  hideBtn.addEventListener("click", () => {
    handleMark(row, isHidden ? null : "hidden", hideBtn.dataset.action);
  });
  trackerBtns.append(hideBtn);

  const reportLink = document.createElement("a");
  reportLink.className = "report-link";
  reportLink.href = buildReportIssueUrl(REPO, row);
  reportLink.target = "_blank";
  reportLink.rel = "noopener noreferrer";
  reportLink.textContent = "Report wrong tag";

  more.append(reportLink);
  if (!inBoardDetail) actions.append(createPostingLink(row, eligibility, closed));
  actions.append(trackerBtns);
  article.append(actions, more);

  li.append(article);
  return li;
}

function persistTracker() {
  const res = trackerStore.save(state.tracker);
  if (!res.ok) {
    state.storageOk = false;
    updateStorageWarning("Could not save to local storage — keeping changes in memory for this session.");
  }
}

function handleMark(row, nextStatus, action) {
  state.tracker = markPostingStatus(state.tracker, row, nextStatus);
  persistTracker();
  updateTrackerCountsUI();
  if (state.view === "feed") {
    applyFiltersAndRender(false);
  } else {
    renderMyList();
  }
  const view = state.view === "mylist" ? els.myListView : els.feedView;
  const replacement = view.querySelector(`article[data-id="${CSS.escape(row.id)}"] [data-action="${action}"]`);
  if (replacement) replacement.focus({ preventScroll: true });
  else if (state.view === "mylist") els.subtabs.find((button) => button.dataset.tab === state.myListTab)?.focus();
  else if (state.layout === "list") els.boardStatus.focus();
  else els.showList.focus();
}

function updateTrackerCountsUI() {
  const counts = getTrackerCounts(state.tracker);
  els.navMyListCount.textContent = String(counts.myList);
  els.tabCountActive.textContent = String(counts.myList);
  els.tabCountSaved.textContent = String(counts.saved);
  els.tabCountApplied.textContent = String(counts.applied);
  els.tabCountHidden.textContent = String(counts.hidden);
}

function renderViewVisibility() {
  const isFeed = state.view === "feed";
  els.feedView.hidden = !isFeed;
  els.myListView.hidden = isFeed;

  els.navFeed.classList.toggle("is-active", isFeed);
  els.navMyList.classList.toggle("is-active", !isFeed);
  if (isFeed) {
    els.navFeed.setAttribute("aria-current", "page");
    els.navMyList.removeAttribute("aria-current");
  } else {
    els.navMyList.setAttribute("aria-current", "page");
    els.navFeed.removeAttribute("aria-current");
    renderMyList();
  }
}

function renderMyList() {
  for (const btn of els.subtabs) {
    const active = btn.dataset.tab === state.myListTab;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  }

  const items = getMyListItems(state.tracker, state.liveById, state.myListTab);
  if (items.length === 0) {
    els.myListList.replaceChildren();
    els.emptyMyList.hidden = false;
    const labels = {
      active: "No saved or applied internships yet.",
      saved: "No saved internships.",
      applied: "No applied internships yet.",
      hidden: "No hidden internships.",
    };
    els.emptyMyListMsg.textContent = labels[state.myListTab] || labels.active;
    return;
  }

  els.emptyMyList.hidden = true;
  const frag = document.createDocumentFragment();
  const nowMs = Date.now();
  for (const item of items) {
    const posting = state.liveById.get(item.id) || preparePosting(item.row);
    frag.append(
      createPostingListItem({
        row: item.row,
        entry: item.entry,
        unverifiedReasons: getUnverifiedReasons(posting, {}, state.profile),
        eligibility: getPostingEligibility(posting, state.profile),
        closed: state.feedLoaded ? item.closed : false,
        inMyList: true,
        nowMs,
      })
    );
  }
  els.myListList.replaceChildren(frag);
}

function showMyListFeedback(message) {
  els.myListFeedback.textContent = message;
  els.myListFeedback.hidden = false;
}

function downloadFile(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function bindEvents() {
  for (const input of Object.values(els.profileFields)) input.addEventListener("change", saveProfile);

  function setLayout(layout) {
    if (state.layout === layout) return;
    state.layout = layout;
    els.showList.setAttribute("aria-pressed", String(layout === "list"));
    els.showHighlights.setAttribute("aria-pressed", String(layout === "highlights"));
    els.boardStatusWrap.hidden = layout !== "list";
    applyFiltersAndRender(true);
  }

  els.showList.addEventListener("click", () => setLayout("list"));
  els.showHighlights.addEventListener("click", () => setLayout("highlights"));
  els.boardStatus.addEventListener("change", () => {
    state.boardStatus = els.boardStatus.value;
    applyFiltersAndRender(true);
  });
  phone.addEventListener("change", () => {
    if (state.layout === "highlights") applyFiltersAndRender(false);
  });
  els.excludedSummary.addEventListener("click", () => {
    state.excludedOpen = !state.excludedOpen;
    renderExcluded();
  });
  els.showMoreExcluded.addEventListener("click", () => {
    state.excludedCount += PAGE_SIZE;
    renderExcluded();
  });
  els.shortlistLink.addEventListener("click", () => {
    if (state.view === "mylist") els.navFeed.click();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.feedLoaded) updateFamilyCounts();
  });
  els.brandLink.addEventListener("click", (e) => {
    e.preventDefault();
    state.view = "feed";
    syncUrlFromState();
    renderViewVisibility();
    applyFiltersAndRender(true);
  });

  els.navFeed.addEventListener("click", () => {
    if (state.view === "feed") return;
    state.view = "feed";
    syncUrlFromState();
    renderViewVisibility();
    applyFiltersAndRender(false);
  });

  els.navMyList.addEventListener("click", () => {
    if (state.view === "mylist") return;
    state.view = "mylist";
    els.myListFeedback.hidden = true;
    syncUrlFromState();
    renderViewVisibility();
  });

  els.backToFeedBtn.addEventListener("click", () => els.navFeed.click());

  els.retryBtn.addEventListener("click", () => {
    loadFeed();
  });

  els.toggleFiltersBtn.addEventListener("click", () => {
    const isOpen = els.filterDrawer.classList.contains("is-open");
    setFilterDrawerOpen(!isOpen);
  });

  let searchTimer = null;
  els.filterQ.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      readFiltersFromControls();
      syncUrlFromState();
      applyFiltersAndRender(true);
    }, 80);
  });

  const onFilterChange = () => {
    readFiltersFromControls();
    syncUrlFromState();
    applyFiltersAndRender(true);
  };

  els.filterForm.addEventListener("submit", (e) => {
    e.preventDefault();
    clearTimeout(searchTimer);
    onFilterChange();
  });

  els.filterRoles.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-family]");
    if (!chip) return;
    chip.setAttribute("aria-pressed", String(chip.getAttribute("aria-pressed") !== "true"));
    onFilterChange();
  });
  els.filterTerm.addEventListener("change", onFilterChange);
  els.filterAts.addEventListener("change", onFilterChange);
  els.filterYear.addEventListener("change", onFilterChange);
  els.filterDegree.addEventListener("change", onFilterChange);
  els.filterUs.addEventListener("change", onFilterChange);
  els.filterNoCit.addEventListener("change", onFilterChange);
  els.filterNoSpon.addEventListener("change", onFilterChange);
  els.filterNew24h.addEventListener("change", onFilterChange);
  els.filterSinceVisit.addEventListener("change", onFilterChange);
  els.filterOlder.addEventListener("change", onFilterChange);

  els.toggleShowHidden.addEventListener("change", () => {
    state.showHiddenInFeed = els.toggleShowHidden.checked;
    applyFiltersAndRender(true);
  });

  const resetAllFilters = () => {
    state.filters = cloneDefaultFilters();
    state.boardStatus = "";
    els.boardStatus.value = "";
    syncControlsFromFilters();
    syncUrlFromState();
    applyFiltersAndRender(true);
  };

  els.resetFiltersBtn.addEventListener("click", resetAllFilters);
  els.emptyResetBtn.addEventListener("click", resetAllFilters);

  els.copyLinkBtn.addEventListener("click", async () => {
    syncUrlFromState();
    const url = window.location.href;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(url);
        els.copyLinkBtn.textContent = "Copied!";
        setTimeout(() => {
          els.copyLinkBtn.textContent = "Copy filter link";
        }, 1600);
        return;
      }
    } catch {
      // Fallback below
    }
    els.copyLinkBtn.textContent = "Link in address bar";
    setTimeout(() => {
      els.copyLinkBtn.textContent = "Copy filter link";
    }, 1800);
  });

  els.showMoreBtn.addEventListener("click", () => {
    const prev = Math.min(state.visibleCount, state.filtered.length);
    state.visibleCount = Math.min(state.visibleCount + PAGE_SIZE, state.filtered.length);
    renderBoardRows(prev, state.visibleCount, false);
    updateFeedStatusAndPagination();
  });

  for (const btn of els.subtabs) {
    btn.addEventListener("click", () => {
      state.myListTab = btn.dataset.tab || "active";
      renderMyList();
    });
  }

  els.exportJsonBtn.addEventListener("click", () => {
    const json = exportTrackerJson(state.tracker);
    const filename = `internharness-my-list-${todayIsoDate()}.json`;
    downloadFile(filename, json, "application/json;charset=utf-8");
    showMyListFeedback(`Exported ${Object.keys(state.tracker).length} tracked entries as ${filename}.`);
  });

  els.exportCsvBtn.addEventListener("click", () => {
    const items = getMyListItems(state.tracker, state.liveById, "active");
    const csv = exportMyListCsv(items);
    const filename = `internharness-my-list-${todayIsoDate()}.csv`;
    downloadFile(filename, csv, "text/csv;charset=utf-8");
    showMyListFeedback(`Exported ${items.length} saved/applied postings as ${filename}.`);
  });

  els.importJsonInput.addEventListener("change", async () => {
    const file = els.importJsonInput.files && els.importJsonInput.files[0];
    els.importJsonInput.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = parseTrackerImportJson(text);
      if (!parsed.ok) {
        showMyListFeedback(`Import failed: ${parsed.error}`);
        return;
      }
      const merged = mergeTrackerEntries(state.tracker, parsed.entries);
      state.tracker = merged.entries;
      persistTracker();
      updateTrackerCountsUI();
      renderMyList();
      showMyListFeedback(
        `Imported ${parsed.count} entries (${merged.added} added, ${merged.updated} updated).`
      );
    } catch {
      showMyListFeedback("Import failed: could not read the selected file.");
    }
  });

  window.addEventListener("popstate", () => {
    const parsed = searchParamsToState(window.location.search);
    state.filters = parsed.filters;
    state.view = parsed.view;
    syncControlsFromFilters();
    renderViewVisibility();
    applyFiltersAndRender(true);
  });
}

init();
