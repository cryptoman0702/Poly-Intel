import { fmtTs, marketUrl, EVENT_LABELS } from "../core/format.js";
import { state, sortedRows } from "../core/state.js";

let settingsSaveTimer = null;

export function renderAlertSettings() {
  const container = document.getElementById("alert-settings-types");
  const master = document.getElementById("alert-telegram-master");
  const status = document.getElementById("alert-settings-status");
  const settings = state.alert_settings;

  if (!settings || !container || !master) return;

  master.checked = !!settings.telegram_enabled;
  master.onchange = () => saveAlertSettings({ telegram_enabled: master.checked });

  const types = settings.types || [];
  container.innerHTML = types
    .map((t) => {
      const disabled = !master.checked ? " disabled" : "";
      return `<div class="alert-settings__row">
        <label class="alert-toggle">
          <input type="checkbox" data-event-type="${t.id}" ${t.enabled ? "checked" : ""}${disabled} />
          <span class="alert-toggle__slider"></span>
        </label>
        <div class="alert-settings__label">
          <strong>${t.label}</strong>
          ${t.id === "smart_wallet_buy" ? '<span class="badge badge--accent">recommended</span>' : ""}
        </div>
      </div>`;
    })
    .join("");

  container.querySelectorAll("input[data-event-type]").forEach((input) => {
    input.addEventListener("change", () => {
      const events = {};
      container.querySelectorAll("input[data-event-type]").forEach((el) => {
        events[el.dataset.eventType] = el.checked;
      });
      saveAlertSettings({ events });
    });
  });

  const enabled = types.filter((t) => t.enabled).map((t) => t.label);
  status.textContent = settings.telegram_enabled
    ? enabled.length
      ? `Active: ${enabled.join(", ")}`
      : "No signals enabled"
    : "Telegram paused";
}

async function saveAlertSettings(partial) {
  const status = document.getElementById("alert-settings-status");
  if (status) status.textContent = "Saving…";
  try {
    const res = await fetch("/api/v1/alerts/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(partial),
    });
    if (!res.ok) throw new Error(`Save failed (${res.status})`);
    state.alert_settings = await res.json();
    renderAlertSettings();
    if (status) status.textContent = "Saved";
    clearTimeout(settingsSaveTimer);
    settingsSaveTimer = setTimeout(() => renderAlertSettings(), 2000);
  } catch (err) {
    console.error(err);
    if (status) status.textContent = "Error: " + err.message;
  }
}

export function renderEvents() {
  renderAlertSettings();

  const body = document.getElementById("events-body");
  const rows = sortedRows(state.events, "events");
  document.getElementById("events-count").textContent = rows.length;

  if (!rows.length) {
    body.innerHTML =
      '<tr><td colspan="5" class="table-empty">No alerts yet. Enable signals above and keep <code>run</code> active.</td></tr>';
    return;
  }

  body.innerHTML = rows
    .map((e) => {
      const label = EVENT_LABELS[e.event_type] || e.event_type;
      const slug = e.slug;
      const href = e.polymarket_url || marketUrl(slug);
      const closes = e.closes_in
        ? `<div class="text-muted market-closes">${e.closes_in}</div>`
        : "";
      const marketCell = href
        ? `<div class="market-link"><a href="${href}" target="_blank" rel="noopener">${href}</a>${closes}</div>`
        : closes || "—";
      return `<tr>
        <td>${fmtTs(e.created_ts)}</td>
        <td><span class="event-type">${label}</span></td>
        <td><strong>${e.headline || "—"}</strong></td>
        <td class="text-muted">${e.detail || "—"}</td>
        <td>${marketCell}</td>
      </tr>`;
    })
    .join("");
}
