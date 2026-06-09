export function fmtUsd(n) {
  if (n == null || Number.isNaN(n)) return "—";
  return "$" + Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 });
}

export function fmtUsdPrecise(n) {
  if (n == null || Number.isNaN(n)) return "—";
  return "$" + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtTs(unix) {
  if (!unix) return "—";
  return new Date(unix * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function shortAddr(addr) {
  if (!addr || addr.length < 12) return addr || "—";
  return addr.slice(0, 6) + "…" + addr.slice(-4);
}

export function marketUrl(slug) {
  return slug ? `https://polymarket.com/event/${slug}` : null;
}

export function walletUrl(addr) {
  return addr ? `https://polymarket.com/profile/${addr}` : null;
}

/** In-app wallet detail page */
export function walletDetailUrl(addr) {
  if (!addr) return null;
  return `/wallet/${encodeURIComponent(addr.toLowerCase())}`;
}

export function walletLinkHtml(addr, { short = true, name = "" } = {}) {
  if (!addr) return "—";
  const href = walletDetailUrl(addr);
  const label = short ? shortAddr(addr) : addr;
  const nameHtml = name ? ` <span class="text-muted">${name}</span>` : "";
  return href
    ? `<a href="${href}" class="wallet-link"><code>${label}</code></a>${nameHtml}`
    : `<code>${label}</code>${nameHtml}`;
}

export function fmtProb(t) {
  let pct = t.probability_pct;
  if (pct == null && t.price != null) {
    const p = Number(t.price);
    if (!Number.isNaN(p) && p >= 0 && p <= 1) pct = p * 100;
  }
  if (pct == null || Number.isNaN(pct)) return "—";
  return pct.toFixed(1) + "%";
}

export function scoreClass(score) {
  if (score >= 100) return "score-elite";
  if (score >= 70) return "score-high";
  if (score >= 45) return "score-mid";
  return "score-low";
}

export function fmtScore(score) {
  if (score == null || Number.isNaN(score)) return "—";
  const n = Number(score);
  return n >= 100 ? n.toFixed(1) : String(Math.round(n));
}

export function parseFlags(json) {
  try {
    const f = JSON.parse(json || "[]");
    return Array.isArray(f) ? f : [];
  } catch {
    return [];
  }
}

export const EVENT_LABELS = {
  smart_wallet_buy: "Smart wallet",
  whale_buy: "Whale",
  smart_cluster_entry: "Cluster",
  position_building: "Building",
  spread_tightened: "Spread",
};
