const THEME_KEY = "color-scheme";
const STORAGE_KEY = "leetsync_state_v2";
const colorMeta = document.querySelector('meta[name="color-scheme"]');
const darkMedia = window.matchMedia("(prefers-color-scheme: dark)");

const state = {
  runtimeMode: "stateless", // "local" | "stateless"
  data: null,
  topics: [],
  skippedSlugs: new Set(),
  knownSolvedSlugs: new Set(),
  searchQuery: "",
  diffFilter: "ALL",
  topicSort: "weakest", // "weakest" | "strongest"
  nextSyncCountdown: 0,
  isSyncing: false,
};

const els = {
  runtimeChip: document.getElementById("runtime-chip"),
  onboardingCard: document.getElementById("onboarding-card"),
  onboardingForm: document.getElementById("onboarding-form"),
  onboardUsername: document.getElementById("onboard-username"),
  onboardError: document.getElementById("onboard-error"),
  onboardSubmitBtn: document.getElementById("onboard-submit-btn"),

  syncDot: document.getElementById("sync-dot"),
  syncStatusText: document.getElementById("sync-status-text"),
  syncNowBtn: document.getElementById("sync-now-btn"),
  openSettingsBtn: document.getElementById("open-settings-btn"),

  toastBanner: document.getElementById("toast-banner"),

  masteryRing: document.getElementById("mastery-ring"),
  statTotal: document.getElementById("stat-total"),
  statEasy: document.getElementById("stat-easy"),
  statMedium: document.getElementById("stat-medium"),
  statHard: document.getElementById("stat-hard"),
  barEasy: document.getElementById("bar-easy"),
  barMedium: document.getElementById("bar-medium"),
  barHard: document.getElementById("bar-hard"),
  statStreak: document.getElementById("stat-streak"),
  statActiveDays: document.getElementById("stat-active-days"),
  statTracked: document.getElementById("stat-tracked"),
  statUserHandle: document.getElementById("stat-user-handle"),
  statWeakest: document.getElementById("stat-weakest"),
  statWeakestCount: document.getElementById("stat-weakest-count"),
  practiceWeakestBtn: document.getElementById("practice-weakest-btn"),

  suggestForm: document.getElementById("suggest-form"),
  topicPickerField: document.getElementById("topic-picker-field"),
  topicSelect: document.getElementById("topic-select"),
  difficultySelect: document.getElementById("difficulty-select"),
  suggestBtn: document.getElementById("suggest-btn"),
  skipBtn: document.getElementById("skip-btn"),

  activeSuggestionBox: document.getElementById("active-suggestion-box"),
  emptySuggestionBox: document.getElementById("empty-suggestion-box"),
  sugModeTag: document.getElementById("sug-mode-tag"),
  sugAcRate: document.getElementById("sug-ac-rate"),
  sugTitle: document.getElementById("sug-title"),
  sugDiff: document.getElementById("sug-diff"),
  sugReason: document.getElementById("sug-reason"),
  sugTags: document.getElementById("sug-tags"),
  sugStatusText: document.getElementById("sug-status-text"),
  sugOpenLink: document.getElementById("sug-open-link"),
  markSugSolvedBtn: document.getElementById("mark-sug-solved-btn"),

  weakTopicsList: document.getElementById("weak-topics-list"),
  manualSolveForm: document.getElementById("manual-solve-form"),
  manualSlugInput: document.getElementById("manual-slug-input"),
  eventsList: document.getElementById("events-list"),

  solvedSearchForm: document.getElementById("solved-search-form"),
  solvedSearchInput: document.getElementById("solved-search-input"),
  solvedTbody: document.getElementById("solved-tbody"),
  solvedEmptyMsg: document.getElementById("solved-empty-msg"),

  settingsDialog: document.getElementById("settings-dialog"),
  settingsForm: document.getElementById("settings-form"),
  setUsername: document.getElementById("set-username"),
  setIntervalInput: document.getElementById("set-interval"),
  setDifficulty: document.getElementById("set-difficulty"),
  setCookie: document.getElementById("set-cookie"),
  clearCookieWrap: document.getElementById("clear-cookie-wrap"),
  clearCookie: document.getElementById("clear-cookie"),
  settingsError: document.getElementById("settings-error"),
  settingsCancelBtn: document.getElementById("settings-cancel-btn"),
  settingsSaveBtn: document.getElementById("settings-save-btn"),
  themeSystemLabel: document.getElementById("theme-system-label"),
};

