const API_BASE = "/api/v1";

export async function fetchDashboard() {
  const res = await fetch(`${API_BASE}/dashboard`);
  if (!res.ok) throw new Error(`API ${res.status}`);
  return res.json();
}
