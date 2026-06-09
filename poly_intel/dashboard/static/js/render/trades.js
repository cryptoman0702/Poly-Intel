import { fmtUsdPrecise, fmtTs, fmtProb, marketUrl, walletLinkHtml } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderTrades() {
  const body = document.getElementById("trades-body");
  const rows = sortedRows(state.trades, "trades");
  document.getElementById("trades-count").textContent = rows.length;

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="6" class="table-empty">No trades yet. Run <code>python -m poly_intel run</code>.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((t) => {
      const side = (t.side || "").toUpperCase();
      const sideClass = side === "BUY" ? "side-buy" : side === "SELL" ? "side-sell" : "";
      const title = t.title || t.slug || "—";
      const href = marketUrl(t.slug);
      const marketCell = href
        ? `<div class="market-link"><a href="${href}" target="_blank" rel="noopener">${title}</a></div>`
        : `<div class="market-link">${title}</div>`;
      const walletCell = `<span class="wallet">${walletLinkHtml(t.proxy_wallet)}</span>`;
      const outcome = t.outcome ? ` <span class="text-muted">${t.outcome}</span>` : "";
      return `<tr>
        <td>${fmtTs(t.trade_timestamp)}</td>
        <td class="col-num">${fmtUsdPrecise(t.volume_usd)}</td>
        <td class="col-num prob-cell">${fmtProb(t)}</td>
        <td class="${sideClass}">${side}${outcome}</td>
        <td>${marketCell}</td>
        <td>${walletCell}</td>
      </tr>`;
    })
    .join("");
}
