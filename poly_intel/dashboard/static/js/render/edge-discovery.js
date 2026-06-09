import { fmtUsd, fmtTs } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderEdgeDiscovery() {
  renderSummary();
  renderConsensusStrength();
  renderCategories();
  renderHolding();
  renderScoreBands();
  renderRecent();
  renderTopClusters();
}

function data() {
  return state.edge_discovery || {};
}

function renderSummary() {
  const el = document.getElementById("edge-summary-cards");
  const bestEl = document.getElementById("edge-best-hold");
  if (!el) return;

  const s = data().summary || {};
  const clusterMin = data().live_cluster_min ?? 3;
  const tierLabels = (data().consensus_strength || [])
    .map((r) => r.consensus_type)
    .filter(Boolean);
  const tierNote =
    clusterMin > 2
      ? `Live alerts fire at ${clusterMin}+ wallets — lower tiers use stored cluster size at fire time.`
      : tierLabels.length
        ? `Tracking ${tierLabels.join(", ")} consensus from cluster alerts.`
        : "Tracking multi-wallet consensus from cluster alerts.";

  const cards = [
    { label: "Total signals", value: s.signals ?? 0 },
    { label: "Closed (1h)", value: s.closed ?? 0 },
    { label: "Win rate", value: fmtRate(s.win_rate) },
    { label: "Avg return (1h)", value: fmtPct(s.avg_return_pct) },
    { label: "Total paper PnL", value: fmtUsd(s.total_pnl_usd), pnl: true },
  ];

  el.innerHTML = `
    <article class="edge-summary-card edge-summary-card--hero">
      <h3>${s.label || "All consensus (2+ wallets)"}</h3>
      <span class="conf-badge conf-badge--${confClass(s.confidence)}">${s.confidence || "—"} confidence</span>
      <span class="conf-detail">${s.confidence_detail || ""}</span>
      <span class="conf-detail">${tierNote}</span>
    </article>
    ${cards
      .map((c) => {
        const n = Number(c.value);
        const pnlCls =
          c.pnl && Number.isFinite(n) ? (n >= 0 ? "pnl-pos" : "pnl-neg") : "";
        return `<article class="edge-summary-card">
          <span class="edge-summary-card__label">${c.label}</span>
          <span class="edge-summary-card__value ${pnlCls}">${c.value ?? "—"}</span>
        </article>`;
      })
      .join("")}`;

  if (bestEl) {
    const best = data().best_hold_overall;
    bestEl.textContent = best
      ? `Best hold horizon across closed signals: ${best}`
      : "Not enough closed signals to pick a best hold yet.";
  }
}

function renderConsensusStrength() {
  const body = document.getElementById("edge-consensus-body");
  if (!body) return;
  const rows = sortedRows(data().consensus_strength || [], "edge_consensus");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="table-empty">No data.</td></tr>';
    return;
  }
  body.innerHTML = rows.map((r) => metricRow(r, "consensus_type")).join("");
}

function renderCategories() {
  const body = document.getElementById("edge-category-body");
  if (!body) return;
  const rows = sortedRows(data().categories || [], "edge_category");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="table-empty">No category data yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td><strong>${r.category}</strong> ${confBadge(r)}</td>
        <td class="col-num">${r.signals ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${pctClass(r.avg_return_pct)}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${pctClass(r.total_pnl_usd, true)}">${fmtUsd(r.total_pnl_usd)}</td>
        <td>${r.best_hold || "—"}</td>
        <td>${confBadgeText(r.confidence_detail || r.confidence)}</td>
      </tr>`
    )
    .join("");
}

function renderHolding() {
  const body = document.getElementById("edge-holding-body");
  if (!body) return;
  const rows = sortedRows(data().holding_periods || [], "edge_holding");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="6" class="table-empty">No holding data yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td><strong>${r.hold_time}</strong></td>
        <td class="col-num">${r.closed ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${pctClass(r.avg_return_pct)}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${pctClass(r.total_pnl_usd, true)}">${fmtUsd(r.total_pnl_usd)}</td>
        <td>${confBadgeText(r.confidence_detail || r.confidence)}</td>
      </tr>`
    )
    .join("");
}

