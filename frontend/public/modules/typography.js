const shortWords = [
  'а', 'без', 'бы', 'в', 'во', 'для', 'да', 'до', 'за', 'и', 'из', 'из-за', 'из-под',
  'или', 'иль', 'ибо', 'если', 'к', 'как', 'ко', 'когда', 'либо', 'между', 'на', 'над', 'не', 'ни',
  'но', 'о', 'об', 'обо', 'от', 'перед', 'по', 'под', 'пока', 'после', 'при', 'про', 'ради',
  'с', 'со', 'сквозь', 'словно', 'то', 'у', 'хоть', 'хотя', 'чем', 'через', 'что', 'чтоб', 'чтобы'
];
const gap = '[ \t\u00a0\u202f]';
const word = '[\\p{L}\\p{N}\\p{M}_-]';
const orphan = new RegExp(
  '(?<!' + word + ')(' + shortWords.join('|') + ')' + gap + '+(?=["«„“‘(\\[]*[\\p{L}\\p{N}])',
  'giu'
);
const suffix = new RegExp(
  '(?<=[\\p{L}\\p{N}])' + gap + '+(?=(?:бы|б|же|ж|ли|ль)(?!' + word + '))',
  'giu'
);

// Nonbreaking spaces move a short word together with its neighbour at every width.
export function keepShortWords(value) {
  return String(value)
    .replace(orphan, (matched, shortWord) => shortWord.replaceAll('-', '\u2011') + '\u00a0'.repeat(matched.length - shortWord.length))
    .replace(suffix, spaces => '\u00a0'.repeat(spaces.length));
}

const skipped = 'script, style, code, pre, textarea, input, select, svg, canvas, .sr-only';
const block = 'address, article, aside, blockquote, br, button, dd, details, dialog, div, dl, dt, fieldset, figcaption, figure, footer, form, h1, h2, h3, h4, h5, h6, header, hr, label, li, main, nav, ol, p, section, summary, table, tbody, td, th, tr, ul, wbr';

export function formatTypography(root) {
  // Inline Markdown elements and links can sit between a short word and its neighbour.
  const runs = [];
  let run = [];
  function finishRun() {
    if (run.length) runs.push(run);
    run = [];
  }

  function collect(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      run.push(node);
      return;
    }
    if (node.nodeType === Node.ELEMENT_NODE && node.matches(skipped)) {
      if (node.matches('code, pre')) finishRun();
      return;
    }
    const separates = node.nodeType === Node.ELEMENT_NODE && node.matches(block);
    if (separates) finishRun();
    node.childNodes.forEach(collect);
    if (separates) finishRun();
  }

  collect(root);
  finishRun();
  for (const run of runs) {
    const original = run.map(node => node.data).join('');
    // Keep the string the same length so spaces across inline tags keep their own nodes.
    const formatted = keepShortWords(original);
    if (original === formatted) continue;
    let offset = 0;
    for (const node of run) {
      const end = offset + node.length;
      node.data = formatted.slice(offset, end);
      offset = end;
    }
  }
}
