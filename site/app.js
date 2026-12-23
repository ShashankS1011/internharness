import {
  CATEGORIES,
  PAGE_SIZE,
  US_STATES,
  WORK_MODE_LABELS,
  buildReportIssueUrl,
  cleanPreferences,
  cloneDefaultFilters,
  countActiveFilters,
  countSheetFilters,
  createTrackerStore,
  exportMyListCsv,
  exportTrackerJson,
  extractFilterOptions,
  extractTagChips,
  filterPostings,
  filtersToSearchParams,
  formatPostedAge,
  formatTerm,
  formatTimeAgo,
  getAppliedIds,
  getFreshnessChip,
  getHiddenIds,
  getMyListItems,
  getPostingEligibility,
  getTrackerCounts,
  getUnverifiedReasons,
  groupIdenticalListings,
  isNewToday,
  loadPreferences,
  markPostingStatus,
  mergeTrackerEntries,
  parseSearchQuery,
  parseTrackerImportJson,
  preparePosting,
  preparePostings,
  safeHttpUrl,
  savePreferences,
  searchParamsToState,
  shouldShowOnboarding,
  splitBoardPostings,
  summarizeBoards,
  summarizeExclusions,
  summarizePreferences,
  todayIsoDate,
  updateEntryAppliedDate,
} from "./lib.js";

const REPO = "arnoldokoye/internharness";
const FEED_URL = "feed/site_v1.json";
const phone = window.matchMedia("(max-width: 640px)");

const CATEGORY_BLURBS = {
  Software: "SWE, backend, frontend, mobile, full stack",
  Data: "Data science, analytics, data engineering, BI",
  "AI/ML": "Machine learning, LLMs, computer vision, research",
  Product: "PM, technical PM, UX & product design",
  Quant: "Quantitative research, trading & dev",
  "IT & Security": "Cloud, DevOps, SRE, cybersecurity, IT",
  "Hardware & Embedded": "Embedded, firmware, EE, robotics, silicon",
};

const POPULAR_STATES = [
  "CA", "NY", "WA", "TX", "MA", "IL", "VA", "NC", "PA", "GA", "CO", "NJ", "DC", "FL", "MI", "OH", "MD", "AZ", "MN", "OR",
];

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
  totalRows: 0,
  liveById: new Map(),
  filtered: [],
  todayItems: [],
  earlierItems: [],
  excluded: [],
  excludedCount: PAGE_SIZE,
  excludedOpen: false,
  todayExpanded: false,
  visibleCount: PAGE_SIZE,
  profile: cleanPreferences(),
  preferencesCompleted: false,
  justFinishedOnboarding: false,
  filters: cloneDefaultFilters(),
  userChoseSort: false,
  view: "feed",
  myListTab: "active",
  showHiddenInFeed: false,
  tracker: {},
  storageOk: true,
  feedLoaded: false,
  feedError: null,
  onboardingOpen: false,
  onboardingStep: 0,
  onboardingDraft: cleanPreferences(),
  onboardingReturnFocus: null,
  statePickerQuery: "",
};

const els = {
  brandLink: document.getElementById("brand-link"),
  repoFooterLink: document.getElementById("repo-footer-link"),
  editPrefsBtn: document.getElementById("edit-prefs-btn"),
  prefsPillText: document.getElementById("prefs-pill-text"),
  navFeed: document.getElementById("nav-feed"),
  navMyList: document.getElementById("nav-mylist"),
  navMyListCount: document.getElementById("nav-mylist-count"),
  actionsMenu: document.getElementById("actions-menu"),
  copyLinkBtn: document.getElementById("copy-link-btn"),
  showHiddenWrap: document.getElementById("show-hidden-wrap"),
  toggleShowHidden: document.getElementById("toggle-show-hidden"),
  showHiddenText: document.getElementById("show-hidden-text"),
  menuExportJson: document.getElementById("menu-export-json"),
  menuExportCsv: document.getElementById("menu-export-csv"),
  menuImportJson: document.getElementById("menu-import-json"),
  shortlistLink: document.getElementById("shortlist-link"),

  storageWarning: document.getElementById("storage-warning"),
  errorBanner: document.getElementById("error-banner"),
  errorTitle: document.getElementById("error-title"),
  errorDetail: document.getElementById("error-detail"),
  retryBtn: document.getElementById("retry-btn"),

  feedView: document.getElementById("feed-view"),
  boardCount: document.getElementById("board-count"),
  filterForm: document.getElementById("filter-form"),
  filterQ: document.getElementById("filter-q"),
  feedMeta: document.getElementById("feed-meta"),
  searchHint: document.getElementById("search-hint"),

  quickRemote: document.getElementById("quick-remote"),
  quickWeek: document.getElementById("quick-week"),
  quickHideApplied: document.getElementById("quick-hide-applied"),
  sortNewest: document.getElementById("sort-newest"),
  sortBest: document.getElementById("sort-best"),
  toggleFiltersBtn: document.getElementById("toggle-filters-btn"),
  activeFilterBadge: document.getElementById("active-filter-badge"),
  resetFiltersBtn: document.getElementById("reset-filters-btn"),

  filterSheet: document.getElementById("more-filters-sheet"),
  closeFiltersBtn: document.getElementById("close-filters-btn"),
  sheetResetBtn: document.getElementById("sheet-reset-btn"),
  filterPosted: document.getElementById("filter-posted"),
  filterMode: document.getElementById("filter-mode"),
  filterState: document.getElementById("filter-state"),
  filterTerm: document.getElementById("filter-term"),
  filterCategories: document.getElementById("filter-categories"),

  resultsStatus: document.getElementById("results-status"),
  todayStrip: document.getElementById("today-strip"),
  todayCount: document.getElementById("today-count"),
  todayToggleBtn: document.getElementById("today-toggle-btn"),
  todayList: document.getElementById("today-list"),
  postingList: document.getElementById("posting-list"),

  emptyFeed: document.getElementById("empty-feed"),
  emptyFeedMsg: document.getElementById("empty-feed-msg"),
  emptyOlderBtn: document.getElementById("empty-older-btn"),
  emptyResetBtn: document.getElementById("empty-reset-btn"),
  pagination: document.getElementById("pagination"),
  paginationInfo: document.getElementById("pagination-info"),
  showMoreBtn: document.getElementById("show-more-btn"),
  showOlderBtn: document.getElementById("show-older-btn"),

  excludedGroup: document.getElementById("excluded-group"),
  excludedSummary: document.getElementById("excluded-summary"),
  excludedContent: document.getElementById("excluded-content"),
  excludedPostings: document.getElementById("excluded-postings"),
  showMoreExcluded: document.getElementById("show-more-excluded"),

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

  onboardingOverlay: document.getElementById("onboarding-overlay"),
  onboardingDots: Array.from(document.querySelectorAll("#onboarding-dots .progress-dot")),
  onboardingStepLabel: document.getElementById("onboarding-step-label"),
  onboardingSkip: document.getElementById("onboarding-skip"),
  onboardingTitle: document.getElementById("onboarding-title"),
  onboardingSubtitle: document.getElementById("onboarding-subtitle"),
  onboardingContent: document.getElementById("onboarding-content"),
  onboardingBack: document.getElementById("onboarding-back"),
  onboardingNext: document.getElementById("onboarding-next"),
};

