import { fmtUsd, fmtTs, walletLinkHtml } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderWallets() {
  const body = document.getElementById("wallets-body");
  const rows = sortedRows(state.wallets, "wallets");
  document.getElementById("wallets-count").textContent = rows.length;

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="4" class="table-empty">No wallet activity yet.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((w) => {
      const walletCell = walletLinkHtml(w.wallet, {
        name: w.display_name ? `(${w.display_name})` : "",
      });
      return `<tr>
        <td class="wallet">${walletCell}</td>
        <td class="col-num">${w.trade_count}</td>
        <td class="col-num">${fmtUsd(w.total_volume)}</td>
        <td>${fmtTs(w.last_trade_at)}</td>
      </tr>`;
    })
    .join("");
}
