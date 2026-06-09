import { fmtScore, fmtUsd, fmtUsdPrecise, fmtTs, walletLinkHtml } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderMirrorCopy() {
  renderMirrorWallets();
  renderMirrorLedger();
}

function pnlCell(val, fallback = "—") {
  if (val == null) return `<td class="col-num text-muted">${fallback}</td>`;
  const v = Number(val);
  return `<td class="col-num ${v >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(v)}</td>`;
}

function renderMirrorWallets() {
  const body = document.getElementById("mirror-wallets-body");
  const desc = document.getElementById("mirror-panel-desc");
  const summaryEl = document.getElementById("mirror-summary");
  const rows = sortedRows(state.mirror_wallets, "mirror");
  document.getElementById("mirror-count").textContent = rows.length;

  const s = state.mirror_summary || {};
  const delayLo = s.copy_delay_min_sec ?? 3;
  const delayHi = s.copy_delay_max_sec ?? 7;
  if (desc) {
    desc.textContent = `Paper copy: same USD size as the trader, fill at market price when the copy executes (${delayLo}–${delayHi}s after detection) — entry % and shares differ from slippage. PnL horizons: 15m · 30m · 1h.`;
  }

  if (summaryEl) {
    const pnl = Number(s.total_pnl_usd || 0);
    const pnlClass = pnl >= 0 ? "pnl-pos" : "pnl-neg";
    summaryEl.innerHTML = `
      <div class="paper-summary__grid">
        <span><strong>${s.following ?? 0}</strong> wallets followed</span>
        <span>Same size as leader</span>
        <span><strong>${delayLo}–${delayHi}s</strong> exec delay</span>
        <span><strong>${s.open_positions ?? 0}</strong> open positions</span>
        <span class="${pnlClass}">Total PnL <strong>${fmtUsd(pnl)}</strong></span>
        <span>Realized <strong>${fmtUsd(s.realized_pnl_usd ?? 0)}</strong></span>
      </div>`;
  }

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="14" class="table-empty">No wallets followed yet. The next smart-wallet or cluster signal will start mirror copy.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((w, i) => {
      const walletCell = walletLinkHtml(w.wallet);
      const focus = formatFocus(w.top_category);
      const total = Number(w.total_pnl_usd || 0);
      const pnlClass = total >= 0 ? "pnl-pos" : "pnl-neg";
      const r = Number(w.realized_pnl_usd || 0);
      const u = Number(w.unrealized_pnl_usd || 0);
      const avg15 = w.n_15m > 0 ? `${fmtUsd(w.avg_pnl_15m)}<br><small class="text-muted">${w.n_15m} trades</small>` : "—";
      const avg30 = w.n_30m > 0 ? `${fmtUsd(w.avg_pnl_30m)}<br><small class="text-muted">${w.n_30m} trades</small>` : "—";
      const avg1h = w.n_1h > 0 ? `${fmtUsd(w.avg_pnl_1h)}<br><small class="text-muted">${w.n_1h} trades</small>` : "—";
      const avg15c = w.avg_pnl_15m >= 0 ? "pnl-pos" : "pnl-neg";
      const avg30c = w.avg_pnl_30m >= 0 ? "pnl-pos" : "pnl-neg";
      const avg1hc = w.avg_pnl_1h >= 0 ? "pnl-pos" : "pnl-neg";
      return `<tr>
        <td class="col-num">${i + 1}</td>
        <td class="wallet">${walletCell}</td>
        <td class="col-num">${fmtScore(w.score)}</td>
        <td class="focus-cell" title="${focus.title}">${focus.label}</td>
        <td class="col-num">${w.mirror_buys ?? 0}</td>
        <td class="col-num">${w.mirror_sells ?? 0}</td>
        <td class="col-num">${fmtUsd(w.avg_investment_usd ?? 0)}</td>
        <td class="col-num">${w.open_positions ?? 0}</td>
        <td class="col-num ${w.n_15m > 0 ? avg15c : ""}">${avg15}</td>
        <td class="col-num ${w.n_30m > 0 ? avg30c : ""}">${avg30}</td>
        <td class="col-num ${w.n_1h > 0 ? avg1hc : ""}">${avg1h}</td>
        <td class="col-num ${r >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(r)}</td>
        <td class="col-num ${u >= 0 ? "pnl-pos" : "pnl-neg"}">${fmtUsd(u)}</td>
        <td class="col-num ${pnlClass}"><strong>${fmtUsd(total)}</strong></td>
      </tr>`;
    })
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

function fmtPctVal(n) {
  if (n == null || Number.isNaN(Number(n))) return "—";
  return `${Number(n).toFixed(1)}%`;
}

function fmtDelta(n, fmt, { pct = false } = {}) {
  if (n == null || Number.isNaN(Number(n))) return "";
  const v = Number(n);
  if (Math.abs(v) < (pct ? 0.05 : 0.01)) return "";
  const text = pct ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}pp` : fmt(v);
  const cls = v >= 0 ? "pnl-pos" : "pnl-neg";
  return `<span class="trade-compare__delta ${cls}">Δ ${text}</span>`;
}

function comparePctCell(sourcePct, mirrorPct, deltaPct) {
  const hasSource = sourcePct != null;
  const slip = deltaPct != null ? Number(deltaPct) : null;
  const slipNote =
    slip != null && Math.abs(slip) >= 0.05
      ? `<span class="copy-slippage ${slip >= 0 ? "pnl-neg" : "pnl-pos"}">${slip >= 0 ? "+" : ""}${slip.toFixed(1)}pp slippage</span>`
      : `<span class="copy-slippage copy-slippage--tight">Matched entry</span>`;
  return `<div class="trade-compare">
    <span class="trade-compare__row"><span class="trade-compare__label">Trader</span> ${hasSource ? fmtPctVal(sourcePct) : "—"}</span>
    <span class="trade-compare__row"><span class="trade-compare__label">Copy</span> ${fmtPctVal(mirrorPct)}</span>
    ${slipNote}
  </div>`;
}

function compareUsdCell(sourceUsd, mirrorUsd, deltaUsd) {
  const hasSource = sourceUsd != null;
  return `<div class="trade-compare">
    <span class="trade-compare__row"><span class="trade-compare__label">Trader</span> ${hasSource ? fmtUsdPrecise(sourceUsd) : "—"}</span>
    <span class="trade-compare__row"><span class="trade-compare__label">Copy</span> ${fmtUsdPrecise(mirrorUsd)}</span>
    ${fmtDelta(deltaUsd, fmtUsdPrecise)}
  </div>`;
}

function fmtCopyDelay(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n < 0) return "";
  if (n < 1) return `${n < 0.1 ? "<0.1" : n.toFixed(1)}s copy delay`;
  if (n < 60) return `${Math.round(n)}s copy delay`;
  if (n < 3600) return `${Math.round(n / 60)}m copy delay`;
  return `${(n / 3600).toFixed(1)}h copy delay`;
}

function copyTimeCell(t) {
  const delay = t.copy_delay_sec;
  const copyTs = t.mirror_signal_ts ?? t.trade_ts;
  const traderTs = t.source_received_ts ?? t.source_trade_ts;
  return `<div class="copy-time">
    <span class="copy-time__label">Copy</span>
    <span class="copy-time__primary">${fmtTs(copyTs)}</span>
    ${traderTs ? `<span class="copy-time__trader"><span class="copy-time__label">Detected</span> ${fmtTs(traderTs)}</span>` : ""}
    ${delay != null && delay >= 0 ? `<span class="copy-delay">${fmtCopyDelay(delay)}</span>` : ""}
  </div>`;
}

function pnlCompareCell(mirrorPnl, sourcePnl, deltaPnl) {
  if (mirrorPnl == null && sourcePnl == null) {
    return '<td class="col-num text-muted">—</td>';
  }
  const m = mirrorPnl != null ? Number(mirrorPnl) : null;
  const s = sourcePnl != null ? Number(sourcePnl) : null;
  const mCls = m != null ? (m >= 0 ? "pnl-pos" : "pnl-neg") : "";
  const sCls = s != null ? (s >= 0 ? "pnl-pos" : "pnl-neg") : "";
  return `<td class="col-num">
    <div class="trade-compare">
      <span class="trade-compare__row"><span class="trade-compare__label">Trader</span> <span class="${sCls}">${s != null ? fmtUsdPrecise(s) : "—"}</span></span>
      <span class="trade-compare__row"><span class="trade-compare__label">Copy</span> <span class="${mCls}">${m != null ? fmtUsdPrecise(m) : "—"}</span></span>
      ${fmtDelta(deltaPnl, fmtUsdPrecise)}
    </div>
  </td>`;
}

function tradeBreakdownCell(t) {
  const leader = t.leader_breakdown;
  const copy = t.copy_breakdown;
  const slip = t.entry_slippage_pp != null ? Number(t.entry_slippage_pp) : null;
  const slipHtml =
    slip != null && Math.abs(slip) >= 0.05
      ? `<span class="copy-slippage ${slip >= 0 ? "pnl-neg" : "pnl-pos"}">${slip >= 0 ? "+" : ""}${slip.toFixed(1)}pp vs leader</span>`
      : "";
  if (!leader && !copy) {
    return '<td class="col-num text-muted">—</td>';
  }
  return `<td class="copy-breakdown-cell">
    <div class="copy-breakdown">
      <div class="copy-breakdown__leader"><span class="copy-breakdown__tag">Leader</span> ${leader || "—"}</div>
      <div class="copy-breakdown__yours"><span class="copy-breakdown__tag">Yours</span> ${copy || "—"}</div>
      ${slipHtml}
    </div>
  </td>`;
}

function renderMirrorLedger() {
  const body = document.getElementById("mirror-ledger-body");
  const rows = sortedRows(state.mirror_ledger, "mirror_ledger");
  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="9" class="table-empty">No mirror trades yet.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map((t) => {
      const title = (t.title || t.slug || "—").slice(0, 44);
      const outcome = t.outcome ? `<span class="category-tag">${t.outcome}</span>` : "";
      const sideClass = t.side === "BUY" ? "side-buy" : "side-sell";
      const isBuy = t.side === "BUY";
      return `<tr>
        <td>${copyTimeCell(t)}</td>
        <td class="wallet">${walletLinkHtml(t.follow_wallet)}</td>
        <td class="${sideClass}">${t.side}</td>
        <td title="${t.slug || ""}">${title}${outcome}</td>
        ${tradeBreakdownCell(t)}
        ${isBuy ? pnlCompareCell(t.pnl_15m, t.source_pnl_15m, t.pnl_15m_delta) : '<td class="col-num text-muted">—</td>'}
        ${isBuy ? pnlCompareCell(t.pnl_30m, t.source_pnl_30m, t.pnl_30m_delta) : '<td class="col-num text-muted">—</td>'}
        ${isBuy ? pnlCompareCell(t.pnl_1h, t.source_pnl_1h, t.pnl_1h_delta) : '<td class="col-num text-muted">—</td>'}
        ${!isBuy ? pnlCell(t.realized_pnl_usd) : '<td class="col-num text-muted">—</td>'}
      </tr>`;
    })
    .join("");
}
