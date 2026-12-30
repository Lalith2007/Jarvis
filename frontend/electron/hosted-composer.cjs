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
  let test = false;
  let lastTyped = '';
  let editing = false;
  let active = false;
  let reply = null;

  function controls() {
    input.disabled = !active || !!reply;
    send.disabled = input.disabled || !lastTyped.trim() || lastTyped !== input.value;
    cancel.disabled = !active;
    cancel.textContent = reply ? 'Interrupt and end' : 'End conversation';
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
    editing = active && !reply && event.isTrusted && input.value === lastTyped &&
      /^(insertText|insertCompositionText|delete\w+)$/.test(event.inputType);
    if (!editing) event.preventDefault();
  });
  input.addEventListener('input', event => {
    if (editing && event.isTrusted) lastTyped = input.value;
    else input.value = lastTyped;
    editing = false;
    controls();
  });
  form.addEventListener('submit', event => event.preventDefault());
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing && !event.repeat) void submit(event);
  });
  send.addEventListener('click', submit);
  async function submit(event) {
    event.preventDefault();
    if (!event.isTrusted || send.disabled || lastTyped !== input.value) return;
    const text = lastTyped.trim();
    append(`You: ${text}`);
    reply = append(test ? 'J.A.R.V.I.S. (Test): ' : 'J.A.R.V.I.S.: ');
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
  }
  authorize.addEventListener('click', async event => {
    if (!event.isTrusted || authorize.disabled) return;
    authorize.disabled = true;
    turns.replaceChildren();
    try {
      if (await ipcRenderer.invoke('jarvis:hosted-start')) return;
    } catch { /* unavailable */ }
    status.textContent = 'Authorization unavailable.';
    authorize.disabled = false;
  });
  cancel.addEventListener('click', event => {
    if (event.isTrusted && !cancel.disabled) void ipcRenderer.invoke('jarvis:hosted-cancel').catch(() => {});
  });
  ipcRenderer.on('jarvis:hosted-update', (_event, update) => {
    if (update.type === 'status') {
      const wasActive = active;
      test = update.test;
      document.querySelector('h1').textContent = test ? 'Offline Test conversation' : 'NVIDIA conversation';
      document.getElementById('scope').textContent = test ?
        'Simulated replies. Nothing is sent to NVIDIA. Up to 10 attempts over one minute.' :
        'Up to 10 requests in 15 minutes. NVIDIA receives your typed message and up to three completed exchanges from this conversation. No audio, files or tools.';
      authorize.textContent = test ? 'Authorize offline Test' : 'Review NVIDIA access';
      if (update.localCheck) {
        document.querySelector('h1').textContent = 'NVIDIA setup';
        document.getElementById('scope').textContent = 'Check the local connection between J.A.R.V.I.S. and its broker. No key, message or NVIDIA request is needed.';
        authorize.textContent = 'Run local check';
        if (update.storageCheck) {
          document.getElementById('scope').textContent = 'Save a disposable synthetic Keychain marker or verify and remove it on the next check. No account credential or NVIDIA request.';
          authorize.textContent = 'Run synthetic Keychain check';
        }
        form.hidden = true;
        form.style.display = 'none';
      }
      active = update.active;
      const wasDisabled = authorize.disabled;
      authorize.disabled = active || update.pending;
      if (wasDisabled && !authorize.disabled) authorize.focus({ preventScroll: true });
      status.textContent = update.message;
      limits.textContent = update.expiresAt ? `${update.remaining} attempts left · Expires at ${new Date(update.expiresAt).toLocaleTimeString()}` : '';
      if (!active && reply) {
        reply.textContent += ' [Not finalized]';
        reply = null;
      }
      if (!active) { editing = false; lastTyped = input.value = ''; }
      controls();
      if (active && !wasActive) input.focus();
    } else if (update.type === 'chunk' && reply) {
      reply.textContent += update.content;
      turns.scrollTop = turns.scrollHeight;
    } else if (update.type === 'done' && reply) {
      reply.dataset.mission = update.mission;
      if (!test && update.usage) {
        const usage = update.usage;
        append(`${usage.model} · ${usage.prompt_tokens} input + ${usage.completion_tokens} output = ${usage.total_tokens} tokens`);
      }
      reply = null;
      controls();
      if (active) input.focus();
    }
  });
}, { once: true });
