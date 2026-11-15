import { formatTypography } from './typography.js';

// The parser builds DOM nodes from a small Markdown allowlist. Raw HTML is always plain text.
export function safeHref(value) {
  if (typeof value !== 'string') return null;
  try {
    const parsed = new URL(value);
    return ['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password ? parsed.href : null;
  } catch { return null; }
}
function inline(parent, text, depth = 0) {
  if (depth > 3) { parent.append(text); return; }
  const pattern = /`([^`\n]+)`|\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*\n]+)\*\*|__([^_\n]+)__|\*([^*\n]+)\*|_([^_\n]+)_/g;
  let start = 0;
  for (const m of text.matchAll(pattern)) {
    parent.append(text.slice(start, m.index));
    if (m[1]) {
      const code = document.createElement('code');
      code.textContent = m[1];
      parent.append(code);
    } else if (m[2]) {
      const href = safeHref(m[3]);
      if (href) {
        const a = document.createElement('a');
        a.href = href;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = m[2];
        parent.append(a);
      } else parent.append(m[2]);
    } else {
      const child = document.createElement(m[4] || m[5] ? 'strong' : 'em');
      inline(child, m[4] || m[5] || m[6] || m[7], depth + 1);
      parent.append(child);
    }
    start = m.index + m[0].length;
  }
  parent.append(text.slice(start));
}
export function markdown(text) {
  const frag = document.createDocumentFragment();
  const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
  const list = /^\s{0,3}([-*+] |\d+\. )(.+)$/;
  let pos = 0;
  while (pos < lines.length) {
    const line = lines[pos++];
    if (!line.trim()) continue;
    if (/^```/.test(line)) {
      const code = document.createElement('code');
      const contents = [];
      while (pos < lines.length && !/^```\s*$/.test(lines[pos])) contents.push(lines[pos++]);
      if (pos < lines.length) pos++;
      code.textContent = contents.join('\n');
      const pre = document.createElement('pre');
      pre.append(code);
      frag.append(pre);
    } else if (list.test(line)) {
      let current = list.exec(line);
      const ordered = /^\d/.test(current[1]);
      const group = document.createElement(ordered ? 'ol' : 'ul');
      if (ordered) group.start = parseInt(current[1], 10);
      do {
        const li = document.createElement('li');
        inline(li, current[2]);
        group.append(li);
        current = list.exec(lines[pos] ?? '');
        if (!current || ordered !== /^\d/.test(current[1])) break;
        pos++;
      } while (true);
      frag.append(group);
    } else if (/^#{1,6}\s/.test(line)) {
      const title = document.createElement('p');
      const strong = document.createElement('strong');
      inline(strong, line.replace(/^#{1,6}\s+/, ''));
      title.append(strong);
      frag.append(title);
    } else {
      const p = document.createElement(/^>\s/.test(line) ? 'blockquote' : 'p');
      inline(p, line.replace(/^>\s/, ''));
      while (pos < lines.length && lines[pos].trim() && !list.test(lines[pos]) && !/^(?:```|#{1,6}\s)/.test(lines[pos])) {
        p.append(document.createElement('br'));
        inline(p, lines[pos++].replace(/^>\s/, ''));
      }
      frag.append(p);
    }
  }
  formatTypography(frag);
  return frag;
}
