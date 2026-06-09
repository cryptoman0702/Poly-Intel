import { fmtUsd } from "../core/format.js";

export function renderStats(stats) {
  document.getElementById("stat-active-markets").textContent =
    (stats.active_markets ?? stats.markets_by_status?.active ?? 0).toLocaleString();
  document.getElementById("stat-trades").textContent = (stats.trades ?? 0).toLocaleString();
  document.getElementById("stat-wallets").textContent = (stats.wallets ?? 0).toLocaleString();
  document.getElementById("stat-volume").textContent = fmtUsd(stats.trade_volume_usd);
}
