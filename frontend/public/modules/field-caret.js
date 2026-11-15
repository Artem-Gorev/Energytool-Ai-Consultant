const textStyles = [
  'fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontStretch', 'fontVariant',
  'fontKerning', 'fontFeatureSettings', 'lineHeight', 'letterSpacing', 'wordSpacing',
  'textAlign', 'textIndent', 'direction', 'tabSize', 'overflowWrap', 'wordBreak'
];

export function mountFieldCaret(scope) {
  const mirror = document.createElement('div');
  const caret = document.createElement('span');
  mirror.className = 'caret-mirror';
  mirror.setAttribute('aria-hidden', 'true');
  caret.className = 'field-caret';
  caret.setAttribute('aria-hidden', 'true');
  caret.hidden = true;
  scope.append(mirror, caret);
  const range = document.createRange();
  let field = null;
  let frame = 0;
  let composing = false;
  const resize = new ResizeObserver(refresh);

  function refresh() {
    if (field && !frame) frame = requestAnimationFrame(draw);
  }

  function hide() {
    field?.removeAttribute('data-custom-caret');
    caret.hidden = true;
  }

  function clear() {
    if (!field) return;
    hide();
    resize.unobserve(field);
    field = null;
    composing = false;
  }

  function draw() {
    frame = 0;
    if (!field) return;
    if (document.activeElement !== field) {
      clear();
      return;
    }
    const index = field.selectionStart;
    if (composing || field.disabled || field.readOnly || index === null || index !== field.selectionEnd || !field.clientWidth) {
      hide();
      return;
    }

    const style = getComputedStyle(field);
    const multiline = field.tagName === 'TEXTAREA';
    const left = parseFloat(style.paddingLeft);
    const right = parseFloat(style.paddingRight);
    const top = parseFloat(style.paddingTop);
    const borderLeft = field.clientLeft;
    const borderTop = field.clientTop;
    for (const name of textStyles) mirror.style[name] = style[name];
    mirror.style.width = Math.max(0, field.clientWidth - left - right) + 'px';
    mirror.style.whiteSpace = multiline ? style.whiteSpace : 'pre';
    // Match wrapping with a DOM range. Only masked characters enter the mirror for passwords.
    const text = field.type === 'password' ? '•'.repeat(field.value.length) : field.value;
    mirror.textContent = multiline || !text ? text + '\u200b' : text;
    range.setStart(mirror.firstChild, index);
    range.collapse(true);
    const rect = range.getBoundingClientRect();
    const origin = mirror.getBoundingClientRect();
    const x = rect.left - origin.left + left + borderLeft - field.scrollLeft;
    const y = multiline
      ? rect.top + rect.height / 2 - origin.top + top + borderTop - field.scrollTop
      : borderTop + field.clientHeight / 2;
    mirror.textContent = '';
    const bounds = field.getBoundingClientRect();
    const hitX = bounds.left + Math.max(borderLeft + 1, Math.min(x, borderLeft + field.clientWidth - 1));
    if (!rect.height || x < borderLeft - 1 || x > borderLeft + field.clientWidth + 1 ||
        y < borderTop || y > borderTop + field.clientHeight ||
        document.elementFromPoint(hitX, bounds.top + y) !== field) {
      hide();
      return;
    }
    const gap = index > 0 && index === text.length ? 3 : 0;
    const offset = style.direction === 'rtl' ? -gap : gap;
    caret.style.setProperty('--caret-x', bounds.left + x + offset + 'px');
    caret.style.setProperty('--caret-y', bounds.top + y + 'px');
    caret.style.setProperty('--caret-height', Math.round(parseFloat(style.fontSize) * 1.24) + 'px');
    caret.hidden = false;
    field.setAttribute('data-custom-caret', '');
  }

  scope.addEventListener('focusin', ({ target }) => {
    if (!target.matches('input, textarea') || target.selectionStart === null) return;
    clear();
    field = target;
    resize.observe(field);
    refresh();
  });
  scope.addEventListener('focusout', ({ target }) => {
    if (target === field) clear();
  });
  scope.addEventListener('compositionstart', ({ target }) => {
    if (target !== field) return;
    composing = true;
    hide();
  });
  scope.addEventListener('compositionend', ({ target }) => {
    if (target !== field) return;
    composing = false;
    refresh();
  });
  for (const event of ['input', 'keyup', 'pointerup', 'select', 'scroll']) {
    scope.addEventListener(event, refresh, true);
  }
  window.addEventListener('scroll', refresh, { passive: true });
  window.addEventListener('resize', refresh);
  window.visualViewport?.addEventListener('scroll', refresh, { passive: true });
  window.visualViewport?.addEventListener('resize', refresh);
  document.addEventListener('selectionchange', refresh);
  document.fonts.ready.then(refresh);
  return refresh;
}
