import { fetchDashboard } from "./core/api.js";
import { state } from "./core/state.js";
import { initTabs } from "./core/tabs.js";
import { initSortHeaders, updateSortIndicators } from "./core/sort.js";
import { renderOverview } from "./render/overview.js";
import { renderSmartWallets } from "./render/smart-wallets.js";
import { renderEvents } from "./render/events.js";
import { renderMirrorCopy } from "./render/mirror-copy.js";
import { renderEdgeDiscovery } from "./render/edge-discovery.js";

const REFRESH_MS = 8000;

const RENDERERS = {
  overview: renderOverview,
  overview_wallet_copy: renderOverview,
  overview_category: renderOverview,
  overview_holding: renderOverview,
  overview_consensus: renderOverview,
  edge: renderEdgeDiscovery,
  edge_consensus: renderEdgeDiscovery,
  edge_category: renderEdgeDiscovery,
  edge_holding: renderEdgeDiscovery,
  edge_score: renderEdgeDiscovery,
  edge_recent: renderEdgeDiscovery,
  edge_clusters: renderEdgeDiscovery,
  smart: () => renderSmartWallets(true),  // reset to page 1 on sort
  mirror: renderMirrorCopy,
  mirror_ledger: renderMirrorCopy,
  events: renderEvents,
};

function renderTable(tableId) {
  const fn = RENDERERS[tableId];
  if (fn) fn();
}

function renderAll() {
  const renders = [
    ["overview", renderOverview],
    ["smart", () => renderSmartWallets()],
    ["mirror", renderMirrorCopy],
    ["edge", renderEdgeDiscovery],
    ["events", renderEvents],
  ];
  for (const [name, fn] of renders) {
    try {
      fn();
    } catch (err) {
      console.error(`Dashboard render failed (${name}):`, err);
    }
  }
  [
    "smart",
    "mirror",
    "mirror_ledger",
    "edge_consensus",
    "edge_category",
    "edge_holding",
    "edge_score",
    "edge_recent",
    "edge_clusters",
    "events",
    "overview_wallet_copy",
    "overview_category",
    "overview_holding",
    "overview_consensus",
  ].forEach(updateSortIndicators);
}

async function loadDashboard() {
  const data = await fetchDashboard();
  state.smart_wallets = data.smart_wallets || [];
  state.mirror_wallets = data.mirror_wallets || [];
  state.mirror_ledger = data.mirror_ledger || [];
  state.mirror_summary = data.mirror_summary || {};
  state.overview = data.overview || {};
  state.edge_discovery = data.edge_discovery || {};
  state.profitable_score_min = data.profitable_score_min;
  state.events = data.events || [];
  state.alert_settings = data.alert_settings || null;

  document.getElementById("smart-wallets-count").textContent =
    state.smart_wallets.length;
  document.getElementById("events-count").textContent = state.events.length;
  document.getElementById("mirror-count").textContent =
    state.mirror_wallets.length;

  renderAll();
  document.getElementById("last-updated").textContent =
    "Updated " + new Date().toLocaleTimeString();
}

let timer = null;

function startRefresh() {
  if (timer) clearInterval(timer);
  const enabled = document.getElementById("auto-refresh")?.checked;
  if (enabled) {
    timer = setInterval(() => loadDashboard().catch(onError), REFRESH_MS);
  }
}

function onError(err) {
  console.error(err);
  document.getElementById("last-updated").textContent = "Error: " + err.message;
}

initTabs();
initSortHeaders(renderTable);

document.getElementById("auto-refresh")?.addEventListener("change", startRefresh);

loadDashboard().catch(onError);
startRefresh();