// ---------- Progress Ring Fallback for Safari/browsers without CSS attr() ----------
if (!CSS.supports("width: attr(value type(<number>))")) {
  const observer = new MutationObserver(() => {
    els.masteryRing.style.setProperty("--value", els.masteryRing.getAttribute("value") || "0");
  });
  observer.observe(els.masteryRing, { attributes: true, attributeFilter: ["value"] });
}

// ---------- Theme Management ----------
function getStoredTheme() {
  try {
    const val = localStorage.getItem(THEME_KEY);
    return val === "light" || val === "dark" ? val : "system";
  } catch {
    return "system";
  }
}

function applyTheme(choice) {
  colorMeta.content = choice === "light" || choice === "dark" ? choice : "light dark";
  try {
    if (choice === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, choice);
  } catch {}
  syncThemeInputs(choice);
}

function syncThemeInputs(choice) {
  els.themeSystemLabel.textContent = darkMedia.matches
    ? "System (Currently dark)"
    : "System (Currently light)";
  for (const radio of els.settingsForm.querySelectorAll('input[name="theme"]')) {
    radio.checked = radio.value === choice;
  }
}

darkMedia.addEventListener("change", () => syncThemeInputs(getStoredTheme()));
window.addEventListener("storage", (e) => {
  if (e.key === THEME_KEY) {
    const choice = getStoredTheme();
    colorMeta.content = choice === "system" ? "light dark" : choice;
    syncThemeInputs(choice);
  }
});

// ---------- Dialog Progressive Enhancements ----------
if (!("commandForElement" in HTMLButtonElement.prototype)) {
  els.openSettingsBtn.addEventListener("click", () => {
    populateSettingsForm();
    els.settingsDialog.showModal();
  });
} else {
  els.openSettingsBtn.addEventListener("click", populateSettingsForm);
}

if (!("closedBy" in HTMLDialogElement.prototype)) {
  const outside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  let pressedOutside = false;
  els.settingsDialog.addEventListener("pointerdown", (e) => {
    pressedOutside = outside(e, els.settingsDialog);
  });
  els.settingsDialog.addEventListener("pointerup", (e) => {
    if (pressedOutside && outside(e, els.settingsDialog)) els.settingsDialog.close();
  });
}

els.settingsDialog.addEventListener("close", () => {
  els.settingsDialog.returnValue = "";
  els.settingsError.textContent = "";
});
els.settingsCancelBtn.addEventListener("click", () => els.settingsDialog.close("cancel"));

// ---------- Stateless LocalStorage Store (for Vercel & offline sync continuity) ----------
function defaultClientStore() {
  return {
    settings: {
      username: "",
      pollIntervalSec: 30,
      difficultyPref: "ALL",
      sessionCookie: "",
      hasSessionCookie: false,
      lastSyncAt: 0,
      lastSyncStatus: "idle",
      lastSyncError: "",
    },
    summary: null,
    topicStats: [],
    solvedProblems: [],
    activeSuggestion: null,
    events: [],
  };
}

function loadClientStore() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultClientStore();
    const parsed = JSON.parse(raw);
    return { ...defaultClientStore(), ...parsed };
  } catch {
    return defaultClientStore();
  }
}

function saveClientStore(store) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
  } catch {}
}

function addClientEvent(store, eventType, message, titleSlug = "") {
  store.events = [
    {
      id: Date.now() + Math.random(),
      eventType,
      message,
      titleSlug,
      createdAt: Math.floor(Date.now() / 1000),
    },
    ...(store.events || []),
  ].slice(0, 40);
}

// ---------- Helpers ----------
async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    throw new Error(`Server error (${res.status}) on ${url}`);
  }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function formatTimeAgo(epochSec) {
  if (!epochSec) return "Never";
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - Number(epochSec));
  if (diff < 10) return "Just now";
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return new Date(epochSec * 1000).toLocaleDateString();
}

let toastTimer = null;
function showToast(message) {
  els.toastBanner.textContent = message;
  els.toastBanner.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    els.toastBanner.hidden = true;
  }, 5500);
}

function createDiffBadge(diff) {
  const span = document.createElement("span");
  const normalized = (diff || "Unknown").toLowerCase();
  span.className = `diff-badge ${normalized === "easy" ? "easy" : normalized === "hard" ? "hard" : "medium"}`;
  span.textContent = diff || "Unknown";
  return span;
}

