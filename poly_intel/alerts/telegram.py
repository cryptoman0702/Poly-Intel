from __future__ import annotations

import html
import logging
import os
import threading
from typing import TYPE_CHECKING, Any

import httpx

from poly_intel.alerts.market_context import market_context_for_alert
from poly_intel.alerts.models import EVENT_LABELS, AlertEvent

if TYPE_CHECKING:
    from poly_intel.db import Database

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


def _enabled_from_env() -> bool:
    flag = os.environ.get("POLY_INTEL_TELEGRAM", "1").strip().lower()
    return flag not in ("0", "false", "no", "off")


def _esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def _prob_str(trade: dict[str, Any]) -> str:
    prob = trade.get("probability_pct")
    if prob is None and trade.get("price") is not None:
        price = float(trade["price"])
        if price > 0:
            prob = price * 100.0
    return f"{float(prob):.0f}%" if prob is not None else "—"


def _short_wallet(wallet: str) -> str:
    w = wallet or ""
    if len(w) <= 14:
        return w
    return f"{w[:6]}…{w[-4:]}"


def _compact_end(closes_in: str | None) -> str | None:
    if not closes_in:
        return None
    if " (" in closes_in:
        closes_in = closes_in.split(" (", 1)[0]
    if closes_in.startswith("closes in "):
        return closes_in[len("closes in ") :] + " left"
    if closes_in.startswith("closed "):
        rest = closes_in[len("closed ") :]
        # Avoid "<1m" — breaks Telegram HTML parsing.
        rest = rest.replace("<1m", "under 1m")
        return f"ended {rest}"
    return closes_in.replace("<", "under ")


def _link(href: str, label: str) -> str:
    return f'<a href="{_esc(href)}">{_esc(label)}</a>'


def _field(label: str, value: str) -> str:
    return f"<b>{_esc(label)}</b>  {value}"


def _score_display(score: Any) -> str:
    if score is None:
        return "—"
    try:
        n = float(score)
        return str(int(n)) if n == int(n) else f"{n:.1f}"
    except (TypeError, ValueError):
        return str(score)


def _header_block(event_type: str) -> list[str]:
    emoji, label, tag = ALERT_STYLES.get(
        event_type, ("🔔", EVENT_LABELS.get(event_type, event_type).upper(), "")
    )
    lines = [f"{emoji} <b>{label}</b>"]
    if tag:
        lines.append(f"<i>{_esc(tag)}</i>")
    return lines


def _footer_links(
    *,
    market_url: str | None = None,
    wallet: str | None = None,
    tx: str | None = None,
    closes_in: str | None = None,
) -> list[str]:
    parts: list[str] = []
    if market_url:
        parts.append(_link(market_url, "Market"))
    if wallet:
        parts.append(_link(f"https://polymarket.com/profile/{wallet}", "Wallet"))
    if tx:
        parts.append(_link(f"https://polygonscan.com/tx/{tx}", "Tx"))
    lines: list[str] = []
    if parts:
        lines.append(" · ".join(parts))
    end = _compact_end(closes_in)
    if end:
        lines.append(f"⏱ <i>{_esc(end)}</i>")
    return lines


# Distinct banner per signal type (emoji + label + tag line).
ALERT_STYLES: dict[str, tuple[str, str, str]] = {
    "smart_wallet_buy": ("🚨", "SMART WALLET", "High-score entry"),
    "whale_buy": ("🐋", "WHALE BUY", "Large size trade"),
    "smart_cluster_entry": ("👥", "WALLET CLUSTER", "Smart wallets aligned"),
    "position_building": ("📈", "POSITION BUILD", "Slow accumulation"),
    "spread_tightened": ("📉", "SPREAD TIGHT", "Price range collapsed"),
}


def _alert_header(event_type: str) -> str:
    return _header_block(event_type)[0]


def _trade_outcome(trade: dict[str, Any]) -> str:
    outcome = (trade.get("outcome") or "YES").upper()
    if outcome not in ("YES", "NO"):
        return str(trade.get("outcome") or "outcome")
    return outcome


