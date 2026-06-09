import { fmtUsd, fmtTs, walletLinkHtml } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderLeaderboard() {
  const body = document.getElementById("leaderboard-body");
  const rows = sortedRows(state.leaderboard, "leaderboard");
  document.getElementById("leaderboard-count").textContent = rows.length;

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="7" class="table-empty">No wallet data yet. Run <code>python -m poly_intel run</code>.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((w, i) => {
      const walletCell = walletLinkHtml(w.wallet, { name: w.display_name || "" });
      return `<tr>
        <td class="col-num">${i + 1}</td>
        <td class="wallet">${walletCell}</td>
        <td class="col-num">${w.trade_count}</td>
        <td class="col-num">${fmtUsd(w.total_volume)}</td>
        <td class="col-num">${w.markets_traded}</td>
        <td class="col-num">${fmtUsd(w.avg_trade_size)}</td>
        <td class="col-num text-muted">${fmtTs(w.last_seen)}</td>
      </tr>`;
    })
    .join("");
}

export function initLeaderboardSort() {
  const sel = document.getElementById("leaderboard-sort");
  if (!sel) return;
  const keyMap = {
    volume: "total_volume",
    trade_count: "trade_count",
    avg_size: "avg_trade_size",
  };
  sel.addEventListener("change", () => {
    state.sort.leaderboard.key = keyMap[sel.value] || "total_volume";
    state.sort.leaderboard.dir = "desc";
    renderLeaderboard();
  });
}