function init() {
  els.repoFooterLink.href = `https://github.com/${REPO}`;

  const loadedTracker = trackerStore.load();
  state.tracker = loadedTracker.entries;
  state.storageOk = loadedTracker.storageOk;

  const loadedPrefs = loadPreferences(storage);
  state.profile = loadedPrefs.profile;
  state.preferencesCompleted = loadedPrefs.completed;
  if (!loadedPrefs.ok) state.storageOk = false;

  updateStorageWarning();
  updatePreferencesPill();

  const urlState = searchParamsToState(window.location.search);
  state.filters = urlState.filters;
  state.view = urlState.view;
  if (state.filters.q && !new URLSearchParams(window.location.search).get("sort")) {
    state.filters.sort = "best";
  }

  renderCategorySheetChips();
  bindEvents();
  syncControlsFromFilters();
  updateTrackerCountsUI();
  renderViewVisibility();

  if (shouldShowOnboarding(loadedPrefs, window.location.search)) {
    openOnboarding(null);
  }

  loadFeed();
}

function updateStorageWarning(customMsg = "") {
  if (customMsg) {
    els.storageWarning.textContent = customMsg;
    els.storageWarning.hidden = false;
    return;
  }
  if (!state.storageOk) {
    els.storageWarning.textContent = "Local storage is unavailable — your choices will last for this session only.";
    els.storageWarning.hidden = false;
  } else {
    els.storageWarning.hidden = true;
  }
}

function updatePreferencesPill() {
  const summary = summarizePreferences(state.profile);
  els.prefsPillText.textContent = summary;
  els.editPrefsBtn.title = summary === "Edit preferences" ? "Set your internship preferences" : `Edit preferences (${summary})`;
}

function hasAnyPreferences(profile = state.profile) {
  return Boolean(
    profile.categories.length > 0 ||
    profile.gradYear ||
    profile.degree ||
    profile.visa ||
    profile.where !== "anywhere"
  );
}

function setFilterSheetOpen(open) {
  els.filterSheet.hidden = !open;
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
    state.totalRows = groupIdenticalListings(state.prepared.map((posting) => ({ posting }))).length;
    state.liveById = new Map();
    for (const p of state.prepared) {
      state.liveById.set(p.id, p);
    }
    state.feedLoaded = true;
    state.feedError = null;

    populateDynamicFilterOptions();
    renderFeedMeta();
    syncControlsFromFilters();
    applyFiltersAndRender(true);
    if (state.onboardingOpen) {
      updateOnboardingNextLabel();
    }
    if (state.view === "mylist") {
      renderMyList();
    }
  } catch (err) {
    state.feedError = err && err.message ? err.message : "Network error while loading feed.";
    els.errorBanner.hidden = false;
    els.errorTitle.textContent = "Could not load the internship feed.";
    els.errorDetail.textContent = `${state.feedError} Check that ${FEED_URL} is reachable and retry. Your saved list is still available in My list.`;
    state.totalRows = 0;
    els.feedMeta.textContent = "Feed unavailable";
    els.resultsStatus.textContent = "Unable to display live postings.";
    state.feedLoaded = false;
    els.todayStrip.hidden = true;
    els.postingList.replaceChildren();
    els.excludedGroup.hidden = true;
    els.boardCount.textContent = "";
    els.pagination.hidden = true;
    els.emptyFeed.hidden = true;
  }
}

function renderFeedMeta() {
  const nowMs = Date.now();
  const newToday = groupIdenticalListings(state.prepared.map((posting) => ({ posting })))
    .filter((group) => group.listings.some(({ posting }) => isNewToday(posting, nowMs)))
    .length;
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
  els.feedMeta.append(" · US tech roles");

  els.boardCount.textContent = boards.total > 0
    ? ` Checked ${boards.ok.toLocaleString()} of ${boards.total.toLocaleString()} boards.`
    : "";
  els.boardCount.title = boards.byAts.map(({ ats, ok, total }) => `${ats}: ${ok}/${total}`).join(", ");
}

function renderCategorySheetChips() {
  const frag = document.createDocumentFragment();
  for (const cat of CATEGORIES) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "category-chip";
    btn.dataset.category = cat;
    btn.setAttribute("aria-pressed", "false");
    btn.textContent = cat;
    frag.append(btn);
  }
  els.filterCategories.replaceChildren(frag);
}

