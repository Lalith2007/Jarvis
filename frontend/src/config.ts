const apiBase = window.jarvisNative?.backendOrigin
  ? `${window.jarvisNative.backendOrigin}/api`
  : (import.meta.env.VITE_API_URL ?? "/api").replace(/\/$/, "");
const wsOrigin = new URL(apiBase, window.location.href).origin.replace(/^http/, "ws");

export const FrontendConfig = {
  API_BASE: apiBase,
  API_DASHBOARD: `${apiBase}/dashboard`,
  WS_RUNTIME: `${wsOrigin}/ws/runtime`,
  FRONTEND_DEV_URL: "http://127.0.0.1:5173",
  FRONTEND_DEV_DASHBOARD: "http://127.0.0.1:5173/dashboard",
  VITE_DEV_SERVER: "http://127.0.0.1:5173"
};