function renderScoreBands() {
  const body = document.getElementById("edge-score-body");
  if (!body) return;
  const rows = sortedRows(data().score_bands || [], "edge_score");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="6" class="table-empty">No score band data yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td>${r.score_band}</td>
        <td class="col-num">${r.signals ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${pctClass(r.avg_return_pct)}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${pctClass(r.total_pnl_usd, true)}">${fmtUsd(r.total_pnl_usd)}</td>
        <td>${confBadgeText(r.confidence_detail || r.confidence)}</td>
      </tr>`
    )
    .join("");
}

function renderRecent() {
  const body = document.getElementById("edge-recent-body");
  if (!body) return;
  const rows = sortedRows(data().recent_signals || [], "edge_recent");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="9" class="table-empty">No consensus signals yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map((r) => {
      const title = (r.title || r.slug || "—").slice(0, 44);
      const outcome = r.outcome
        ? ` <span class="category-tag">${r.outcome}</span>`
        : "";
      return `<tr>
        <td>${fmtTs(r.created_ts)}</td>
        <td title="${r.slug || ""}">${title}${outcome}</td>
        <td class="side-buy">${r.side || "BUY"}</td>
        <td class="col-num">${r.wallet_count ?? "—"}</td>
        <td class="col-num">${fmtPrice(r.entry_price)}</td>
        <td class="col-num">${r.status === "Closed" ? fmtPrice(r.exit_1h) : "—"}</td>
        <td class="col-num ${pctClass(r.return_1h_pct)}">${
          r.status === "Closed" ? fmtPct(r.return_1h_pct) : "—"
        }</td>
        <td>${statusBadge(r.status)}</td>
        <td>${r.category || "—"} ${confBadge(r, "sm")}</td>
      </tr>`;
    })
    .join("");
}

function renderTopClusters() {
  const body = document.getElementById("edge-clusters-body");
  if (!body) return;
  const rows = sortedRows(data().top_clusters || [], "edge_clusters");
  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="6" class="table-empty">Need 2+ signals from the same wallet group.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td class="wallet" title="${r.cluster}">${r.cluster}</td>
        <td class="col-num">${r.signals ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${pctClass(r.avg_return_pct)}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${pctClass(r.total_pnl_usd, true)}">${fmtUsd(r.total_pnl_usd)}</td>
        <td>${confBadgeText(r.confidence_detail || r.confidence)}</td>
      </tr>`
    )
    .join("");
}

function metricRow(r, labelKey) {
  return `<tr>
    <td><strong>${r[labelKey]}</strong></td>
    <td class="col-num">${r.signals ?? 0}</td>
    <td class="col-num">${r.closed ?? 0}</td>
    <td class="col-num">${fmtRate(r.win_rate)}</td>
    <td class="col-num ${pctClass(r.avg_return_pct)}">${fmtPct(r.avg_return_pct)}</td>
    <td class="col-num ${pctClass(r.total_pnl_usd, true)}">${fmtUsd(r.total_pnl_usd)}</td>
    <td>${confBadgeText(r.confidence_detail || r.confidence)}</td>
  </tr>`;
}

function confBadge(row, size = "") {
  const n = row.signals ?? 0;
  const detail = row.confidence_detail || confidenceFromN(n);
  const cls = confDetailClass(detail);
  return `<span class="conf-badge conf-badge--${cls} ${size === "sm" ? "conf-badge--sm" : ""}" title="N=${n}">N=${n}</span>`;
}

function confBadgeText(text) {
  if (!text || text === "Not tracking") {
    return `<span class="conf-badge conf-badge--muted">${text || "—"}</span>`;
  }
  return `<span class="conf-badge conf-badge--${confDetailClass(text)}">${text}</span>`;
}

function confClass(level) {
  const map = { LOW: "low", MEDIUM: "medium", HIGH: "high" };
  return map[level] || "muted";
}

function confDetailClass(detail) {
  const d = String(detail).toLowerCase();
  if (d.includes("ignore")) return "ignore";
  if (d.includes("early")) return "early";
  if (d.includes("watch")) return "watch";
  if (d.includes("trust")) return "trust";
  if (d.includes("strong")) return "strong";
  if (d.includes("not tracking")) return "muted";
  return "muted";
}

function confidenceFromN(n) {
  if (n < 10) return "IGNORE";
  if (n < 30) return "Early signal";
  if (n < 100) return "Watch carefully";
  if (n < 300) return "Trustworthy";
  return "Strong evidence";
}

function statusBadge(status) {
  const map = {
    Closed: "conf-badge--trust",
    Open: "conf-badge--watch",
    "No copy": "conf-badge--muted",
  };
  const cls = map[status] || "conf-badge--muted";
  return `<span class="conf-badge ${cls}">${status || "—"}</span>`;
}

function fmtRate(x) {
  const n = Number(x);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(1)}%`;
}

function fmtPct(x) {
  const n = Number(x);
  if (!Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
}

function fmtPrice(x) {
  const n = Number(x);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(1)}¢`;
}

function pctClass(val, isUsd = false) {
  const n = Number(val);
  if (!Number.isFinite(n)) return "";
  if (isUsd) return n >= 0 ? "pnl-pos" : "pnl-neg";
  return n >= 0 ? "pnl-pos" : "pnl-neg";
}
