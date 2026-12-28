// API layer. Value/EV/probabilities/ranking are computed SERVER-SIDE; the
// frontend only consumes these responses.
import { api } from "./api";

// --- Value Betting Intelligence Engine (single source of truth) ---
export const fetchValueMatches = (opts = {}) =>
  // Production runs on a host that can cold-start, so the board gets a longer
  // leash than the 30s default: a timeout here leaves the page with no matches.
  api.get(`/value-matches${opts.limit ? `?limit=${opts.limit}` : ""}`, { timeout: 90000 }).then((r) => r.data);
export const fetchMatches = () => api.get("/matches").then((r) => r.data);
// Arbitrage (surebet) board across bookmakers.
export const fetchArbitrage = () => api.get("/arbitrage", { timeout: 90000 }).then((r) => r.data);
// Specific Bets board: every market with the matches most likely to land it.
export const fetchTopSpecificBets = () =>
  api.get("/specific-bets/top", { timeout: 90000 }).then((r) => r.data);
export const fetchMatchById = (id) => api.get(`/matches/${id}`).then((r) => r.data);
export const fetchLive = () => api.get(`/live`).then((r) => r.data.matches || []);
export const fetchResults = (ids, detail) =>
  api.get(`/results`, { params: { ids: (ids || []).join(","), detail: (detail || []).join(",") } }).then((r) => r.data.results || {});
export const fetchMatchAi = (id, lang = "en") =>
  api.get(`/matches/${id}/ai-analysis`, { params: { lang }, timeout: 90000 }).then((r) => r.data);
export const fetchNews = (params = {}) =>
  api.get(`/news`, { params }).then((r) => r.data);

// --- Entitlements / catalog (FREE/PRO gating + league browsing) ---
export const fetchEntitlements = () => api.get("/me/entitlements").then((r) => r.data);
export const fetchCatalogLeagues = () => api.get("/catalog/leagues").then((r) => r.data);
export const fetchCatalogMatches = (league) =>
  api.get(`/catalog/matches${league ? `?league=${encodeURIComponent(league)}` : ""}`).then((r) => r.data);