function populateDynamicFilterOptions() {
  const opts = extractFilterOptions(state.prepared);

  const allStates = Array.from(new Set([
    ...opts.states,
    ...(state.filters.state ? [state.filters.state] : []),
  ])).sort((a, b) => (US_STATES[a] || a).localeCompare(US_STATES[b] || b));
  populateSelect(
    els.filterState,
    "All US states",
    allStates.map((code) => ({ value: code, label: `${US_STATES[code] || code} (${code})` }))
  );

  const allTerms = Array.from(new Set([
    ...opts.terms,
    ...(state.filters.term ? [state.filters.term] : []),
  ])).sort();
  populateSelect(
    els.filterTerm,
    "All terms",
    allTerms.map((t) => ({ value: t, label: formatTerm(t) }))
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
  els.filterPosted.value = state.filters.postedWithin || (state.filters.includeOlder ? "120" : "");
  els.filterMode.value = state.filters.workMode;
  els.filterState.value = state.filters.state;
  els.filterTerm.value = state.filters.term;

  els.quickRemote.setAttribute("aria-pressed", String(state.filters.workMode === "remote"));
  els.quickWeek.setAttribute("aria-pressed", String(Boolean(state.filters.thisWeek || state.filters.postedWithin === "7")));
  els.quickHideApplied.setAttribute("aria-pressed", String(Boolean(state.filters.hideApplied)));

  const isBest = state.filters.sort === "best";
  els.sortNewest.setAttribute("aria-pressed", String(!isBest));
  els.sortBest.setAttribute("aria-pressed", String(isBest));

  for (const chip of els.filterCategories.querySelectorAll("[data-category]")) {
    chip.setAttribute("aria-pressed", String(state.filters.categories.includes(chip.dataset.category)));
  }

  const sheetCount = countSheetFilters(state.filters);
  els.activeFilterBadge.hidden = sheetCount === 0;
  els.activeFilterBadge.textContent = String(sheetCount);

  const totalActive = countActiveFilters(state.filters);
  els.resetFiltersBtn.hidden = totalActive === 0;
}

function computeBoardResults(profile = state.profile, filters = state.filters) {
  const hiddenIds = getHiddenIds(state.tracker);
  const appliedIds = getAppliedIds(state.tracker);
  const matched = filterPostings(state.prepared, {
    ...filters,
    classYear: "",
    degree: "",
    hideCitizenOnly: false,
    hideNoSponsorship: false,
  }, {
    nowMs: Date.now(),
    hiddenIds,
    appliedIds,
    includeHidden: state.showHiddenInFeed,
    profile,
  });
  const board = splitBoardPostings(matched, state.tracker, "", profile, filters);
  return {
    visible: groupIdenticalListings(board.visible),
    excluded: groupIdenticalListings(board.excluded),
  };
}

function groupIsNewToday(item, nowMs) {
  const listings = item.listings || [{ posting: item.posting }];
  return listings.some(({ posting }) => isNewToday(posting, nowMs));
}

function countOlderAvailable() {
  if (state.filters.includeOlder || state.filters.postedWithin === "120" || state.filters.thisWeek) {
    return 0;
  }
  const olderFilters = { ...state.filters, includeOlder: true, postedWithin: "120" };
  const olderVisible = computeBoardResults(state.profile, olderFilters).visible.length;
  return Math.max(0, olderVisible - state.filtered.length);
}

function applyFiltersAndRender(resetPage = true) {
  if (!state.feedLoaded) return;
  const nowMs = Date.now();
  const parsedQuery = parseSearchQuery(state.filters.q);

  if (parsedQuery.hint) {
    els.searchHint.textContent = parsedQuery.hint;
    els.searchHint.hidden = false;
  } else {
    els.searchHint.hidden = true;
    els.searchHint.textContent = "";
  }

  const { visible, excluded } = computeBoardResults(state.profile, state.filters);
  state.filtered = visible;
  state.excluded = excluded;

  if (resetPage) {
    state.visibleCount = PAGE_SIZE;
    state.excludedCount = PAGE_SIZE;
    state.excludedOpen = false;
    state.todayExpanded = false;
  }

  // Split today's postings into the "Posted today" strip when sorting newest-first.
  const useTodayStrip = state.filters.sort !== "best";
  if (useTodayStrip) {
    const today = [];
    const earlier = [];
    for (const item of visible) {
      if (groupIsNewToday(item, nowMs)) today.push(item);
      else earlier.push(item);
    }
    state.todayItems = today;
    state.earlierItems = earlier;
  } else {
    state.todayItems = [];
    state.earlierItems = visible;
  }

  renderTodayStrip(nowMs);
  renderEarlierGrid(nowMs);
  renderExcluded();
  updateFeedStatusAndPagination();
}

function renderTodayStrip(nowMs) {
  const today = state.todayItems;
  if (today.length === 0) {
    els.todayStrip.hidden = true;
    els.todayList.replaceChildren();
    return;
  }
  els.todayStrip.hidden = false;
  els.todayCount.textContent = `${today.length.toLocaleString()} ${today.length === 1 ? "role" : "roles"}`;
  const collapsedLimit = phone.matches ? 2 : 6;
  const limit = state.todayExpanded ? today.length : Math.min(collapsedLimit, today.length);

  if (today.length > collapsedLimit) {
    els.todayToggleBtn.hidden = false;
    els.todayToggleBtn.textContent = state.todayExpanded
      ? "Show fewer"
      : `Show all ${today.length.toLocaleString()} posted today`;
  } else {
    els.todayToggleBtn.hidden = true;
  }

  const frag = document.createDocumentFragment();
  for (let i = 0; i < limit; i++) {
    frag.append(createFeedCard(today[i], nowMs));
  }
  els.todayList.replaceChildren(frag);
}

function renderEarlierGrid(nowMs) {
  const list = state.earlierItems;
  const shown = Math.min(state.visibleCount, list.length);
  const frag = document.createDocumentFragment();
  for (let i = 0; i < shown; i++) {
    frag.append(createFeedCard(list[i], nowMs));
  }
  els.postingList.replaceChildren(frag);
}

function updateFeedStatusAndPagination() {
  const total = state.totalRows;
  const matched = state.filtered.length;
  const hiddenCount = getTrackerCounts(state.tracker).hidden;

  if (hiddenCount > 0) {
    els.showHiddenWrap.hidden = false;
    els.showHiddenText.textContent = `Show hidden (${hiddenCount})`;
    els.toggleShowHidden.checked = state.showHiddenInFeed;
  } else {
    els.showHiddenWrap.hidden = true;
    state.showHiddenInFeed = false;
  }

  const personalized = state.justFinishedOnboarding || hasAnyPreferences(state.profile);
  const canExtendOlder = !state.filters.includeOlder && state.filters.postedWithin !== "120" && !state.filters.thisWeek;
  const olderExtra = canExtendOlder ? countOlderAvailable() : 0;

  if (matched === 0) {
    els.resultsStatus.textContent = personalized
      ? "Showing 0 roles for you"
      : `0 of ${total.toLocaleString()} roles match`;
    els.emptyFeed.hidden = false;
    if (state.excluded.length > 0) {
      els.emptyFeedMsg.textContent = "No matching roles meet your work authorization or class settings.";
    } else if (total === 0) {
      els.emptyFeedMsg.textContent = "No open US tech postings in the feed right now.";
    } else {
      els.emptyFeedMsg.textContent = "No postings match your current search and filters.";
    }
    els.emptyOlderBtn.hidden = !(canExtendOlder && olderExtra > 0);
    if (olderExtra > 0) {
      els.emptyOlderBtn.textContent = `Show ${olderExtra.toLocaleString()} older roles (up to 120 days)`;
    }
    els.emptyResetBtn.hidden = countActiveFilters(state.filters) === 0;
    els.pagination.hidden = true;
    return;
  }

  els.emptyFeed.hidden = true;
  if (personalized && countActiveFilters(state.filters) === 0) {
    els.resultsStatus.textContent = `Showing ${matched.toLocaleString()} ${matched === 1 ? "role" : "roles"} for you`;
  } else if (matched === total) {
    els.resultsStatus.textContent = `${matched.toLocaleString()} open US tech roles`;
  } else {
    els.resultsStatus.textContent = `Showing ${matched.toLocaleString()} of ${total.toLocaleString()} roles`;
  }

  const shownEarlier = Math.min(state.visibleCount, state.earlierItems.length);
  const remaining = state.earlierItems.length - shownEarlier;
  const showMoreVisible = remaining > 0;
  const showOlderVisible = canExtendOlder;

  if (showMoreVisible || showOlderVisible) {
    els.pagination.hidden = false;
    const totalShown = state.todayItems.length + shownEarlier;
    els.paginationInfo.textContent = showMoreVisible
      ? `Showing ${totalShown.toLocaleString()} of ${matched.toLocaleString()} roles`
      : `Showing all ${matched.toLocaleString()} roles from the last ${state.filters.postedWithin || 45} days`;
    els.showMoreBtn.hidden = !showMoreVisible;
    if (showMoreVisible) {
      els.showMoreBtn.textContent = `Show ${Math.min(PAGE_SIZE, remaining)} more`;
    }
    els.showOlderBtn.hidden = !showOlderVisible;
    if (showOlderVisible) {
      els.showOlderBtn.textContent = olderExtra > 0
        ? `Show ${olderExtra.toLocaleString()} older roles (up to 120 days)`
        : "Show older roles (up to 120 days)";
    }
  } else {
    els.pagination.hidden = true;
  }
}

function createFeedCard(item, nowMs = Date.now()) {
  const { posting, eligibility } = item;
  return createPostingListItem({
    posting,
    row: posting.raw,
    entry: state.tracker[posting.id] || null,
    unverifiedReasons: getUnverifiedReasons(posting, state.filters, state.profile),
    eligibility,
    closed: false,
    inMyList: false,
    nowMs,
    groupedListings: item.listings || null,
    listingCount: item.count || 1,
    newToday: groupIsNewToday(item, nowMs),
  });
}

function createGroupedListingLinks(groupedListings, listingCount) {
  if (!groupedListings || listingCount < 2) return null;
  const details = document.createElement("details");
  details.className = "posting-more grouped-listing-links";
  const summary = document.createElement("summary");
  summary.textContent = `All ${listingCount.toLocaleString()} listing links`;
  details.append(summary);

  const links = document.createElement("div");
  links.className = "chips-row";
  groupedListings.forEach((listing, index) => {
    const row = listing.posting?.raw || listing.row || listing;
    const safeUrl = safeHttpUrl(row.url);
    if (!safeUrl) {
      const unavailable = document.createElement("span");
      unavailable.className = "chip chip--pending";
      unavailable.textContent = `Listing ${index + 1} unavailable`;
      links.append(unavailable);
      return;
    }
    const link = document.createElement("a");
    link.className = "chip";
    link.href = safeUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = `Listing ${index + 1} ↗`;
    link.setAttribute(
      "aria-label",
      `Listing ${index + 1} of ${listingCount}: ${row.title || "Untitled role"} at ${row.company || "Unknown company"}`
    );
    links.append(link);
  });
  details.append(links);
  return details;
}

function renderExcluded() {
  const count = state.excluded.length;
  els.excludedGroup.hidden = !count;
  els.excludedSummary.textContent = count ? `${count.toLocaleString()} hidden · ${summarizeExclusions(state.excluded)}` : "";
  els.excludedSummary.setAttribute("aria-expanded", String(state.excludedOpen));
  els.excludedContent.hidden = !state.excludedOpen;
  const nowMs = Date.now();
  const cards = state.excludedOpen ? state.excluded.slice(0, state.excludedCount).map((item) => createFeedCard(item, nowMs)) : [];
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
  const canApply = !closed && eligibility?.tone !== "excluded";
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

function createPostingListItem({
  posting,
  row,
  entry,
  unverifiedReasons,
  eligibility,
  closed,
  inMyList,
  nowMs,
  groupedListings = null,
  listingCount = 1,
  newToday = null,
}) {
  const li = document.createElement("li");
  const article = document.createElement("article");
  article.className = "posting-card";
  if (entry && entry.status === "hidden" && !inMyList) {
    article.classList.add("is-hidden-row");
  }
  article.dataset.id = row.id;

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

  if (!closed && posting && (newToday ?? isNewToday(posting, nowMs))) {
    const badge = document.createElement("span");
    badge.className = "new-today-badge";
    badge.textContent = "New today";
    companyRow.append(badge);
  }

  if (closed) {
    const closedBadge = document.createElement("span");
    closedBadge.className = "closed-badge";
    closedBadge.textContent = "Closed";
    closedBadge.title = "No longer present in the live feed; showing your saved copy.";
    companyRow.append(closedBadge);
  }

  const titleEl = document.createElement("h3");
  titleEl.className = "posting-title";
  titleEl.textContent = row.title || "Untitled role";

  heading.append(companyRow, titleEl);
  top.append(heading);
  article.append(top);

  const meta = document.createElement("div");
  meta.className = "posting-meta";

  if (row.location) {
    const loc = document.createElement("span");
    loc.className = "meta-item";
    loc.textContent = row.location;
    meta.append(loc);
  }

  if (listingCount > 1) {
    const countBadge = document.createElement("span");
    countBadge.className = "meta-badge";
    countBadge.textContent = `${listingCount.toLocaleString()} listings`;
    meta.append(countBadge);
  }

  const category = row.category || posting?.category || row.role_family;
  if (category) {
    const catBadge = document.createElement("span");
    catBadge.className = "meta-badge";
    catBadge.textContent = category;
    meta.append(catBadge);
  }

  if (posting?.workMode && WORK_MODE_LABELS[posting.workMode]) {
    const modeBadge = document.createElement("span");
    modeBadge.className = "meta-badge";
    modeBadge.textContent = WORK_MODE_LABELS[posting.workMode];
    meta.append(modeBadge);
  }

  const postedAge = formatPostedAge(posting || row, nowMs);
  if (postedAge) {
    const ageWrap = document.createElement("span");
    ageWrap.className = "meta-item";
    const time = document.createElement("time");
    if (Number.isFinite(posting?.sortMs)) {
      time.dateTime = new Date(posting.sortMs).toISOString();
    }
    time.textContent = postedAge;
    ageWrap.append(time);
    meta.append(ageWrap);
  }

  article.append(meta);
  if (eligibility) article.append(createEligibilityLine(row, eligibility));

  const more = document.createElement("details");
  more.className = "posting-more";
  const moreSummary = document.createElement("summary");
  moreSummary.textContent = "Posting details";
  more.append(moreSummary);

  const freshnessChip = getFreshnessChip(posting || row, nowMs);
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
      unvBtn.title = `Unverified for your preferences: ${reasonList}`;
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
  actions.append(createPostingLink(row, eligibility, closed), trackerBtns);
  article.append(actions);
  const groupedLinks = createGroupedListingLinks(groupedListings, listingCount);
  if (groupedLinks) article.append(groupedLinks);
  article.append(more);

  li.append(article);
  return li;
}

/* --- Onboarding (4-step interactive flow) --- */

function openOnboarding(triggerEl) {
  state.onboardingOpen = true;
  state.onboardingStep = 0;
  state.onboardingDraft = cleanPreferences(state.profile);
  state.onboardingReturnFocus = triggerEl || els.editPrefsBtn;
  state.statePickerQuery = "";
  els.onboardingOverlay.hidden = false;
  document.body.classList.add("modal-open");
  renderOnboardingStep();
}

function closeOnboarding({ save = false, skip = false } = {}) {
  if (save) {
    state.profile = cleanPreferences(state.onboardingDraft);
    state.preferencesCompleted = true;
    state.justFinishedOnboarding = true;
    if (!savePreferences(storage, state.profile, { completed: true })) {
      state.storageOk = false;
      updateStorageWarning();
    }
  } else if (skip) {
    state.preferencesCompleted = true;
    if (!savePreferences(storage, state.profile, { completed: true })) {
      state.storageOk = false;
      updateStorageWarning();
    }
  }
  state.onboardingOpen = false;
  els.onboardingOverlay.hidden = true;
  document.body.classList.remove("modal-open");
  updatePreferencesPill();
  if (state.feedLoaded) {
    applyFiltersAndRender(true);
  }
  if (state.onboardingReturnFocus && typeof state.onboardingReturnFocus.focus === "function") {
    state.onboardingReturnFocus.focus();
  }
}

function updateOnboardingNextLabel() {
  if (state.onboardingStep < 3) {
    els.onboardingNext.textContent = "Next";
    return;
  }
  if (state.feedLoaded) {
    const previewCount = computeBoardResults(state.onboardingDraft, state.filters).visible.length;
    els.onboardingNext.textContent = `Show ${previewCount.toLocaleString()} ${previewCount === 1 ? "role" : "roles"} for you`;
  } else {
    els.onboardingNext.textContent = "Show my roles";
  }
}

function renderOnboardingStep() {
  const step = state.onboardingStep;
  els.onboardingStepLabel.textContent = `Step ${step + 1} of 4`;
  els.onboardingBack.hidden = step === 0;
  for (let i = 0; i < els.onboardingDots.length; i++) {
    const dot = els.onboardingDots[i];
    dot.classList.toggle("is-active", i === step);
    dot.classList.toggle("is-done", i < step);
    if (i === step) dot.setAttribute("aria-current", "step");
    else dot.removeAttribute("aria-current");
  }

  const draft = state.onboardingDraft;
  const content = els.onboardingContent;
  content.replaceChildren();

  if (step === 0) {
    els.onboardingTitle.textContent = "What roles are you looking for?";
    els.onboardingSubtitle.textContent = "Pick as many as you want, or leave blank to see all US tech internships.";
    const grid = document.createElement("div");
    grid.className = "ob-role-grid";
    for (const cat of CATEGORIES) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ob-chip-card";
      const active = draft.categories.includes(cat);
      btn.setAttribute("aria-pressed", String(active));
      const strong = document.createElement("strong");
      strong.textContent = cat;
      const sub = document.createElement("span");
      sub.textContent = CATEGORY_BLURBS[cat] || "";
      btn.append(strong, sub);
      btn.addEventListener("click", () => {
        const idx = draft.categories.indexOf(cat);
        if (idx === -1) draft.categories.push(cat);
        else draft.categories.splice(idx, 1);
        btn.setAttribute("aria-pressed", String(draft.categories.includes(cat)));
      });
      grid.append(btn);
    }
    content.append(grid);
  } else if (step === 1) {
    els.onboardingTitle.textContent = "What's your graduation class?";
    els.onboardingSubtitle.textContent = "We use this to hide roles that explicitly require a different year or degree.";

    const yrSection = document.createElement("div");
    const yrLabel = document.createElement("p");
    yrLabel.className = "ob-section-label";
    yrLabel.textContent = "Graduation year";
    const yrRow = document.createElement("div");
    yrRow.className = "ob-pill-row";
    const baseYear = Math.max(2026, new Date().getFullYear());
    const years = [
      { value: "", label: "Any year" },
      ...Array.from({ length: 5 }, (_, i) => ({ value: String(baseYear + i), label: String(baseYear + i) })),
    ];
    for (const item of years) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ob-pill";
      btn.setAttribute("aria-pressed", String(draft.gradYear === item.value));
      btn.textContent = item.label;
      btn.addEventListener("click", () => {
        draft.gradYear = item.value;
        for (const b of yrRow.querySelectorAll("button")) b.setAttribute("aria-pressed", "false");
        btn.setAttribute("aria-pressed", "true");
      });
      yrRow.append(btn);
    }
    yrSection.append(yrLabel, yrRow);

    const degSection = document.createElement("div");
    const degLabel = document.createElement("p");
    degLabel.className = "ob-section-label";
    degLabel.textContent = "Degree level";
    const degRow = document.createElement("div");
    degRow.className = "ob-pill-row";
    const degrees = [
      { value: "", label: "Any degree" },
      { value: "bachelors", label: "Bachelor's" },
      { value: "masters", label: "Master's" },
      { value: "phd", label: "PhD" },
    ];
    for (const item of degrees) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ob-pill";
      btn.setAttribute("aria-pressed", String(draft.degree === item.value));
      btn.textContent = item.label;
      btn.addEventListener("click", () => {
        draft.degree = item.value;
        for (const b of degRow.querySelectorAll("button")) b.setAttribute("aria-pressed", "false");
        btn.setAttribute("aria-pressed", "true");
      });
      degRow.append(btn);
    }
    degSection.append(degLabel, degRow);
    content.append(yrSection, degSection);
  } else if (step === 2) {
    els.onboardingTitle.textContent = "Work authorization in the US";
    els.onboardingSubtitle.textContent = "Saved only in your browser. Roles that don't mention visa rules stay visible.";
    const list = document.createElement("div");
    list.className = "ob-choice-list";
    const options = [
      { value: "citizen-permanent", label: "US citizen or permanent resident", desc: "Eligible for roles without visa sponsorship" },
      { value: "opt-cpt", label: "F-1 student (CPT/OPT)", desc: "Hides US-citizen-only roles and flags visa notes" },
      { value: "sponsorship", label: "Need sponsorship", desc: "Hides roles that explicitly state no visa sponsorship" },
      { value: "", label: "Not sure", desc: "Show all roles without hiding by work authorization" },
    ];
    for (const opt of options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ob-chip-card";
      btn.setAttribute("aria-pressed", String(draft.visa === opt.value));
      const strong = document.createElement("strong");
      strong.textContent = opt.label;
      const desc = document.createElement("span");
      desc.textContent = opt.desc;
      btn.append(strong, desc);
      btn.addEventListener("click", () => {
        draft.visa = opt.value;
        for (const b of list.querySelectorAll("button")) b.setAttribute("aria-pressed", "false");
        btn.setAttribute("aria-pressed", "true");
      });
      list.append(btn);
    }
    content.append(list);
  } else {
    els.onboardingTitle.textContent = "Where in the US?";
    els.onboardingSubtitle.textContent = "Every role on InternHarness is already US-only.";
    const list = document.createElement("div");
    list.className = "ob-choice-list";
    const whereOpts = [
      { value: "anywhere", label: "Anywhere in the US", desc: "Show roles in all 50 states, DC, and US remote" },
      { value: "states", label: "Pick states", desc: "Choose one or more states you want to work in" },
      { value: "remote", label: "Remote only", desc: "Only show remote US internships" },
    ];

    const statePicker = document.createElement("div");
    statePicker.className = "ob-state-picker";
    statePicker.hidden = draft.where !== "states";

    const searchInput = document.createElement("input");
    searchInput.type = "search";
    searchInput.className = "ob-state-search";
    searchInput.placeholder = "Filter states (e.g. New York, CA)";
    searchInput.value = state.statePickerQuery;
    searchInput.setAttribute("aria-label", "Filter US states");

    const stateGrid = document.createElement("div");
    stateGrid.className = "ob-state-grid";

    const orderedStates = [
      ...POPULAR_STATES,
      ...Object.keys(US_STATES).filter((s) => !POPULAR_STATES.includes(s)).sort(),
    ];

    function renderStateChips() {
      const q = state.statePickerQuery.trim().toLowerCase();
      const frag = document.createDocumentFragment();
      for (const code of orderedStates) {
        const name = US_STATES[code];
        if (q && !code.toLowerCase().includes(q) && !name.toLowerCase().includes(q)) continue;
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "ob-state-chip";
        chip.setAttribute("aria-pressed", String(draft.states.includes(code)));
        chip.textContent = `${code} · ${name}`;
        chip.addEventListener("click", () => {
          const idx = draft.states.indexOf(code);
          if (idx === -1) draft.states.push(code);
          else draft.states.splice(idx, 1);
          chip.setAttribute("aria-pressed", String(draft.states.includes(code)));
          updateOnboardingNextLabel();
        });
        frag.append(chip);
      }
      stateGrid.replaceChildren(frag);
    }

    searchInput.addEventListener("input", () => {
      state.statePickerQuery = searchInput.value;
      renderStateChips();
    });
    renderStateChips();
    statePicker.append(searchInput, stateGrid);

    for (const opt of whereOpts) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ob-chip-card";
      btn.setAttribute("aria-pressed", String(draft.where === opt.value));
      const strong = document.createElement("strong");
      strong.textContent = opt.label;
      const desc = document.createElement("span");
      desc.textContent = opt.desc;
      btn.append(strong, desc);
      btn.addEventListener("click", () => {
        draft.where = opt.value;
        for (const b of list.querySelectorAll("button")) b.setAttribute("aria-pressed", "false");
        btn.setAttribute("aria-pressed", "true");
        statePicker.hidden = draft.where !== "states";
        updateOnboardingNextLabel();
      });
      list.append(btn);
    }
    content.append(list, statePicker);
  }

  updateOnboardingNextLabel();
  els.onboardingTitle.focus({ preventScroll: true });
}

