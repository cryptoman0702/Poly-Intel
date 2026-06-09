import { fmtUsd, fmtScore, walletLinkHtml, scoreClass, parseFlags } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

const PAGE_SIZE = 25;
let currentPage = 1;

export function renderSmartWallets(resetPage = false) {
  if (resetPage) currentPage = 1;
  const body = document.getElementById("smart-wallets-body");
  const rows = sortedRows(state.smart_wallets, "smart");
  const total = rows.length;
  document.getElementById("smart-wallets-count").textContent = total;

  if (!total) {
    body.innerHTML =
      '<tr><td colspan="14" class="table-empty">Need more large trades. Keep <code>run</code> active.</td></tr>';
    renderPagination(0, 0);
    return;
  }

  const totalPages = Math.ceil(total / PAGE_SIZE);
  if (currentPage > totalPages) currentPage = totalPages;
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageRows = rows.slice(start, start + PAGE_SIZE);

  body.innerHTML = pageRows
    .map((w, i) => {
      const globalIdx = start + i + 1;
      const walletCell = walletLinkHtml(w.wallet, { name: w.display_name || "" });
      const wr = w.entry_win_rate ?? w.win_rate_adjusted;
      const wrCell = wr != null ? `${(Number(wr) * 100).toFixed(1)}%` : "—";
      const mv = w.avg_move_pct;
      const mvCell = mv != null ? `${Number(mv) >= 0 ? "+" : ""}${Number(mv).toFixed(1)}%` : "—";
      const mvClass = mv != null && Number(mv) >= 0 ? "pnl-pos" : "pnl-neg";
      const flags = parseFlags(w.flags_json);
      const flagCell = flags.length
        ? flags.map((f) => `<span class="flag-tag">${f}</span>`).join(" ")
        : "—";
      const copyCell = w.is_copyable
        ? '<span class="copyable-badge">✓</span>'
        : "—";
      const focus = formatFocus(w.top_category);
      const tradesPerDay = Number(w.trades_per_day || 0);
      const tradingTimeUtc = formatUtcRange(
        w.trade_hour_start_utc,
        w.trade_hour_end_utc
      );
      const isTradingNow = isCurrentUtcInRange(
        w.trade_hour_start_utc,
        w.trade_hour_end_utc
      );
      return `<tr>
        <td class="col-num">${globalIdx}</td>
        <td class="col-num"><span class="score-pill ${scoreClass(w.score)}">${fmtScore(w.score)}</span></td>
        <td class="wallet">${walletCell}</td>
        <td class="col-num">${w.trade_count}</td>
        <td class="col-num">${Number.isFinite(tradesPerDay) ? tradesPerDay.toFixed(2) : "—"}</td>
        <td class="col-num ${isTradingNow ? "pnl-pos" : ""}">${tradingTimeUtc}</td>
        <td class="col-num">${w.market_count}</td>
        <td class="focus-cell" title="${focus.title}">${focus.label}</td>
        <td class="col-num ${mvClass}">${mvCell}</td>
        <td class="col-num">${wrCell}</td>
        <td class="col-num">${w.sample_size ?? 0}</td>
        <td class="col-num">${fmtUsd(w.total_volume_usd)}</td>
        <td class="col-num">${copyCell}</td>
        <td>${flagCell}</td>
      </tr>`;
    })
    .join("");

  renderPagination(totalPages, total);
}

function renderPagination(totalPages, total) {
  const nav = document.getElementById("smart-pagination");
  if (!nav) return;
  if (totalPages <= 1) {
    nav.innerHTML = "";
    return;
  }

  const showing = Math.min(currentPage * PAGE_SIZE, total);
  const start = (currentPage - 1) * PAGE_SIZE + 1;

  const pages = buildPageNumbers(currentPage, totalPages);
  const btns = pages
    .map((p) => {
      if (p === "…")
        return `<span class="pagination__ellipsis">…</span>`;
      const active = p === currentPage ? " pagination__btn--active" : "";
      return `<button class="pagination__btn${active}" data-page="${p}">${p}</button>`;
    })
    .join("");

  nav.innerHTML = `
    <button class="pagination__btn pagination__btn--prev" data-page="${currentPage - 1}" ${currentPage === 1 ? "disabled" : ""}>‹ Prev</button>
    ${btns}
    <button class="pagination__btn pagination__btn--next" data-page="${currentPage + 1}" ${currentPage === totalPages ? "disabled" : ""}>Next ›</button>
    <span class="pagination__info">${start}–${showing} of ${total}</span>
  `;

  nav.querySelectorAll("button[data-page]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = parseInt(btn.dataset.page, 10);
      if (!isNaN(p) && p >= 1 && p <= totalPages) {
        currentPage = p;
        renderSmartWallets();
        document.getElementById("panel-smart")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  });
}

function buildPageNumbers(current, total) {
  if (total <= 9) return Array.from({ length: total }, (_, i) => i + 1);
  const pages = new Set([1, total, current]);
  for (let d = 1; d <= 2; d++) {
    if (current - d >= 1) pages.add(current - d);
    if (current + d <= total) pages.add(current + d);
  }
  const sorted = Array.from(pages).sort((a, b) => a - b);
  const result = [];
  let prev = 0;
  for (const p of sorted) {
    if (p - prev > 1) result.push("…");
    result.push(p);
    prev = p;
  }
  return result;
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

function formatUtcRange(startHour, endHour) {
  const s = Number(startHour);
  const e = Number(endHour);
  if (!Number.isFinite(s) || !Number.isFinite(e)) return "—";
  return `${hourToAmPm(s)}–${hourToAmPm(e)} UTC`;
}

function hourToAmPm(hour) {
  const h = ((Math.trunc(hour) % 24) + 24) % 24;
  if (h === 0) return "12am";
  if (h < 12) return `${h}am`;
  if (h === 12) return "12pm";
  return `${h - 12}pm`;
}

function isCurrentUtcInRange(startHour, endHour) {
  const s = Number(startHour);
  const e = Number(endHour);
  if (!Number.isFinite(s) || !Number.isFinite(e)) return false;
  const now = new Date().getUTCHours();
  const start = ((Math.trunc(s) % 24) + 24) % 24;
  const end = ((Math.trunc(e) % 24) + 24) % 24;
  if (start < end) return now >= start && now < end;
  if (start > end) return now >= start || now < end; // Wraps over midnight
  return true;
}
