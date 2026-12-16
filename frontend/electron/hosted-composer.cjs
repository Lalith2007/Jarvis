const { ipcRenderer } = require('electron');

window.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('typed');
  const form = document.getElementById('compose');
  const send = document.getElementById('send');
  const cancel = document.getElementById('cancel');
  const authorize = document.getElementById('authorize');
  const status = document.getElementById('status');
  const limits = document.getElementById('limits');
  const turns = document.getElementById('turns');
  let lastTyped = '';
  let active = false;
  let reply = null;

  function controls() {
    input.disabled = !active || !!reply;
    send.disabled = input.disabled || !lastTyped.trim() || lastTyped !== input.value;
    cancel.disabled = !active || !reply;
  }
  function append(text) {
    const line = document.createElement('p');
    line.textContent = text;
    turns.append(line);
    turns.scrollTop = turns.scrollHeight;
    return line;
  }
  for (const name of ['paste', 'drop', 'dragover']) input.addEventListener(name, event => event.preventDefault());
  input.addEventListener('beforeinput', event => {
    if (!event.isTrusted || !/^(insertText|insertCompositionText|delete\w+|historyUndo|historyRedo)$/.test(event.inputType)) {
      event.preventDefault();
    }
  });
  input.addEventListener('input', event => {
    if (event.isTrusted) lastTyped = input.value;
    controls();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!event.isTrusted || send.disabled || lastTyped !== input.value) return;
    const text = lastTyped.trim();
    append(`You: ${text}`);
    reply = append('J.A.R.V.I.S. (Test): ');
    lastTyped = input.value = '';
    controls();
    cancel.focus();
    let admitted = false;
    try { admitted = await ipcRenderer.invoke('jarvis:hosted-submit', text); } catch { /* unavailable */ }
    if (!admitted && reply) {
      reply.textContent = 'Message not sent.';
      reply = null;
      controls();
      if (active) input.focus();
    }
  });
  authorize.addEventListener('click', async event => {
    if (!event.isTrusted || authorize.disabled) return;
    authorize.disabled = true;
    turns.replaceChildren();
    try {
      if (await ipcRenderer.invoke('jarvis:hosted-start')) return;
    } catch { /* unavailable */ }
    status.textContent = 'Test authorization unavailable.';
    authorize.disabled = false;
  });
  cancel.addEventListener('click', event => {
    if (event.isTrusted && active && reply) void ipcRenderer.invoke('jarvis:hosted-cancel').catch(() => {});
  });
  ipcRenderer.on('jarvis:hosted-update', (_event, update) => {
    if (update.type === 'status') {
      const wasActive = active;
      active = update.active;
      authorize.disabled = active || update.pending;
      status.textContent = update.message;
      limits.textContent = update.expiresAt ? `${update.remaining} attempts left · Expires at ${new Date(update.expiresAt).toLocaleTimeString()}` : '';
      if (!active && reply) {
        reply.textContent += ' [Not finalized]';
        reply = null;
      }
      if (!active) lastTyped = input.value = '';
      controls();
      if (active && !wasActive) input.focus();
    } else if (update.type === 'chunk' && reply) {
      reply.textContent += update.content;
      turns.scrollTop = turns.scrollHeight;
    } else if (update.type === 'done' && reply) {
      reply.dataset.mission = update.mission;
      reply = null;
      controls();
      if (active) input.focus();
    }
  });
}, { once: true });
