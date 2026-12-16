(() => {
  const choices = document.getElementById('choices');
  const edits = document.getElementById('edits');
  const boundary = document.getElementById('space');
  const lines = [...document.querySelectorAll('#message span')];
  const options = [...edits.querySelectorAll('input')];
  const original = lines.map(line => line.textContent);

  function render() {
    edits.disabled = boundary.checked;
    document.getElementById('draft').hidden = boundary.checked;
    document.getElementById('unsent').hidden = !boundary.checked;
    lines.forEach((line, i) => {
      line.textContent = options[i].checked ? options[i].value : original[i];
    });
  }

  render();
  choices.addEventListener('change', render);
  window.addEventListener('pageshow', render);
  document.getElementById('alternative').hidden = true;
  choices.hidden = false;
})();