/* --- Tracker & My List --- */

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
        posting,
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

function handleExportJson() {
  const json = exportTrackerJson(state.tracker);
  const filename = `internharness-my-list-${todayIsoDate()}.json`;
  downloadFile(filename, json, "application/json;charset=utf-8");
  if (state.view === "mylist") {
    showMyListFeedback(`Exported ${Object.keys(state.tracker).length} tracked entries as ${filename}.`);
  }
}

function handleExportCsv() {
  const items = getMyListItems(state.tracker, state.liveById, "active");
  const csv = exportMyListCsv(items);
  const filename = `internharness-my-list-${todayIsoDate()}.csv`;
  downloadFile(filename, csv, "text/csv;charset=utf-8");
  if (state.view === "mylist") {
    showMyListFeedback(`Exported ${items.length} saved/applied postings as ${filename}.`);
  }
}

async function handleImportJsonFile(inputEl) {
  const file = inputEl.files && inputEl.files[0];
  inputEl.value = "";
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
    if (state.view === "mylist") {
      renderMyList();
      showMyListFeedback(`Imported ${parsed.count} entries (${merged.added} added, ${merged.updated} updated).`);
    } else {
      applyFiltersAndRender(false);
    }
  } catch {
    showMyListFeedback("Import failed: could not read the selected file.");
  }
}