// ---------- Rendering ----------
function renderState(nextData, { notifyNew = false } = {}) {
  const prevSlugs = state.knownSolvedSlugs;
  state.data = nextData;

  const solvedList = nextData.solvedProblems || [];
  const nextSlugs = new Set(solvedList.map((p) => p.titleSlug));

  if (notifyNew && prevSlugs.size > 0) {
    const newlyAdded = solvedList.filter((p) => !prevSlugs.has(p.titleSlug));
    if (newlyAdded.length > 0) {
      showToast(`⚡ Auto-synced solved problem: ${newlyAdded[0].title}!`);
    }
  }
  state.knownSolvedSlugs = nextSlugs;

  const { settings, summary, topicStats, activeSuggestion, events } = nextData;
  const totalTracked = nextData.totalTracked ?? solvedList.length;
  const hasUser = Boolean(settings.username && settings.username.trim());
  els.onboardingCard.hidden = hasUser;

  els.runtimeChip.textContent = state.runtimeMode === "local" ? "Local Sync" : "Cloud Auto-Sync";

  // Sync status pill
  updateSyncPill();

  // Mastery Ring & Difficulty Bars
  if (summary) {
    const total = Number(summary.totalSolved || 0);
    const easy = Number(summary.easySolved || 0);
    const med = Number(summary.mediumSolved || 0);
    const hard = Number(summary.hardSolved || 0);
    // Ring represents progress out of a practical 500-problem milestone (or capped at 100%)
    const ringPct = total === 0 ? 0 : Math.min(100, Math.max(3, Math.round((total / 500) * 100)));
    els.masteryRing.setAttribute("value", String(ringPct));
    els.masteryRing.setAttribute("aria-valuetext", `${total} solved`);
    els.statTotal.textContent = String(total);
    els.statEasy.textContent = String(easy);
    els.statMedium.textContent = String(med);
    els.statHard.textContent = String(hard);

    const maxBar = Math.max(1, total);
    els.barEasy.style.inlineSize = `${Math.round((easy / maxBar) * 100)}%`;
    els.barMedium.style.inlineSize = `${Math.round((med / maxBar) * 100)}%`;
    els.barHard.style.inlineSize = `${Math.round((hard / maxBar) * 100)}%`;

    els.statStreak.textContent = `${summary.streak}d`;
    els.statActiveDays.textContent = `Active days: ${summary.totalActiveDays}`;
    els.statUserHandle.textContent = `Connected as @${summary.username}`;
  } else {
    els.masteryRing.setAttribute("value", "0");
    els.statTotal.textContent = "0";
    els.statEasy.textContent = "0";
    els.statMedium.textContent = "0";
    els.statHard.textContent = "0";
    els.barEasy.style.inlineSize = "0%";
    els.barMedium.style.inlineSize = "0%";
    els.barHard.style.inlineSize = "0%";
    els.statStreak.textContent = "—";
    els.statActiveDays.textContent = "Active days: —";
    els.statUserHandle.textContent = hasUser ? `Connected as @${settings.username}` : "Not connected";
  }

  els.statTracked.textContent = String(totalTracked);

  // Weakest topic highlight
  const weakList = [...(topicStats || [])].sort((a, b) => a.problemsSolved - b.problemsSolved);
  if (weakList.length > 0) {
    const weakest = weakList[0];
    els.statWeakest.textContent = weakest.tagName;
    els.statWeakestCount.textContent = `${weakest.problemsSolved} solved`;
    els.practiceWeakestBtn.hidden = false;
    els.practiceWeakestBtn.dataset.slug = weakest.tagSlug;
  } else {
    els.statWeakest.textContent = "—";
    els.statWeakestCount.textContent = "Sync to analyze topics";
    els.practiceWeakestBtn.hidden = true;
  }

  renderSuggestion(activeSuggestion);
  renderTopicsList(topicStats || []);
  renderEvents(events || []);
  renderSolvedTable(solvedList);
}

function updateSyncPill() {
  const settings = state.data?.settings;
  if (!settings || !settings.username?.trim()) {
    els.syncDot.className = "status-dot";
    els.syncStatusText.textContent = "Connect username";
    return;
  }
  if (state.isSyncing) {
    els.syncDot.className = "status-dot syncing";
    els.syncStatusText.textContent = "Syncing with LeetCode…";
    return;
  }
  if (settings.lastSyncStatus === "error") {
    els.syncDot.className = "status-dot error";
    els.syncStatusText.textContent = `Sync error (${formatTimeAgo(settings.lastSyncAt)})`;
    return;
  }
  els.syncDot.className = "status-dot ok";
  const nextLabel = state.nextSyncCountdown > 0 ? ` • Next ${state.nextSyncCountdown}s` : "";
  els.syncStatusText.textContent = `Synced ${formatTimeAgo(settings.lastSyncAt)}${nextLabel}`;
}

