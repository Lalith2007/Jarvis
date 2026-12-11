import { Command, Menu, Search, Wifi, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { useDashboardSnapshot } from "../../hooks/useDashboard";
import { useJarvisStore } from "../../stores/use-jarvis-store";
import { formatUptime } from "../../utils/format";

export function Topbar() {
  const [now, setNow] = useState(new Date());
  const { data } = useDashboardSnapshot();
  const setSidebarOpen = useJarvisStore((state) => state.setSidebarOpen);
  const setCommandPaletteOpen = useJarvisStore((state) => state.setCommandPaletteOpen);

  useEffect(() => {
    let timer: number | undefined;
    const sync = () => {
      window.clearInterval(timer);
      if (document.hidden) return;
      setNow(new Date());
      timer = window.setInterval(() => setNow(new Date()), 1000);
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  // Use camelCase mapped fields from DTO
  const uptimeSeconds = data?.system?.uptimeSeconds;

  return (
    <header className="topbar">
      <button className="icon-button menu-button" onClick={() => setSidebarOpen(true)} aria-label="Open navigation"><Menu size={19} /></button>
      <div className="clock-block">
        <span className="clock">{now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
        <small>{now.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</small>
      </div>
      {uptimeSeconds !== undefined && <div className="top-stat uptime"><small>System uptime</small><strong>{formatUptime(uptimeSeconds)}</strong></div>}
      <button className="command-trigger" aria-label="Command JARVIS" onClick={() => setCommandPaletteOpen(true)}>
        <Search size={15} /><span>Command JARVIS</span><kbd><Command size={11} /> K</kbd>
      </button>
      <div
        className={`connection-badge ${data?.system ? "online" : "offline"}`}
        title={data?.system ? "System metrics available" : "System metrics unavailable"}
      >
        {data?.system ? <Wifi size={15} /> : <WifiOff size={15} />}
      </div>
    </header>
  );
}
