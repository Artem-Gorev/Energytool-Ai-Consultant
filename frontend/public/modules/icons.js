const paths = {
  sparkles: `<g fill="currentColor" stroke="none">
    <path d="M8.6.6C9.5 5.6 11.7 7.8 16.6 8.6C11.7 9.5 9.5 11.7 8.6 16.6C7.7 11.7 5.5 9.5.6 8.6C5.5 7.8 7.7 5.6 8.6.6Z"/>
    <path d="M15.6 12.5C16.2 16 17.8 17.6 21.3 18.2C17.8 18.8 16.2 20.4 15.6 23.9C15 20.4 13.4 18.8 9.9 18.2C13.4 17.6 15 16 15.6 12.5Z"/>
    <path d="M21 7C21.3 8.7 22.1 9.5 23.8 9.8C22.1 10.1 21.3 10.9 21 12.6C20.7 10.9 19.9 10.1 18.2 9.8C19.9 9.5 20.7 8.7 21 7Z"/>
  </g>`,
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  reset: '<path d="M3.4 11a8.6 8.6 0 1 1 2.3 6.8M3 4.5v6.7h6.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  debug: '<path d="m8 7-5 5 5 5m8-10 5 5-5 5m-3.5-12-1 14"/>',
  arrow: '<path d="M12 20V4m-6 6 6-6 6 6"/>',
  down: '<path d="M12 4v16m-6-6 6 6 6-6"/>',
  left: '<path d="M20 12H4m6-6-6 6 6 6"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  more: '<path d="m6 9 6 6 6-6"/>',
  options: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  play: '<path d="M9 6.5 18 12l-9 5.5z"/>',
  bolt: '<path d="m13 2-8 11h6l-1 9 9-12h-6l1-8Z"/>',
  home: '<path d="m3 11 9-8 9 8M5 10v10h14V10m-9 10v-6h4v6"/>',
  chart: '<path d="M4 4v16h16M8 16v-4m5 4V8m5 8v-5"/>',
  phone: '<path d="M7 3H4.6A1.6 1.6 0 0 0 3 4.7C3.8 13.4 10.6 20.2 19.3 21a1.6 1.6 0 0 0 1.7-1.6V17a1.2 1.2 0 0 0-.9-1.2l-3.5-.9a1.2 1.2 0 0 0-1.2.4l-1.5 1.6a14.9 14.9 0 0 1-6.8-6.8l1.6-1.5a1.2 1.2 0 0 0 .4-1.2l-.9-3.5A1.2 1.2 0 0 0 7 3Z"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  message: '<path d="M20 4H4a1 1 0 0 0-1 1v13l4-3h13a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1Z"/><path d="M8 9.5h8"/>',
  trash: '<path d="M4 6h16M9 6V3h6v3M6 6l1 14a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>',
  error: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5m0 4h.01"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
  external: '<path d="M13 4h7v7m0-7-9 9m6-1v7H5V7h7"/>'
};

export function icon(name, size = 20) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24" width="' + size + '" height="' + size + '" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + (paths[name] ?? '') + '</svg>';
}
