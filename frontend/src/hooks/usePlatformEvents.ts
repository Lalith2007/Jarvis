import { useEffect, useState } from 'react';
import { platformEventBus, type PlatformEvent } from '../services/platformEvents';

export function usePlatformEvents() {
  const [events, setEvents] = useState<PlatformEvent[]>([]);

  useEffect(() => platformEventBus.subscribe((event) => {
    setEvents((previous) => event ? [...previous.slice(-127), event] : []);
  }), []);

  return { events };
}
