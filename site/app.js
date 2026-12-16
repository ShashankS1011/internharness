import {
  PAGE_SIZE,
  buildReportIssueUrl,
  cloneDefaultFilters,
  countActiveFilters,
  createTrackerStore,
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
  getTrackerCounts,
  getUnverifiedReasons,
  markPostingStatus,
  mergeTrackerEntries,
  parseTrackerImportJson,
  preparePostings,
  readAndBumpLastVisit,
  safeHttpUrl,
  searchParamsToState,
  summarizeBoards,
  todayIsoDate,
  updateEntryAppliedDate,
} from "./lib.js";

const REPO = "arnoldokoye/internharness";
const FEED_URL = "feed/v1.json";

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
    els.storageWarning.textContent = "Local storage is unavailable — tracker changes will only last for this session.";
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

    renderFeedMeta();
    populateDynamicFilterOptions();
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
    els.postingList.replaceChildren();
    els.pagination.hidden = true;
    els.emptyFeed.hidden = true;
  }
}

function renderFeedMeta() {
  if (!state.meta) {
    els.feedMeta.textContent = `${state.prepared.length.toLocaleString()} postings loaded`;
    return;
  }
  const updatedText = state.meta.generated_at
    ? `updated ${formatTimeAgo(state.meta.generated_at)}`
    : "updated recently";
  const boards = summarizeBoards(state.meta);
  const boardsText = boards.total > 0 ? `${boards.ok}/${boards.total} boards` : "boards unknown";
  const perAts = boards.byAts.map((b) => `${b.ats}: ${b.ok}/${b.total}`).join(", ");

  els.feedMeta.replaceChildren();
  const timeEl = document.createElement("time");
  if (state.meta.generated_at) {
    timeEl.dateTime = state.meta.generated_at;
    timeEl.title = `Feed generated at ${state.meta.generated_at}`;
  }
  timeEl.textContent = updatedText;
  els.feedMeta.append(timeEl, " · ");

  const boardsSpan = document.createElement("span");
  boardsSpan.textContent = boardsText;
  if (perAts) boardsSpan.title = perAts;
  els.feedMeta.append(boardsSpan);
}

