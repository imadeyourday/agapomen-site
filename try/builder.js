(() => {
  const builder = document.getElementById('prompt-builder');
  const examples = document.getElementById('prompt-examples');
  const input = document.getElementById('source-text');
  const label = document.getElementById('input-label');
  const hint = document.getElementById('field-hint');
  const output = document.getElementById('prompt-text');
  const copy = document.getElementById('copy-prompt');
  const select = document.getElementById('select-prompt');
  const restore = document.getElementById('use-example');
  const status = document.getElementById('copy-status');
  const intents = {
    decision: { label: 'Your decision', hint: 'Name your options and what matters most to you.' },
    draft: { label: 'Your draft', hint: 'Use a sentence or two that you want to make clearer.' },
    claim: { label: 'Your claim', hint: 'Include the exact claim and where you heard or read it.' }
  };

  for (const sample of examples.querySelectorAll('[data-intent]')) {
    const intent = intents[sample.dataset.intent];
    intent.example = sample.querySelector('[data-example]').textContent.trim();
    intent.request = sample.querySelector('[data-request]').textContent.trim();
    intent.exampleHint = sample.querySelector('[data-example-hint]')?.textContent.trim() || intent.hint;
    intent.text = intent.example;
  }

  let current = intents[builder.querySelector('input[name="intent"]:checked').value];

  function renderPrompt() {
    const text = input.value.trim();
    current.text = input.value;
    restore.textContent = current.beforeRestore === undefined ? 'Restore example' : 'Undo restore';
    hint.textContent = text === current.example ? current.exampleHint : current.hint;
    output.textContent = text ? text + '\n\n' + current.request : 'Add your text to see your prompt.';
    output.classList.toggle('is-empty', !text);
    copy.disabled = !text;
    select.disabled = !text;
    status.textContent = '';
  }

  function showIntent(choice) {
    current = intents[choice];
    label.textContent = current.label;
    input.value = current.text;
    renderPrompt();
  }

  function selectText() {
    output.focus();
    const selection = window.getSelection();
    if (selection) {
      const range = document.createRange();
      range.selectNodeContents(output);
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = 'Prompt selected. Use your device’s Copy command.';
    } else {
      status.textContent = 'Select the prompt above and use your device’s Copy command.';
    }
  }

  for (const radio of builder.querySelectorAll('input[name="intent"]')) {
    radio.addEventListener('change', () => showIntent(radio.value));
  }
  input.addEventListener('input', () => {
    // A new edit supersedes the one-step restore. Drafts stay per task, in memory.
    delete current.beforeRestore;
    renderPrompt();
  });
  restore.addEventListener('click', () => {
    const undoing = current.beforeRestore !== undefined;
    if (undoing) {
      input.value = current.beforeRestore;
      delete current.beforeRestore;
    } else if (input.value !== current.example) {
      current.beforeRestore = input.value;
      input.value = current.example;
    } else {
      input.focus();
      return;
    }
    renderPrompt();
    status.textContent = undoing ? 'Your text is back.' : 'Example restored. Choose Undo restore to get your text back before editing.';
    input.focus();
  });
  select.addEventListener('click', selectText);
  copy.addEventListener('click', async () => {
    const prompt = output.textContent;
    if (!navigator.clipboard || !navigator.clipboard.writeText) {
      selectText();
      return;
    }
    try {
      await navigator.clipboard.writeText(prompt);
      if (output.textContent === prompt) status.textContent = 'Copied. Paste it into your AI assistant.';
    } catch {
      if (output.textContent === prompt) selectText();
    }
  });

  showIntent(builder.querySelector('input[name="intent"]:checked').value);
  examples.hidden = true;
  builder.hidden = false;
})();