function renderSuggestion(sug) {
  if (!sug) {
    els.activeSuggestionBox.hidden = true;
    els.emptySuggestionBox.hidden = false;
    els.skipBtn.hidden = true;
    return;
  }
  els.activeSuggestionBox.hidden = false;
  els.emptySuggestionBox.hidden = true;
  els.skipBtn.hidden = false;

  const isDone = sug.status === "completed";
  els.activeSuggestionBox.classList.toggle("completed", isDone);

  const modeLabels = { weak: "WEAK FOCUS", topic: "TOPIC PICK", random: "RANDOM PICK" };
  els.sugModeTag.textContent = modeLabels[sug.mode] || "SUGGESTION";
  els.sugAcRate.textContent = sug.acRate ? `${Number(sug.acRate).toFixed(1)}% AC` : "";
  els.sugTitle.textContent = sug.frontendId ? `${sug.frontendId}. ${sug.title}` : sug.title;

  const dClass = (sug.difficulty || "medium").toLowerCase();
  els.sugDiff.className = `diff-badge ${dClass === "easy" ? "easy" : dClass === "hard" ? "hard" : "medium"}`;
  els.sugDiff.textContent = sug.difficulty || "Medium";

  els.sugReason.textContent = sug.reason;
  els.sugTags.replaceChildren(
    ...(sug.topicTags || []).map((t) => {
      const chip = document.createElement("span");
      chip.className = "tag-chip";
      chip.textContent = t.name;
      return chip;
    })
  );

  els.sugOpenLink.href = `https://leetcode.com/problems/${sug.titleSlug}/`;
  if (isDone) {
    els.sugStatusText.textContent = "Auto-synced! Challenge completed — ready for the next one.";
    els.markSugSolvedBtn.hidden = true;
  } else {
    els.sugStatusText.textContent = "Auto-sync active — submit Accepted on LeetCode to sync";
    els.markSugSolvedBtn.hidden = false;
  }
}

function renderTopicsList(rawTopics) {
  els.weakTopicsList.replaceChildren();
  if (!rawTopics.length) {
    const li = document.createElement("li");
    li.className = "empty-table-msg";
    li.textContent = "Connect your LeetCode account to analyze topic coverage.";
    els.weakTopicsList.appendChild(li);
    return;
  }

  const topics = [...rawTopics].sort((a, b) =>
    state.topicSort === "strongest"
      ? b.problemsSolved - a.problemsSolved || a.tagName.localeCompare(b.tagName)
      : a.problemsSolved - b.problemsSolved || a.tagName.localeCompare(b.tagName)
  );

  const maxSolved = Math.max(1, ...topics.map((t) => t.problemsSolved));
  for (const t of topics.slice(0, 26)) {
    const li = document.createElement("li");
    li.className = "topic-row";

    const name = document.createElement("span");
    name.className = "topic-name";
    name.textContent = `${t.tagName} (${t.problemsSolved})`;
    name.title = `${t.tagName}: ${t.problemsSolved} solved`;

    const track = document.createElement("div");
    track.className = "topic-bar-track";
    const fill = document.createElement("div");
    fill.className = "topic-bar-fill";
    fill.style.inlineSize = `${Math.max(4, Math.round((t.problemsSolved / maxSolved) * 100))}%`;
    track.appendChild(fill);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "topic-action-btn";
    btn.textContent = "Practice";
    btn.addEventListener("click", () => practiceTopic(t.tagSlug));

    li.append(name, track, btn);
    els.weakTopicsList.appendChild(li);
  }
}

function renderEvents(events) {
  els.eventsList.replaceChildren();
  if (!events.length) {
    const li = document.createElement("li");
    li.className = "event-item";
    li.textContent = "No sync activity yet.";
    els.eventsList.appendChild(li);
    return;
  }
  for (const ev of events.slice(0, 15)) {
    const li = document.createElement("li");
    li.className = "event-item";
    const msg = document.createElement("span");
    msg.textContent = ev.message;
    const when = document.createElement("span");
    when.className = "event-time";
    when.textContent = formatTimeAgo(ev.createdAt);
    li.append(msg, when);
    els.eventsList.appendChild(li);
  }
}

