const BACKEND_PORT = process.env.JARVIS_BACKEND_PORT ?? "8000";
if (!/^\d+$/.test(BACKEND_PORT) || Number(BACKEND_PORT) < 1 || Number(BACKEND_PORT) > 65535) {
  throw new Error("JARVIS_BACKEND_PORT must be an integer from 1 to 65535");
}
const API_BASE_URL = `http://127.0.0.1:${Number(BACKEND_PORT)}`;

const FrontendConfig = {
  BACKEND_PORT: String(Number(BACKEND_PORT)),
  BACKEND_ORIGIN: API_BASE_URL,
  API_BASE: `${API_BASE_URL}/api`,
  API_DASHBOARD: `${API_BASE_URL}/api/dashboard`,
  WS_PLATFORM: `${API_BASE_URL.replace(/^http/, "ws")}/ws/platform`,
  WS_RUNTIME: `${API_BASE_URL.replace(/^http/, "ws")}/ws/runtime`,
  FRONTEND_DEV_URL: "http://127.0.0.1:5173",
  FRONTEND_DEV_DASHBOARD: "http://127.0.0.1:5173/dashboard",
  VITE_DEV_SERVER: "http://127.0.0.1:5173"
};

module.exports = { FrontendConfig };
module.exports.default = { FrontendConfig };
