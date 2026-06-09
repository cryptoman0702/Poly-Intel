import { fmtUsd, fmtScore, scoreClass, walletLinkHtml } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderOverview() {
  renderAnswers();
  renderWalletCopyStats();
  renderScoreValidation();
  renderCategoryAnalysis();
  renderHoldingPeriod();
  renderConsensusStrength();
}

function renderAnswers() {
  const el = document.getElementById("overview-answers");
  if (!el) return;
  const o = state.overview || {};
  const wallets = o.wallet_copy_stats || [];
  const categories = o.category_analysis || [];
  const holding = o.holding_period || [];
  const scoreBands = o.score_validation || [];
  const consensus = o.consensus_strength || [];

  const topWallet = wallets.reduce((a, b) => (Number(b.total_pnl_usd || 0) > Number(a?.total_pnl_usd || -1e9) ? b : a), null);
  const bestCategory = categories.reduce((a, b) => (Number(b.avg_return_pct || -1e9) > Number(a?.avg_return_pct || -1e9) ? b : a), null);
  const bestHold = holding.reduce((a, b) => (Number(b.avg_return_pct || -1e9) > Number(a?.avg_return_pct || -1e9) ? b : a), null);
  const scoreCorrelation = scoreBands.length >= 2
    ? Number(scoreBands[0].avg_return_pct || 0) - Number(scoreBands[scoreBands.length - 1].avg_return_pct || 0)
    : null;
  const consensusRow = consensus.find((r) => r.signal_type === "Consensus");
  const singleRow = consensus.find((r) => r.signal_type === "Single wallet");
  const consensusEdge = consensusRow && singleRow
    ? Number(consensusRow.avg_return_pct || 0) - Number(singleRow.avg_return_pct || 0)
    : null;

  const cards = [
    {
      q: "Which wallets make money when copied?",
      a: topWallet
        ? `${walletLinkHtml(topWallet.wallet)} leads with ${fmtUsd(topWallet.total_pnl_usd)}`
        : "Not enough closed copy data yet.",
    },
    {
      q: "Which categories work?",
      a: bestCategory
        ? `${bestCategory.category}: ${fmtPct(bestCategory.avg_return_pct)} avg return`
        : "No category data yet.",
    },
    {
      q: "Which holding period works?",
      a: bestHold
        ? `${bestHold.period}: ${fmtPct(bestHold.avg_return_pct)} avg return`
        : "No holding-period data yet.",
    },
    {
      q: "Does score correlate with PnL?",
      a: scoreCorrelation == null
        ? "Not enough score-band data yet."
        : scoreCorrelation >= 0
          ? `Yes: top band outperforms bottom by ${fmtPct(scoreCorrelation)}`
          : `Weak/negative: top band trails by ${fmtPct(Math.abs(scoreCorrelation))}`,
    },
    {
      q: "Are consensus trades stronger?",
      a: consensusEdge == null
        ? "Not enough consensus data yet."
        : consensusEdge >= 0
          ? `Yes: consensus edge is +${fmtPct(consensusEdge)}`
          : `No: consensus trails by ${fmtPct(Math.abs(consensusEdge))}`,
    },
  ];

  el.innerHTML = cards
    .map(
      (c) => `
      <article class="overview-card">
        <h4>${c.q}</h4>
        <p>${c.a}</p>
      </article>
    `
    )
    .join("");
}

function renderWalletCopyStats() {
  const body = document.getElementById("overview-wallet-copy-body");
  if (!body) return;
  const rows = sortedRows(state.overview?.wallet_copy_stats || [], "overview_wallet_copy");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="table-empty">No wallet copy stats yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => {
        const focus = formatFocus(r.top_category);
        return `<tr>
        <td class="wallet">${walletLinkHtml(r.wallet, { name: r.display_name || "" })}</td>
        <td class="col-num"><span class="score-pill ${scoreClass(r.score)}">${fmtScore(r.score)}</span></td>
        <td class="focus-cell" title="${focus.title}">${focus.label}</td>
        <td class="col-num">${r.alerts ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${Number(r.avg_return_pct || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${Number(r.total_pnl_usd || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(r.total_pnl_usd)}</td>
      </tr>`;
      }
    )
    .join("");
}

function formatFocus(category) {
  if (!category || category === "Unknown") {
    return { label: '<span class="text-muted">Mixed</span>', title: "No dominant category" };
  }
  const label = String(category).split(",")[0].trim();
  const short = label.length > 28 ? label.slice(0, 26) + "…" : label;
  return {
    label: `<span class="focus-tag">${short}</span>`,
    title: label,
  };
}

function renderScoreValidation() {
  const el = document.getElementById("overview-score-chart");
  if (!el) return;
  const rows = (state.overview?.score_validation || []).filter((r) => r.score_range !== "below-75");
  if (!rows.length) {
    el.innerHTML = '<div class="table-empty">No score validation data yet.</div>';
    return;
  }
  const maxAbs = Math.max(0.1, ...rows.map((r) => Math.abs(Number(r.avg_return_pct || 0))));
  el.innerHTML = rows
    .map((r) => {
      const val = Number(r.avg_return_pct || 0);
      const w = Math.round((Math.abs(val) / maxAbs) * 100);
      return `<div class="score-bar-row">
        <span class="score-bar-label">${r.score_range}</span>
        <div class="score-bar-track">
          <div class="score-bar-fill ${val >= 0 ? "score-bar-fill--pos" : "score-bar-fill--neg"}" style="width:${w}%"></div>
        </div>
        <span class="score-bar-value ${val >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtPct(val)}</span>
      </div>`;
    })
    .join("");
}

function renderCategoryAnalysis() {
  const body = document.getElementById("overview-category-body");
  if (!body) return;
  const rows = sortedRows(state.overview?.category_analysis || [], "overview_category");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="5" class="table-empty">No category stats yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td>${r.category || "Unknown"}</td>
        <td class="col-num">${r.wallets ?? 0}</td>
        <td class="col-num ${Number(r.pnl_usd || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(r.pnl_usd)}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${Number(r.avg_return_pct || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtPct(r.avg_return_pct)}</td>
      </tr>`
    )
    .join("");
}

function renderHoldingPeriod() {
  const body = document.getElementById("overview-holding-body");
  if (!body) return;
  const rows = sortedRows(state.overview?.holding_period || [], "overview_holding");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="5" class="table-empty">No holding-period stats yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td>${r.period}</td>
        <td class="col-num">${r.trades ?? 0}</td>
        <td class="col-num ${Number(r.avg_pnl_usd || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(r.avg_pnl_usd)}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${Number(r.avg_return_pct || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtPct(r.avg_return_pct)}</td>
      </tr>`
    )
    .join("");
}

function renderConsensusStrength() {
  const body = document.getElementById("overview-consensus-body");
  if (!body) return;
  const rows = sortedRows(state.overview?.consensus_strength || [], "overview_consensus");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="5" class="table-empty">No consensus stats yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (r) => `<tr>
        <td>${r.signal_type}</td>
        <td class="col-num">${r.trades ?? 0}</td>
        <td class="col-num">${fmtRate(r.win_rate)}</td>
        <td class="col-num ${Number(r.avg_return_pct || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtPct(r.avg_return_pct)}</td>
        <td class="col-num ${Number(r.total_pnl_usd || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(r.total_pnl_usd)}</td>
      </tr>`
    )
    .join("");
}

function fmtRate(x) {
  const n = Number(x);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(1)}%`;
}

function fmtPct(x) {
  const n = Number(x);
  if (!Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
}