function renderSolvedTable(problems) {
  const q = state.searchQuery.trim().toLowerCase();
  const df = state.diffFilter;

  const filtered = problems.filter((p) => {
    if (df !== "ALL" && (p.difficulty || "").toUpperCase() !== df) return false;
    if (!q) return true;
    const tags = (p.topicTags || []).map((t) => t.name.toLowerCase()).join(" ");
    return (
      p.title.toLowerCase().includes(q) ||
      p.titleSlug.toLowerCase().includes(q) ||
      String(p.frontendId).includes(q) ||
      tags.includes(q)
    );
  });

  els.solvedTbody.replaceChildren();
  els.solvedEmptyMsg.hidden = filtered.length > 0;

  const sourceLabels = {
    auto_sync: "Auto-Synced",
    cookie_backfill: "Backfill",
    manual: "Manual",
  };

  for (const p of filtered) {
    const tr = document.createElement("tr");

    const tdId = document.createElement("td");
    tdId.className = "tabular";
    tdId.textContent = p.frontendId || "—";

    const tdTitle = document.createElement("td");
    const link = document.createElement("a");
    link.href = `https://leetcode.com/problems/${p.titleSlug}/`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = p.title;
    tdTitle.appendChild(link);

    const tdDiff = document.createElement("td");
    if (p.difficulty) tdDiff.appendChild(createDiffBadge(p.difficulty));
    else tdDiff.textContent = "—";

    const tdTopics = document.createElement("td");
    tdTopics.textContent = (p.topicTags || []).slice(0, 3).map((t) => t.name).join(", ") || "—";

    const tdSource = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "source-badge";
    badge.textContent = sourceLabels[p.source] || p.source;
    tdSource.appendChild(badge);

    const tdTime = document.createElement("td");
    tdTime.className = "tabular";
    tdTime.textContent = formatTimeAgo(p.solvedAt);

    tr.append(tdId, tdTitle, tdDiff, tdTopics, tdSource, tdTime);
    els.solvedTbody.appendChild(tr);
  }
}

function populateTopicsDropdown(topics) {
  const prev = els.topicSelect.value;
  els.topicSelect.replaceChildren();
  for (const t of topics) {
    const opt = document.createElement("option");
    opt.value = t.tagSlug;
    opt.textContent = `${t.tagName} (${t.problemsSolved} solved)`;
    els.topicSelect.appendChild(opt);
  }
  if (prev && topics.some((t) => t.tagSlug === prev)) {
    els.topicSelect.value = prev;
  }
}

function populateSettingsForm() {
  const s = state.data?.settings;
  if (s) {
    els.setUsername.value = s.username || "";
    els.setIntervalInput.value = String(s.pollIntervalSec || 30);
    els.setDifficulty.value = s.difficultyPref || "ALL";
    els.setCookie.value = "";
    els.clearCookie.checked = false;
    els.clearCookieWrap.hidden = !(s.hasSessionCookie || s.sessionCookie);
  }
  syncThemeInputs(getStoredTheme());
}

// ---------- Dual-mode Actions (Local SQLite vs Vercel Stateless) ----------
async function refreshInitial() {
  const [stateRes, topicsRes] = await Promise.all([api("/api/state"), api("/api/topics")]);
  state.runtimeMode = stateRes.mode === "local" ? "local" : "stateless";

  if (state.runtimeMode === "local") {
    state.topics = topicsRes.topics || [];
    populateTopicsDropdown(state.topics);
    renderState(stateRes);
    state.nextSyncCountdown = Number(stateRes.settings?.pollIntervalSec || 30);
  } else {
    const store = loadClientStore();
    state.topics = mergeTopicsWithStats(topicsRes.topics || [], store.topicStats);
    populateTopicsDropdown(state.topics);
    renderState(store);
    state.nextSyncCountdown = Number(store.settings?.pollIntervalSec || 30);
    if (store.settings?.username) {
      triggerSync({ silent: true }).catch(() => {});
    }
  }

  const prefDiff = state.data?.settings?.difficultyPref;
  if (prefDiff) els.difficultySelect.value = prefDiff;
}

function mergeTopicsWithStats(baseTopics, topicStats) {
  const bySlug = new Map(baseTopics.map((t) => [t.tagSlug, { ...t }]));
  for (const st of topicStats || []) {
    bySlug.set(st.tagSlug, {
      tagSlug: st.tagSlug,
      tagName: st.tagName,
      problemsSolved: st.problemsSolved,
    });
  }
  return [...bySlug.values()].sort((a, b) => a.tagName.localeCompare(b.tagName));
}