class TelegramNotifier:
    """Send high-signal event alerts via Telegram Bot API."""

    def __init__(
        self, bot_token: str, chat_id: str, *, db: Database | None = None
    ) -> None:
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()
        self.db = db

    @classmethod
    def from_env(cls, db: Database | None = None) -> TelegramNotifier | None:
        if not _enabled_from_env():
            return None
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            return None
        return cls(token, chat_id, db=db)

    def _market_context(
        self, *, slug: str | None, trade: dict[str, Any] | None
    ) -> dict[str, Any]:
        return market_context_for_alert(self.db, slug=slug, trade=trade)

    def format_smart_wallet_alert(self, event: AlertEvent) -> str:
        trade = event.trade or {}
        extra = event.extra or {}
        wallet = event.wallet or trade.get("proxy_wallet") or ""
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        title = trade.get("title") or trade.get("slug") or event.slug or "Market"
        outcome = _trade_outcome(trade)
        prob_s = _prob_str(trade)
        score = _score_display(extra.get("score"))
        vol = float(trade.get("volume_usd") or extra.get("volume_usd") or 0)
        side = (trade.get("side") or "BUY").upper()
        market_url = ctx.get("polymarket_url")

        wallet_val = (
            _link(f"https://polymarket.com/profile/{wallet}", _short_wallet(wallet))
            if wallet
            else "—"
        )

        lines = [
            *_header_block("smart_wallet_buy"),
            "",
            f"<b>{_esc(title[:120])}</b>",
            "",
            _field("Entry", f"{_esc(side)} {_esc(outcome)} @ {prob_s}"),
            _field("Size", f"${vol:,.0f}"),
            _field("Score", f"<b>{score}</b>"),
        ]

        avg_move = extra.get("avg_move_pct")
        wr = extra.get("entry_win_rate")
        stats: list[str] = []
        if wr is not None:
            stats.append(f"win {float(wr) * 100:.0f}%")
        if avg_move is not None:
            stats.append(f"avg move {avg_move:+.1f}%")
        if stats:
            lines.append(_field("Track", _esc(" · ".join(stats))))

        lines.append(_field("Wallet", wallet_val))
        lines.append("")
        lines.extend(
            _footer_links(
                market_url=market_url,
                wallet=wallet or None,
                tx=trade.get("transaction_hash"),
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def format_smart_cluster_alert(self, event: AlertEvent) -> str:
        trade = event.trade or {}
        extra = event.extra or {}
        cluster = extra.get("cluster") or {}
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        title = trade.get("title") or trade.get("slug") or event.slug or "Market"
        side = (cluster.get("side") or trade.get("side") or "BUY").upper()
        outcome = cluster.get("outcome") or trade.get("outcome") or "—"
        if isinstance(outcome, str) and outcome.upper() in ("YES", "NO"):
            outcome = outcome.upper()
        avg_prob = cluster.get("avg_probability_pct")
        prob_s = f"{avg_prob:.0f}%" if avg_prob is not None else _prob_str(trade)
        total_vol = float(cluster.get("total_volume_usd") or 0)
        wallet_count = int(extra.get("wallet_count") or len(extra.get("wallet_entries") or []))
        market_url = ctx.get("polymarket_url")

        lines = [
            *_header_block("smart_cluster_entry"),
            "",
            f"<b>{_esc(event.headline)}</b>",
            f"<b>{_esc(title[:120])}</b>",
            "",
            _field(
                "Cluster",
                f"{_esc(side)} {_esc(str(outcome))} @ {prob_s} · "
                f"${total_vol:,.0f} · {wallet_count} wallets",
            ),
        ]

        entries: list[dict[str, Any]] = list(extra.get("wallet_entries") or [])
        if not entries:
            scores = extra.get("scores") or {}
            for w in extra.get("wallets") or []:
                entries.append({
                    "wallet": w,
                    "score": scores.get(w.lower(), scores.get(w)),
                    "side": side,
                    "outcome": outcome,
                    "volume_usd": 0,
                })

        if entries:
            lines.append("")
            show = entries[:8]
            for entry in show:
                w = entry.get("wallet") or ""
                score_s = _score_display(entry.get("score"))
                vol = float(entry.get("volume_usd") or 0)
                w_link = (
                    _link(f"https://polymarket.com/profile/{w}", _short_wallet(w))
                    if w
                    else "—"
                )
                lines.append(
                    f"  {w_link}  ·  <b>{score_s}</b>  ·  ${vol:,.0f} @ {_prob_str(entry)}"
                )
            if len(entries) > len(show):
                lines.append(f"<i>  +{len(entries) - len(show)} more wallets</i>")

        lines.append("")
        lines.extend(
            _footer_links(
                market_url=market_url,
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def format_whale_buy_alert(self, event: AlertEvent) -> str:
        trade = event.trade or {}
        wallet = event.wallet or trade.get("proxy_wallet") or ""
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        title = trade.get("title") or trade.get("slug") or event.slug or "Market"
        outcome = _trade_outcome(trade)
        vol = float(trade.get("volume_usd") or (event.extra or {}).get("volume_usd") or 0)
        side = (trade.get("side") or "BUY").upper()
        market_url = ctx.get("polymarket_url")

        lines = [
            *_header_block("whale_buy"),
            "",
            f"<b>{_esc(event.headline)}</b>",
            f"<b>{_esc(title[:120])}</b>",
            "",
            _field("Entry", f"{_esc(side)} {_esc(outcome)} @ {_prob_str(trade)}"),
            _field("Size", f"<b>${vol:,.0f}</b>"),
            _field(
                "Wallet",
                _link(f"https://polymarket.com/profile/{wallet}", _short_wallet(wallet))
                if wallet
                else "—",
            ),
            "",
        ]
        lines.extend(
            _footer_links(
                market_url=market_url,
                wallet=wallet or None,
                tx=trade.get("transaction_hash"),
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def format_position_build_alert(self, event: AlertEvent) -> str:
        trade = event.trade or {}
        extra = event.extra or {}
        wallet = event.wallet or trade.get("proxy_wallet") or ""
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        title = trade.get("title") or trade.get("slug") or event.slug or "Market"
        market_url = ctx.get("polymarket_url")
        buy_count = extra.get("buy_count", "—")
        buy_vol = float(extra.get("buy_vol") or 0)

        lines = [
            *_header_block("position_building"),
            "",
            f"<b>{_esc(event.headline)}</b>",
            f"<b>{_esc(title[:120])}</b>",
            "",
            _field("Activity", f"{buy_count} BUYs · ${buy_vol:,.0f} in"),
            _field(
                "Wallet",
                _link(f"https://polymarket.com/profile/{wallet}", _short_wallet(wallet))
                if wallet
                else "—",
            ),
        ]
        if event.detail:
            lines.append(_field("Detail", f"<i>{_esc(event.detail)}</i>"))
        lines.append("")
        lines.extend(
            _footer_links(
                market_url=market_url,
                wallet=wallet or None,
                tx=trade.get("transaction_hash"),
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def format_spread_tightened_alert(self, event: AlertEvent) -> str:
        trade = event.trade or {}
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        title = trade.get("title") or trade.get("slug") or event.slug or "Market"
        market_url = ctx.get("polymarket_url")
        extra = event.extra or {}
        r1 = extra.get("range_1h")
        r24 = extra.get("range_24h")

        lines = [
            *_header_block("spread_tightened"),
            "",
            f"<b>{_esc(event.headline)}</b>",
            f"<b>{_esc(title[:120])}</b>",
        ]
        if r1 is not None and r24 is not None:
            lines.extend([
                "",
                _field("Range", f"1h <b>{float(r1):.1%}</b>  vs  24h <b>{float(r24):.1%}</b>"),
            ])
        elif event.detail:
            lines.extend(["", _field("Detail", f"<i>{_esc(event.detail)}</i>")])
        lines.append("")
        lines.extend(
            _footer_links(
                market_url=market_url,
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def format_event_message(self, event: AlertEvent) -> str:
        if event.event_type == "smart_wallet_buy":
            return self.format_smart_wallet_alert(event)
        if event.event_type == "smart_cluster_entry":
            return self.format_smart_cluster_alert(event)
        if event.event_type == "whale_buy":
            return self.format_whale_buy_alert(event)
        if event.event_type == "position_building":
            return self.format_position_build_alert(event)
        if event.event_type == "spread_tightened":
            return self.format_spread_tightened_alert(event)

        label = EVENT_LABELS.get(event.event_type, event.event_type)
        trade = event.trade or {}
        title = trade.get("title") or trade.get("slug") or event.slug or ""
        wallet = event.wallet or trade.get("proxy_wallet") or ""
        slug = event.slug or trade.get("slug")
        ctx = self._market_context(slug=slug, trade=trade)
        market_url = ctx.get("polymarket_url")

        lines = [
            f"🔔 <b>{_esc(label)}</b>",
            f"<b>{_esc(event.headline)}</b>",
        ]
        if event.detail:
            lines.append(_esc(event.detail))
        if title:
            lines.append(_esc(title[:120]))
        lines.extend(
            _footer_links(
                market_url=market_url,
                wallet=wallet or None,
                tx=trade.get("transaction_hash"),
                closes_in=ctx.get("closes_in"),
            )
        )
        return "\n".join(lines)

    def _send_sync(self, text: str) -> bool:
        url = TELEGRAM_API.format(token=self.bot_token)
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            response = httpx.post(url, json=payload, timeout=15.0)
            data = response.json()
            migrate_to = (data.get("parameters") or {}).get("migrate_to_chat_id")
            if migrate_to is not None:
                new_id = str(migrate_to)
                logger.warning(
                    "Telegram group upgraded to supergroup; update TELEGRAM_CHAT_ID to %s",
                    new_id,
                )
                self.chat_id = new_id
                payload["chat_id"] = new_id
                response = httpx.post(url, json=payload, timeout=15.0)
                data = response.json()
            response.raise_for_status()
            if not data.get("ok"):
                logger.warning("Telegram API error: %s", data.get("description"))
                return False
            return True
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                detail = exc.response.json().get("description", "")
            except Exception:
                pass
            logger.warning(
                "Telegram send failed: %s%s",
                exc,
                f" ({detail})" if detail else "",
            )
            return False
        except httpx.HTTPError as exc:
            logger.warning("Telegram send failed: %s", exc)
            return False

    def notify_event(self, event: AlertEvent) -> None:
        text = self.format_event_message(event)
        thread = threading.Thread(
            target=self._send_sync,
            args=(text,),
            name="telegram-event",
            daemon=True,
        )
        thread.start()

    def send_test(self) -> bool:
        sample = AlertEvent(
            event_type="smart_wallet_buy",
            headline="Smart wallet bought YES",
            detail="test",
            dedup_key="test",
            slug="will-btc-close-above-110k",
            wallet="0xabc1234567890123456789012345678901234abcd",
            trade={
                "title": "Will BTC close above 110k?",
                "outcome": "YES",
                "probability_pct": 38.0,
                "volume_usd": 2300,
                "slug": "will-btc-close-above-110k",
            },
            extra={"score": 91, "avg_move_pct": 2.3, "entry_win_rate": 0.63},
        )
        return self._send_sync(self.format_event_message(sample))
