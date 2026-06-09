import { ensureSortState } from "./state.js";

const PANEL_MAP = {
  smart: "smart",
  mirror: "mirror",
  edge: "edge_consensus",
  overview: "overview_wallet_copy",
  leaderboard: "leaderboard",
  markets: "markets",
  trades: "trades",
  wallets: "wallets",
  events: "events",
};

export function initSortHeaders(onSort) {
  document.querySelectorAll("th.sortable").forEach((th) => {
    th.addEventListener("click", () => {
      const panel = th.closest(".tab-panel");
      const panelId = panel?.dataset.tabPanel;
      const tableId = th.dataset.sortTable || PANEL_MAP[panelId];
      const cur = ensureSortState(tableId, th);
      if (!tableId || !cur) {
        return;
      }

      const key = th.dataset.sort;
      if (cur.key === key) {
        cur.dir = cur.dir === "asc" ? "desc" : "asc";
      } else {
        cur.key = key;
        cur.dir = th.dataset.type === "text" ? "asc" : "desc";
      }
      updateSortIndicators(tableId);
      onSort(tableId);
    });
  });
}

export function updateSortIndicators(tableId) {
  const sortState = ensureSortState(tableId);
  if (!sortState) {
    return;
  }
  const { key, dir } = sortState;
  let headers = document.querySelectorAll(`th.sortable[data-sort-table="${tableId}"]`);
  if (!headers.length) {
    const panelSel =
      tableId === "smart"
        ? '[data-tab-panel="smart"]'
        : tableId.startsWith("edge_")
          ? '[data-tab-panel="edge"]'
          : tableId.startsWith("overview_")
            ? '[data-tab-panel="overview"]'
            : `[data-tab-panel="${tableId}"]`;
    headers = document.querySelectorAll(`${panelSel} th.sortable`);
  }
  headers.forEach((th) => {
    th.classList.remove("sort-asc", "sort-desc");
    if (th.dataset.sort === key) {
      th.classList.add(dir === "asc" ? "sort-asc" : "sort-desc");
    }
  });
}
