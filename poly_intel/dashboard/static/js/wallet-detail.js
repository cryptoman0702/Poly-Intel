import {
  fmtUsd,
  fmtUsdPrecise,
  fmtTs,
  fmtProb,
  marketUrl,
  scoreClass,
  fmtScore,
} from "./core/format.js";

const root = document.querySelector(".wallet-detail");
const wallet = root?.dataset.wallet?.toLowerCase();

async function loadWallet() {
  if (!wallet) return;
  const res = await fetch(`/api/v1/wallets/${encodeURIComponent(wallet)}`);
  if (!res.ok) {
    document.getElementById("wallet-hero").innerHTML =
      '<p class="table-empty">Wallet not found in database.</p>';
    return;
  }
  const data = await res.json();
  renderHero(data);
  renderMetrics(data.metrics, data.profile);
  renderBreakdown(data.breakdown, data.breakdown_totals);
  renderFlags(data.flags);
  renderMarkets(data.markets);
  renderTrades(data.recent_trades);
  document.getElementById("last-updated").textContent =
    "Updated " + new Date().toLocaleTimeString();
}

function renderHero(data) {
  const p = data.profile || {};
  const scoreEl = document.getElementById("wallet-score");
  const score = data.metrics?.score ?? p.score;
  if (score != null) {
    scoreEl.textContent = fmtScore(score);
    scoreEl.className = `score-pill ${scoreClass(score)}`;
  }
  if (p.display_name) {
    document.getElementById("wallet-display-name").textContent = p.display_name;
  }
  if (data.metrics?.is_copyable || p.is_copyable) {
    document.getElementById("wallet-copyable").hidden = false;
  }
  const poly = document.getElementById("wallet-poly-link");
  if (data.polymarket_url) poly.href = data.polymarket_url;
}

function renderMetrics(m, profile) {
  if (!m) return;
  const avg = m.avg_move_pct;
  document.getElementById("m-avg-move").textContent =
    avg != null ? `${avg >= 0 ? "+" : ""}${Number(avg).toFixed(1)}%` : "—";
  document.getElementById("m-avg-move").className =
    "stat-card__value " + (avg != null && avg >= 0 ? "pnl-pos" : avg != null ? "pnl-neg" : "");

  const wr = m.entry_win_rate;
  document.getElementById("m-win-rate").textContent =
    wr != null ? `${(Number(wr) * 100).toFixed(1)}%` : "—";

  const sample = m.sample_size ?? 0;
  const entries = m.entry_count ?? 0;
  document.getElementById("m-sample").textContent =
    entries > 0 ? `${sample} / ${entries} matured` : String(sample);

  document.getElementById("m-trades").textContent = m.trade_count ?? "—";
  document.getElementById("m-markets").textContent = m.market_count ?? "—";
  const focus = m.top_category || profile?.top_category;
  document.getElementById("m-focus").textContent =
    focus && focus !== "Unknown" ? focus.split(",")[0].trim() : "Mixed";
  document.getElementById("m-volume").textContent = fmtUsd(m.total_volume_usd);
}

function renderBreakdown(items, totals) {
  const list = document.getElementById("breakdown-list");
  const totalsEl = document.getElementById("breakdown-totals");
  if (totals) {
    totalsEl.textContent = `Raw +${totals.positive} · −${totals.penalty} · net ${totals.raw} (before score curve)`;
  }
  if (!items?.length) {
    list.innerHTML = '<li class="text-muted">No breakdown yet — need more entry data.</li>';
    return;
  }
  list.innerHTML = items
    .map((item) => {
      const max = item.max_points;
      const pct = max ? Math.min(100, (item.points / max) * 100) : 50;
      const maxLabel = max ? `/ ${max}` : "";
      const penClass = item.is_penalty ? " breakdown-item--penalty" : "";
      const sign = item.is_penalty ? "−" : "+";
      return `<li class="breakdown-item${penClass}">
        <span class="breakdown-item__label">${item.label}</span>
        <span class="breakdown-item__points">${sign}${item.points.toFixed(1)}</span>
        <span class="breakdown-item__max">${maxLabel}</span>
        <div class="breakdown-item__bar-wrap">
          <div class="breakdown-item__bar" style="width:${pct}%"></div>
        </div>
      </li>`;
    })
    .join("");
}

function renderFlags(flags) {
  const el = document.getElementById("wallet-flags");
  if (!flags?.length) {
    el.innerHTML = '<span class="flags-block--empty">No flags</span>';
    return;
  }
  el.innerHTML = flags
    .map((f) => `<span class="flag-tag">${f}</span>`)
    .join("");
}

function renderMarkets(markets) {
  const body = document.getElementById("wallet-markets-body");
  if (!markets?.length) {
    body.innerHTML = '<tr><td colspan="6" class="table-empty">No markets</td></tr>';
    return;
  }
  body.innerHTML = markets
    .map((m) => {
      const title = m.title || m.slug || "—";
      const href = marketUrl(m.slug);
      const cell = href
        ? `<a href="${href}" target="_blank" rel="noopener">${title}</a>`
        : title;
      return `<tr>
        <td>${cell}</td>
        <td class="col-num">${m.trade_count}</td>
        <td class="col-num">${fmtUsd(m.total_volume)}</td>
        <td class="col-num">${m.buy_count ?? "—"}</td>
        <td class="col-num">${m.sell_count ?? "—"}</td>
        <td class="text-muted">${fmtTs(m.last_trade_at)}</td>
      </tr>`;
    })
    .join("");
}

function renderTrades(trades) {
  const body = document.getElementById("wallet-trades-body");
  if (!trades?.length) {
    body.innerHTML = '<tr><td colspan="5" class="table-empty">No trades</td></tr>';
    return;
  }
  body.innerHTML = trades
    .map((t) => {
      const side = (t.side || "").toUpperCase();
      const sideClass = side === "BUY" ? "side-buy" : side === "SELL" ? "side-sell" : "";
      const title = t.title || t.slug || "—";
      const href = marketUrl(t.slug);
      const marketCell = href
        ? `<a href="${href}" target="_blank" rel="noopener">${title}</a>`
        : title;
      const outcome = t.outcome ? ` <span class="text-muted">${t.outcome}</span>` : "";
      return `<tr>
        <td>${fmtTs(t.trade_timestamp)}</td>
        <td class="col-num">${fmtUsdPrecise(t.volume_usd)}</td>
        <td class="col-num">${fmtProb(t)}</td>
        <td class="${sideClass}">${side}${outcome}</td>
        <td>${marketCell}</td>
      </tr>`;
    })
    .join("");
}

loadWallet().catch((err) => {
  console.error(err);
  document.getElementById("last-updated").textContent = "Error: " + err.message;
});