async function triggerSync({ silent = false, forceBackfill = false } = {}) {
  const username = state.data?.settings?.username?.trim();
  if (!username || state.isSyncing) return;

  state.isSyncing = true;
  els.syncNowBtn.disabled = true;
  updateSyncPill();

  try {
    if (state.runtimeMode === "local") {
      const res = await api("/api/sync", {
        method: "POST",
        body: JSON.stringify({
          forceBackfill: forceBackfill || Boolean(state.data?.settings?.hasSessionCookie),
        }),
      });
      renderState(res.state, { notifyNew: true });
      if (!silent) {
        if (res.sync?.newSolved?.length) showToast(`⚡ Synced ${res.sync.newSolved.length} new solve(s)!`);
        else if (res.sync?.error) showToast(`Sync error: ${res.sync.error}`);
        else if (res.sync?.ok) showToast("Up to date with LeetCode.");
      }
    } else {
      const store = loadClientStore();
      const res = await api("/api/sync", {
        method: "POST",
        body: JSON.stringify({
          username: store.settings.username,
          knownSlugs: store.solvedProblems.map((p) => p.titleSlug),
          sessionCookie: store.settings.sessionCookie || "",
          forceBackfill: forceBackfill || Boolean(store.settings.sessionCookie),
          activeSuggestionSlug:
            store.activeSuggestion?.status === "pending"
              ? store.activeSuggestion.titleSlug
              : null,
        }),
      });

      const s = res.sync;
      store.summary = s.summary;
      store.topicStats = s.topicStats || [];
      store.settings.lastSyncAt = s.lastSyncAt;
      store.settings.lastSyncStatus = "ok";
      store.settings.lastSyncError = "";

      const addedAll = [...(s.newSolved || []), ...(s.backfilled || [])];
      if (addedAll.length > 0) {
        const existing = new Set(store.solvedProblems.map((p) => p.titleSlug));
        const fresh = addedAll.filter((p) => !existing.has(p.titleSlug));
        store.solvedProblems = [...fresh, ...store.solvedProblems].slice(0, 500);
        for (const item of fresh) {
          addClientEvent(store, "auto_sync", `Auto-synced: ${item.title}`, item.titleSlug);
        }
      }

      if (
        s.completedSuggestion &&
        store.activeSuggestion &&
        store.activeSuggestion.titleSlug === s.completedSuggestion
      ) {
        store.activeSuggestion.status = "completed";
        store.activeSuggestion.completedAt = Math.floor(Date.now() / 1000);
        addClientEvent(
          store,
          "completed_suggestion",
          `Completed challenge: ${store.activeSuggestion.title}`,
          s.completedSuggestion
        );
      }

      saveClientStore(store);
      state.topics = s.topics || mergeTopicsWithStats(state.topics, store.topicStats);
      populateTopicsDropdown(state.topics);
      renderState(store, { notifyNew: true });

      if (!silent) {
        if (addedAll.length) showToast(`⚡ Synced ${addedAll.length} new solve(s)!`);
        else showToast("Up to date with LeetCode.");
      }
    }
  } catch (err) {
    if (state.runtimeMode === "stateless") {
      const store = loadClientStore();
      store.settings.lastSyncAt = Math.floor(Date.now() / 1000);
      store.settings.lastSyncStatus = "error";
      store.settings.lastSyncError = err.message;
      addClientEvent(store, "sync_error", `Sync failed: ${err.message}`);
      saveClientStore(store);
      renderState(store);
    }
    if (!silent) showToast(`Sync failed: ${err.message}`);
  } finally {
    state.isSyncing = false;
    els.syncNowBtn.disabled = false;
    state.nextSyncCountdown = Number(state.data?.settings?.pollIntervalSec || 30);
    updateSyncPill();
  }
}

async function requestSuggestion({ skipCurrent = false } = {}) {
  const mode = els.suggestForm.querySelector('input[name="mode"]:checked')?.value || "weak";
  const topicSlug = mode === "topic" ? els.topicSelect.value : null;
  const difficulty = els.difficultySelect.value || "ALL";

  if (skipCurrent && state.data?.activeSuggestion?.titleSlug) {
    state.skippedSlugs.add(state.data.activeSuggestion.titleSlug);
  }

  els.suggestBtn.disabled = true;
  els.skipBtn.disabled = true;
  try {
    if (state.runtimeMode === "local") {
      const res = await api("/api/suggest", {
        method: "POST",
        body: JSON.stringify({
          mode,
          topicSlug,
          difficulty,
          excludeSlugs: [...state.skippedSlugs],
        }),
      });
      renderState(res.state);
    } else {
      const store = loadClientStore();
      const res = await api("/api/suggest", {
        method: "POST",
        body: JSON.stringify({
          mode,
          topicSlug,
          difficulty,
          solvedSlugs: store.solvedProblems.map((p) => p.titleSlug),
          excludeSlugs: [...state.skippedSlugs],
          topicStats: store.topicStats || [],
        }),
      });
      store.activeSuggestion = res.suggestion;
      addClientEvent(
        store,
        "suggest",
        `Suggested [${mode.toUpperCase()}]: ${res.suggestion.title}`,
        res.suggestion.titleSlug
      );
      saveClientStore(store);
      renderState(store);
    }
  } catch (err) {
    showToast(`Could not suggest problem: ${err.message}`);
  } finally {
    els.suggestBtn.disabled = false;
    els.skipBtn.disabled = false;
  }
}