function bindEvents() {
  els.editPrefsBtn.addEventListener("click", () => openOnboarding(els.editPrefsBtn));
  els.onboardingSkip.addEventListener("click", () => closeOnboarding({ skip: true }));
  els.onboardingBack.addEventListener("click", () => {
    if (state.onboardingStep > 0) {
      state.onboardingStep--;
      renderOnboardingStep();
    }
  });
  els.onboardingNext.addEventListener("click", () => {
    if (state.onboardingStep < 3) {
      state.onboardingStep++;
      renderOnboardingStep();
    } else {
      closeOnboarding({ save: true });
    }
  });
  els.onboardingOverlay.addEventListener("click", (e) => {
    if (e.target === els.onboardingOverlay) closeOnboarding({ skip: true });
  });

  // Keyboard handling for onboarding dialog (Escape + Tab focus trap) and utility menu.
  document.addEventListener("keydown", (e) => {
    if (state.onboardingOpen) {
      if (e.key === "Escape") {
        e.preventDefault();
        closeOnboarding({ skip: true });
        return;
      }
      if (e.key === "Tab") {
        const focusable = Array.from(
          els.onboardingOverlay.querySelectorAll('button:not([hidden]):not([disabled]), input:not([hidden]):not([disabled]), [tabindex]:not([tabindex="-1"])')
        );
        if (focusable.length > 0) {
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      }
    } else if (e.key === "Escape" && els.actionsMenu.open) {
      els.actionsMenu.open = false;
    }
  });

  document.addEventListener("click", (e) => {
    if (els.actionsMenu.open && !els.actionsMenu.contains(e.target)) {
      els.actionsMenu.open = false;
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.feedLoaded) renderFeedMeta();
  });

  phone.addEventListener("change", () => {
    if (state.feedLoaded && state.todayItems.length > 0) renderTodayStrip(Date.now());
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
  els.shortlistLink.addEventListener("click", () => {
    if (state.view === "mylist") els.navFeed.click();
  });
  els.retryBtn.addEventListener("click", () => loadFeed());

  const applyFilterUpdate = () => {
    state.justFinishedOnboarding = false;
    syncControlsFromFilters();
    syncUrlFromState();
    applyFiltersAndRender(true);
  };

  let searchTimer = null;
  const handleQueryUpdate = () => {
    const prevQ = state.filters.q;
    const nextQ = els.filterQ.value.trim();
    state.filters.q = nextQ;
    if (nextQ && !prevQ && !state.userChoseSort) {
      state.filters.sort = "best";
    } else if (!nextQ && prevQ && !state.userChoseSort) {
      state.filters.sort = "newest";
    }
    applyFilterUpdate();
  };

  els.filterQ.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(handleQueryUpdate, 80);
  });

  els.filterForm.addEventListener("submit", (e) => {
    e.preventDefault();
    clearTimeout(searchTimer);
    handleQueryUpdate();
  });

  // Quick toggles (at most 3)
  els.quickRemote.addEventListener("click", () => {
    state.filters.workMode = state.filters.workMode === "remote" ? "" : "remote";
    applyFilterUpdate();
  });

  els.quickWeek.addEventListener("click", () => {
    const next = !(state.filters.thisWeek || state.filters.postedWithin === "7");
    state.filters.thisWeek = next;
    if (next) state.filters.postedWithin = "7";
    else if (state.filters.postedWithin === "7") state.filters.postedWithin = "";
    applyFilterUpdate();
  });

  els.quickHideApplied.addEventListener("click", () => {
    state.filters.hideApplied = !state.filters.hideApplied;
    applyFilterUpdate();
  });

  // Sort toggle
  els.sortNewest.addEventListener("click", () => {
    state.userChoseSort = true;
    state.filters.sort = "newest";
    applyFilterUpdate();
  });

  els.sortBest.addEventListener("click", () => {
    state.userChoseSort = true;
    state.filters.sort = "best";
    applyFilterUpdate();
  });

  // More filters sheet
  els.toggleFiltersBtn.addEventListener("click", () => {
    setFilterSheetOpen(els.filterSheet.hidden);
  });
  els.closeFiltersBtn.addEventListener("click", () => setFilterSheetOpen(false));

  els.filterPosted.addEventListener("change", () => {
    const val = els.filterPosted.value;
    state.filters.postedWithin = val;
    state.filters.thisWeek = val === "7";
    state.filters.includeOlder = val === "120";
    applyFilterUpdate();
  });

  els.filterMode.addEventListener("change", () => {
    state.filters.workMode = els.filterMode.value;
    applyFilterUpdate();
  });

  els.filterState.addEventListener("change", () => {
    state.filters.state = els.filterState.value;
    applyFilterUpdate();
  });

  els.filterTerm.addEventListener("change", () => {
    state.filters.term = els.filterTerm.value;
    applyFilterUpdate();
  });

  els.filterCategories.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-category]");
    if (!chip) return;
    const cat = chip.dataset.category;
    const idx = state.filters.categories.indexOf(cat);
    if (idx === -1) state.filters.categories.push(cat);
    else state.filters.categories.splice(idx, 1);
    applyFilterUpdate();
  });

  const resetAllFilters = () => {
    state.filters = cloneDefaultFilters();
    state.userChoseSort = false;
    applyFilterUpdate();
  };

  els.resetFiltersBtn.addEventListener("click", resetAllFilters);
  els.sheetResetBtn.addEventListener("click", resetAllFilters);
  els.emptyResetBtn.addEventListener("click", resetAllFilters);

  const extendToOlderRoles = () => {
    state.filters.includeOlder = true;
    state.filters.postedWithin = "120";
    state.filters.thisWeek = false;
    applyFilterUpdate();
  };

  els.showOlderBtn.addEventListener("click", extendToOlderRoles);
  els.emptyOlderBtn.addEventListener("click", extendToOlderRoles);

  els.todayToggleBtn.addEventListener("click", () => {
    state.todayExpanded = !state.todayExpanded;
    renderTodayStrip(Date.now());
  });

  els.showMoreBtn.addEventListener("click", () => {
    state.visibleCount = Math.min(state.visibleCount + PAGE_SIZE, state.earlierItems.length);
    renderEarlierGrid(Date.now());
    updateFeedStatusAndPagination();
  });

  els.excludedSummary.addEventListener("click", () => {
    state.excludedOpen = !state.excludedOpen;
    renderExcluded();
  });

  els.showMoreExcluded.addEventListener("click", () => {
    state.excludedCount += PAGE_SIZE;
    renderExcluded();
  });

  els.toggleShowHidden.addEventListener("change", () => {
    state.showHiddenInFeed = els.toggleShowHidden.checked;
    applyFiltersAndRender(true);
  });

  els.copyLinkBtn.addEventListener("click", async () => {
    syncUrlFromState();
    const url = window.location.href;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(url);
        els.copyLinkBtn.textContent = "Copied link!";
        setTimeout(() => {
          els.copyLinkBtn.textContent = "Copy link";
        }, 1600);
        return;
      }
    } catch {
      // Fallback below
    }
    els.copyLinkBtn.textContent = "Link in address bar";
    setTimeout(() => {
      els.copyLinkBtn.textContent = "Copy link";
    }, 1800);
  });

  els.menuExportJson.addEventListener("click", () => {
    els.actionsMenu.open = false;
    handleExportJson();
  });
  els.menuExportCsv.addEventListener("click", () => {
    els.actionsMenu.open = false;
    handleExportCsv();
  });
  els.menuImportJson.addEventListener("change", () => {
    els.actionsMenu.open = false;
    handleImportJsonFile(els.menuImportJson);
  });

  for (const btn of els.subtabs) {
    btn.addEventListener("click", () => {
      state.myListTab = btn.dataset.tab || "active";
      renderMyList();
    });
  }

  els.exportJsonBtn.addEventListener("click", handleExportJson);
  els.exportCsvBtn.addEventListener("click", handleExportCsv);
  els.importJsonInput.addEventListener("change", () => handleImportJsonFile(els.importJsonInput));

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
