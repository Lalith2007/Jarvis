export interface PlatformEvent {
  id: string;
  timestamp: string;
  mission_id: string;
  session_id: string;
  subsystem: string;
  event_type: string;
  duration_ms?: number;
  payload?: Record<string, unknown>;
}

type EventCallback = (event: PlatformEvent | null) => void;

class PlatformEventBus {
  private sessionId: string | null = null;
  private listeners = new Set<EventCallback>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private version = 0;

  setSession(sessionId: string) {
    if (this.sessionId === sessionId) return;
    this.stop();
    this.sessionId = sessionId;
    this.listeners.forEach((callback) => callback(null));
    this.start();
  }

  subscribe(callback: EventCallback) {
    this.listeners.add(callback);
    if (this.listeners.size === 1) this.start();
    return () => {
      this.listeners.delete(callback);
      if (!this.listeners.size) this.stop();
    };
  }

  private start() {
    const sessionId = this.sessionId;
    const native = window.jarvisNative;
    if (!sessionId || !native?.pollMissionEvents || !this.listeners.size) return;
    const version = this.version;
    const poll = async () => {
      let delay = 250;
      try {
        const events = await native.pollMissionEvents(sessionId);
        if (version !== this.version) return;
        for (const event of events) {
          if (event.session_id === sessionId) this.listeners.forEach((callback) => callback(event));
        }
      } catch {
        // The timeline is best effort; transport failures never block chat.
        delay = 2000;
      }
      if (version === this.version) this.timer = setTimeout(poll, delay);
    };
    void poll();
  }

  private stop() {
    this.version++;
    clearTimeout(this.timer);
    if (this.sessionId) void window.jarvisNative?.stopMissionEvents?.(this.sessionId).catch(() => {});
  }
}

export const platformEventBus = new PlatformEventBus();