function practiceTopic(tagSlug) {
  document.getElementById("mode-topic").checked = true;
  els.topicPickerField.hidden = false;
  if (els.topicSelect.querySelector(`option[value="${tagSlug}"]`)) {
    els.topicSelect.value = tagSlug;
  }
  requestSuggestion({ skipCurrent: false });
}

async function saveAccountSettings(payload) {
  if (state.runtimeMode === "local") {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const topicsRes = await api("/api/topics");
    state.topics = topicsRes.topics || [];
    populateTopicsDropdown(state.topics);
    renderState(res.state);
    return res.state;
  }

  const store = loadClientStore();
  const prevUser = (store.settings.username || "").trim().toLowerCase();
  const nextUser = payload.username.trim();
  const switched = prevUser && prevUser !== nextUser.toLowerCase();

  let nextCookie = store.settings.sessionCookie || "";
  if (payload.clearCookie) nextCookie = "";
  else if (payload.sessionCookie && payload.sessionCookie.trim()) {
    nextCookie = payload.sessionCookie.trim();
  }

  const syncRes = await api("/api/sync", {
    method: "POST",
    body: JSON.stringify({
      username: nextUser,
      knownSlugs: switched ? [] : store.solvedProblems.map((p) => p.titleSlug),
      sessionCookie: nextCookie,
      forceBackfill: Boolean(nextCookie),
      activeSuggestionSlug: switched ? null : store.activeSuggestion?.titleSlug || null,
    }),
  });

  if (switched) {
    store.solvedProblems = [];
    store.activeSuggestion = null;
    store.events = [];
  }

  const s = syncRes.sync;
  store.settings = {
    ...store.settings,
    username: s.username,
    pollIntervalSec: Math.max(15, Math.min(3600, Number(payload.pollIntervalSec || store.settings.pollIntervalSec || 30))),
    difficultyPref: payload.difficultyPref || store.settings.difficultyPref || "ALL",
    sessionCookie: nextCookie,
    hasSessionCookie: Boolean(nextCookie),
    lastSyncAt: s.lastSyncAt,
    lastSyncStatus: "ok",
    lastSyncError: "",
  };
  store.summary = s.summary;
  store.topicStats = s.topicStats || [];

  const addedAll = [...(s.newSolved || []), ...(s.backfilled || [])];
  if (addedAll.length) {
    const existing = new Set(store.solvedProblems.map((p) => p.titleSlug));
    const fresh = addedAll.filter((p) => !existing.has(p.titleSlug));
    store.solvedProblems = [...fresh, ...store.solvedProblems].slice(0, 500);
    addClientEvent(store, "auto_sync", `Synced ${fresh.length} solved problem(s) for @${s.username}`);
  } else {
    addClientEvent(store, "auto_sync", `Connected @${s.username}`);
  }

  saveClientStore(store);
  state.topics = s.topics || state.topics;
  populateTopicsDropdown(state.topics);
  renderState(store);
  state.nextSyncCountdown = store.settings.pollIntervalSec;
  return store;
}

async function markManualSolved(slugsText, singleSlug = null) {
  const payload = { action: "add", slugsText, titleSlug: singleSlug };
  const res = await api("/api/solved/manual", {
    method: "POST",
    body: JSON.stringify(payload),
  });

  if (state.runtimeMode === "local") {
    renderState(res.state);
  } else {
    const store = loadClientStore();
    const existing = new Set(store.solvedProblems.map((p) => p.titleSlug));
    const addedItems = (res.addedItems || []).filter((p) => !existing.has(p.titleSlug));
    if (addedItems.length) {
      store.solvedProblems = [...addedItems, ...store.solvedProblems].slice(0, 500);
      for (const item of addedItems) {
        addClientEvent(store, "manual", `Marked solved: ${item.title}`, item.titleSlug);
        if (store.activeSuggestion?.titleSlug === item.titleSlug) {
          store.activeSuggestion.status = "completed";
          store.activeSuggestion.completedAt = Math.floor(Date.now() / 1000);
        }
      }
      saveClientStore(store);
    }
    renderState(store);
  }
  return res;
}

// ---------- Event Listeners ----------
for (const radio of els.suggestForm.querySelectorAll('input[name="mode"]')) {
  radio.addEventListener("change", () => {
    els.topicPickerField.hidden = radio.value !== "topic" || !radio.checked;
  });
}

els.suggestForm.addEventListener("submit", (e) => {
  e.preventDefault();
  requestSuggestion({ skipCurrent: false });
});

els.skipBtn.addEventListener("click", () => requestSuggestion({ skipCurrent: true }));
els.syncNowBtn.addEventListener("click", () => triggerSync({ silent: false }));

