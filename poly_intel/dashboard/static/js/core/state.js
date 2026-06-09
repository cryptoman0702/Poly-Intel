/** In-memory dashboard data and per-table sort preferences. */
export const state = {
  overview: {},
  edge_discovery: {},
  smart_wallets: [],
  mirror_wallets: [],
  mirror_ledger: [],
  mirror_summary: {},
  profitable_score_min: null,
  events: [],
  alert_settings: null,
  sort: {
    smart: { key: "score", dir: "desc" },
    mirror: { key: "total_pnl_usd", dir: "desc" },
    mirror_ledger: { key: "trade_ts", dir: "desc" },
    events: { key: "created_ts", dir: "desc" },
    edge_consensus: { key: "consensus_type", dir: "asc" },
    edge_category: { key: "avg_return_pct", dir: "desc" },
    edge_holding: { key: "hold_time", dir: "asc" },
    edge_score: { key: "score_band", dir: "desc" },
    edge_recent: { key: "created_ts", dir: "desc" },
    edge_clusters: { key: "avg_return_pct", dir: "desc" },
    overview_wallet_copy: { key: "total_pnl_usd", dir: "desc" },
    overview_category: { key: "avg_return_pct", dir: "desc" },
    overview_holding: { key: "period", dir: "asc" },
    overview_consensus: { key: "total_pnl_usd", dir: "desc" },
  },
  activeTab: "smart",
};

const SORT_DEFAULTS = {
  smart: { key: "score", dir: "desc" },
  mirror: { key: "total_pnl_usd", dir: "desc" },
  mirror_ledger: { key: "trade_ts", dir: "desc" },
  events: { key: "created_ts", dir: "desc" },
  edge_consensus: { key: "consensus_type", dir: "asc" },
  edge_category: { key: "avg_return_pct", dir: "desc" },
  edge_holding: { key: "hold_time", dir: "asc" },
  edge_score: { key: "score_band", dir: "desc" },
  edge_recent: { key: "created_ts", dir: "desc" },
  edge_clusters: { key: "avg_return_pct", dir: "desc" },
  overview_wallet_copy: { key: "total_pnl_usd", dir: "desc" },
  overview_category: { key: "avg_return_pct", dir: "desc" },
  overview_holding: { key: "period", dir: "asc" },
  overview_consensus: { key: "total_pnl_usd", dir: "desc" },
};

/** Ensure sort prefs exist (avoids crash when new tables ship before cache refresh). */
export function ensureSortState(tableId, th = null) {
  if (!tableId) {
    return null;
  }
  if (!state.sort[tableId]) {
    const fromDefaults = SORT_DEFAULTS[tableId];
    if (fromDefaults) {
      state.sort[tableId] = { ...fromDefaults };
    } else if (th?.dataset?.sort) {
      state.sort[tableId] = {
        key: th.dataset.sort,
        dir: th.dataset.type === "text" ? "asc" : "desc",
      };
    } else {
      state.sort[tableId] = { key: "id", dir: "desc" };
    }
  }
  return state.sort[tableId];
}

export function sortValue(row, key, type) {
  let v = row[key];
  if (key === "title") v = row.title || row.slug || "";
  if (key === "wallet") v = row.display_name || row.wallet || row.proxy_wallet || "";
  if (key === "period" || key === "hold_time") {
    const order = { "15m": 1, "30m": 2, "1h": 3, "6h": 4, "24h": 5 };
    const n = order[row.period || row.hold_time];
    return Number.isFinite(n) ? n : 99;
  }
  if (type === "number") {
    const n = Number(v);
    return Number.isFinite(n) ? n : 0;
  }
  return (v == null ? "" : String(v)).toLowerCase();
}

function panelIdForTable(tableId) {
  if (tableId === "mirror_ledger") return "mirror";
  if (tableId.startsWith("edge_")) return "edge";
  if (tableId.startsWith("overview_")) return "overview";
  return tableId;
}

export function sortedRows(rows, tableId) {
  const sortState = ensureSortState(tableId);
  if (!sortState) {
    return [...rows];
  }
  const { key, dir } = sortState;
  const panelId = panelIdForTable(tableId);
  let th = document.querySelector(
    `th.sortable[data-sort-table="${tableId}"][data-sort="${key}"]`
  );
  if (!th) {
    th = document.querySelector(
      `#panel-${panelId} th.sortable[data-sort="${key}"]`
    );
  }
  const type = th?.dataset.type || "text";
  const mult = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const av = sortValue(a, key, type);
    const bv = sortValue(b, key, type);
    if (av < bv) return -1 * mult;
    if (av > bv) return 1 * mult;
    return 0;
  });
}
