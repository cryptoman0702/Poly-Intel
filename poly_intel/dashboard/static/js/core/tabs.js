import { state } from "./state.js";

const TAB_KEY = "poly-intel-tab";
const VALID_TABS = ["overview", "smart", "mirror", "edge", "events"];

export function initTabs() {
  const saved = sessionStorage.getItem(TAB_KEY);
  if (saved && VALID_TABS.includes(saved)) {
    activateTab(saved);
  } else {
    activateTab("smart");
  }

  document.querySelectorAll(".tab-nav__btn").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });
}

export function activateTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll(".tab-nav__btn").forEach((btn) => {
    const on = btn.dataset.tab === tabId;
    btn.classList.toggle("tab-nav__btn--active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    const on = panel.dataset.tabPanel === tabId;
    panel.classList.toggle("tab-panel--active", on);
    panel.hidden = !on;
  });
  try {
    sessionStorage.setItem(TAB_KEY, tabId);
  } catch {
    /* ignore */
  }
}