els.practiceWeakestBtn.addEventListener("click", () => {
  const slug = els.practiceWeakestBtn.dataset.slug;
  if (slug) practiceTopic(slug);
});

els.markSugSolvedBtn.addEventListener("click", async () => {
  const slug = state.data?.activeSuggestion?.titleSlug;
  if (!slug) return;
  await markManualSolved(null, slug);
  showToast("Marked challenge solved!");
});

for (const btn of document.querySelectorAll("[data-topic-sort]")) {
  btn.addEventListener("click", () => {
    state.topicSort = btn.dataset.topicSort;
    for (const b of document.querySelectorAll("[data-topic-sort]")) {
      b.classList.toggle("active", b === btn);
    }
    renderTopicsList(state.data?.topicStats || []);
  });
}

for (const btn of document.querySelectorAll("[data-diff-filter]")) {
  btn.addEventListener("click", () => {
    state.diffFilter = btn.dataset.diffFilter;
    for (const b of document.querySelectorAll("[data-diff-filter]")) {
      b.classList.toggle("active", b === btn);
    }
    renderSolvedTable(state.data?.solvedProblems || []);
  });
}

els.onboardingForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = els.onboardUsername.value.trim();
  if (!username) {
    els.onboardError.textContent = "Please enter your LeetCode username.";
    els.onboardUsername.setAttribute("aria-invalid", "true");
    els.onboardUsername.focus();
    return;
  }
  els.onboardError.textContent = "";
  els.onboardUsername.removeAttribute("aria-invalid");
  els.onboardSubmitBtn.disabled = true;
  try {
    await saveAccountSettings({ username });
    showToast(`Connected @${username} and synced!`);
  } catch (err) {
    els.onboardError.textContent = err.message;
    els.onboardUsername.setAttribute("aria-invalid", "true");
  } finally {
    els.onboardSubmitBtn.disabled = false;
  }
});

els.onboardUsername.addEventListener("input", () => {
  els.onboardError.textContent = "";
  els.onboardUsername.removeAttribute("aria-invalid");
});

els.settingsForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = els.setUsername.value.trim();
  if (!username) {
    els.settingsError.textContent = "Username is required.";
    els.setUsername.focus();
    return;
  }
  const themeChoice = els.settingsForm.querySelector('input[name="theme"]:checked')?.value || "system";
  applyTheme(themeChoice);

  els.settingsError.textContent = "";
  els.settingsSaveBtn.disabled = true;
  try {
    await saveAccountSettings({
      username,
      pollIntervalSec: Number(els.setIntervalInput.value) || 30,
      difficultyPref: els.setDifficulty.value,
      sessionCookie: els.setCookie.value,
      clearCookie: els.clearCookie.checked,
    });
    els.settingsDialog.close("save");
    showToast("Settings saved & synced.");
  } catch (err) {
    els.settingsError.textContent = err.message;
  } finally {
    els.settingsSaveBtn.disabled = false;
  }
});

els.manualSolveForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const raw = els.manualSlugInput.value.trim();
  if (!raw) return;
  try {
    const res = await markManualSolved(raw);
    els.manualSlugInput.value = "";
    if (res.added?.length) showToast(`Added ${res.added.join(", ")} to solved tracker.`);
    else if (res.notFound?.length) showToast(`Could not find: ${res.notFound.join(", ")}`);
  } catch (err) {
    showToast(`Failed: ${err.message}`);
  }
});

els.solvedSearchForm.addEventListener("submit", (e) => e.preventDefault());
els.solvedSearchInput.addEventListener("input", () => {
  state.searchQuery = els.solvedSearchInput.value;
  if (state.data) renderSolvedTable(state.data.solvedProblems || []);
});

// ---------- Boot & Auto-Sync Ticker ----------
(async () => {
  applyTheme(getStoredTheme());
  await refreshInitial();

  // 1s ticker drives countdown & triggers auto-sync automatically
  setInterval(async () => {
    const hasUser = Boolean(state.data?.settings?.username?.trim());
    if (!hasUser || state.isSyncing) return;

    if (state.nextSyncCountdown > 0) {
      state.nextSyncCountdown -= 1;
      updateSyncPill();
      return;
    }

    if (state.runtimeMode === "local") {
      // Refresh from local background daemon (and re-reset countdown)
      try {
        const nextState = await api("/api/state");
        renderState(nextState, { notifyNew: true });
      } catch {}
      state.nextSyncCountdown = 10;
      updateSyncPill();
    } else {
      await triggerSync({ silent: true });
    }
  }, 1000);
})();