function populateDynamicFilterOptions() {
  const opts = extractFilterOptions(state.prepared);

  // Merge URL-requested role values so shared links don't lose selections.
  const allRoles = Array.from(new Set([...opts.roles, ...state.filters.roles])).sort((a, b) =>
    a.localeCompare(b)
  );
  const roleFrag = document.createDocumentFragment();
  for (const role of allRoles) {
    const label = document.createElement("label");
    label.className = "role-pill";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "role";
    input.value = role;
    input.checked = state.filters.roles.includes(role);
    const span = document.createElement("span");
    span.textContent = role;
    label.append(input, span);
    roleFrag.append(label);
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

  // Class years (include standard upcoming grad years even if feed is all pending)
  const yearSet = new Set([2026, 2027, 2028, 2029, ...opts.classYears]);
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

  for (const input of els.filterRoles.querySelectorAll('input[type="checkbox"]')) {
    input.checked = state.filters.roles.includes(input.value);
  }

  const activeCount = countActiveFilters(state.filters);
  els.resetFiltersBtn.hidden = activeCount === 0;
  els.activeFilterBadge.hidden = activeCount === 0;
  els.activeFilterBadge.textContent = String(activeCount);
}

function readFiltersFromControls() {
  const checkedRoles = [];
  for (const input of els.filterRoles.querySelectorAll('input[type="checkbox"]:checked')) {
    checkedRoles.push(input.value);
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
  state.filtered = filterPostings(state.prepared, state.filters, {
    nowMs: Date.now(),
    lastVisitMs: state.previousVisitMs,
    hiddenIds,
    includeHidden: state.showHiddenInFeed,
  });

  if (resetPage) {
    state.visibleCount = PAGE_SIZE;
  }

  renderFeedList(0, Math.min(state.visibleCount, state.filtered.length), true);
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
    els.emptyResetBtn.hidden = countActiveFilters(state.filters) === 0;
    els.pagination.hidden = true;
  } else {
    els.emptyFeed.hidden = true;
    els.resultsStatus.textContent =
      matched === total
        ? `${matched.toLocaleString()} open postings`
        : `${matched.toLocaleString()} of ${total.toLocaleString()} postings match`;

    if (shown < matched) {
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

function renderFeedList(startIdx, endIdx, replace) {
  const frag = document.createDocumentFragment();
  const nowMs = Date.now();
  for (let i = startIdx; i < endIdx; i++) {
    const prep = state.filtered[i];
    const entry = state.tracker[prep.id] || null;
    const unverifiedReasons = getUnverifiedReasons(prep, state.filters);
    frag.append(
      createPostingListItem({
        row: prep.raw,
        entry,
        unverifiedReasons,
        closed: false,
        inMyList: false,
        nowMs,
      })
    );
  }
  if (replace) {
    els.postingList.replaceChildren(frag);
  } else {
    els.postingList.append(frag);
  }
}

function createPostingListItem({ row, entry, unverifiedReasons, closed, inMyList, nowMs }) {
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
  companyRow.append(companySpan);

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

  const safeUrl = safeHttpUrl(row.url);
  if (safeUrl) {
    const applyLink = document.createElement("a");
    applyLink.className = "apply-link";
    applyLink.href = safeUrl;
    applyLink.target = "_blank";
    applyLink.rel = "noopener noreferrer";
    applyLink.textContent = closed ? "Original link ↗" : "Apply ↗";
    applyLink.setAttribute("aria-label", `${closed ? "Original link for" : "Apply to"} ${row.title} at ${row.company}`);
    top.append(applyLink);
  } else {
    const disabled = document.createElement("span");
    disabled.className = "apply-disabled";
    disabled.textContent = "Link unavailable";
    top.append(disabled);
  }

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

  article.append(meta);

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

    article.append(chipsRow, evidenceBox);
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
  saveBtn.addEventListener("click", () => {
    handleMark(row, isSaved ? null : "saved");
  });
  trackerBtns.append(saveBtn);

  const appliedBtn = document.createElement("button");
  appliedBtn.type = "button";
  appliedBtn.className = "action-btn is-applied";
  appliedBtn.setAttribute("aria-pressed", String(isApplied));
  appliedBtn.textContent = isApplied && entry.appliedAt ? `Applied (${entry.appliedAt})` : "Applied";
  appliedBtn.addEventListener("click", () => {
    handleMark(row, isApplied ? null : "applied");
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
  hideBtn.addEventListener("click", () => {
    handleMark(row, isHidden ? null : "hidden");
  });
  trackerBtns.append(hideBtn);

  const reportLink = document.createElement("a");
  reportLink.className = "report-link";
  reportLink.href = buildReportIssueUrl(REPO, row);
  reportLink.target = "_blank";
  reportLink.rel = "noopener noreferrer";
  reportLink.textContent = "Report wrong tag";

  actions.append(trackerBtns, reportLink);
  article.append(actions);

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

function handleMark(row, nextStatus) {
  state.tracker = markPostingStatus(state.tracker, row, nextStatus);
  persistTracker();
  updateTrackerCountsUI();
  if (state.view === "feed") {
    applyFiltersAndRender(false);
  } else {
    renderMyList();
  }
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
    frag.append(
      createPostingListItem({
        row: item.row,
        entry: item.entry,
        unverifiedReasons: [],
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

  els.backToFeedBtn.addEventListener("click", () => {
    state.view = "feed";
    syncUrlFromState();
    renderViewVisibility();
  });

  els.retryBtn.addEventListener("click", () => {
    loadFeed();
  });

  els.toggleFiltersBtn.addEventListener("click", () => {
    const isOpen = els.filterDrawer.classList.contains("is-open");
    setFilterDrawerOpen(!isOpen);
  });

  els.filterForm.addEventListener("submit", (e) => {
    e.preventDefault();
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

  els.filterRoles.addEventListener("change", onFilterChange);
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
    renderFeedList(prev, state.visibleCount, false);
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
