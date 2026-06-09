import { fmtUsd, marketUrl } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

export function renderMarkets() {
  const body = document.getElementById("markets-body");
  const rows = sortedRows(state.markets, "markets");
  document.getElementById("markets-count").textContent = rows.length;

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="5" class="table-empty">No markets. Run <code>python -m poly_intel sync</code>.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((m) => {
      const title = m.title || m.slug || "—";
      const href = marketUrl(m.slug);
      const link = href
        ? `<a href="${href}" target="_blank" rel="noopener" title="${title}">${title}</a>`
        : title;
      const cat = m.category
        ? `<span class="category-tag">${m.category.split(",").slice(0, 2).join(" · ")}</span>`
        : "";
      return `<tr>
        <td><div class="market-link">${link}${cat}</div></td>
        <td class="text-muted">${m.category ? m.category.split(",")[0] : "—"}</td>
        <td class="col-num">${fmtUsd(m.volume)}</td>
        <td class="col-num">${fmtUsd(m.liquidity)}</td>
        <td>${m.end_date ? String(m.end_date).slice(0, 10) : "—"}</td>
      </tr>`;
    })
    .join("");
}
