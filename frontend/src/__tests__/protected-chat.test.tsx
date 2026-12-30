import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ChatPanel } from '../components/dashboard/ChatPanel';

const localSend = vi.fn();
vi.mock('../services/jarvis-api', () => ({ sendChatMessageStream: (...args: unknown[]) => localSend(...args) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete window.jarvisNative;
});

it('mounts only a rectangle, never transfers a local draft, and revokes on leaving Chat', async () => {
  const status = { available: true, canOpen: true, test: false, localCheck: false };
  const openHosted = vi.fn().mockResolvedValue(status);
  const revokeHosted = vi.fn().mockResolvedValue(status);
  let notify: (payload: { type: string }) => void = () => { throw new Error('missing lifecycle listener'); };
  const unsubscribe = vi.fn();
  Object.defineProperty(window, 'jarvisNative', { configurable: true, value: {
    onNativeCommand(callback: typeof notify) { notify = callback; return unsubscribe; },
    hostedStatus: async () => status, openHosted, revokeHosted,
  } });
  vi.stubGlobal('ResizeObserver', class {
    observe: () => void;
    constructor(callback: () => void) { this.observe = callback; }
    disconnect() {}
  });
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 80, 500, 420));
  const { unmount } = render(<ChatPanel full />);
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'local draft' } });
  fireEvent.click(await screen.findByRole('button', { name: 'Review NVIDIA access' }));
  await waitFor(() => expect(openHosted).toHaveBeenCalledWith({ x: 100, y: 80, width: 500, height: 420 }));
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(localSend).not.toHaveBeenCalled();
  act(() => notify({ type: 'hosted-view-closed' }));
  expect(revokeHosted).toHaveBeenCalledOnce();
  expect(openHosted).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: 'Review NVIDIA access' }));
  expect(openHosted).toHaveBeenCalledTimes(2);
  unmount();
  expect(unsubscribe).toHaveBeenCalledOnce();
  expect(revokeHosted).toHaveBeenCalledTimes(2);
});
