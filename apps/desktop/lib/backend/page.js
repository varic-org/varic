// The window's page while there is no local server to load one from (./django.js).
const { stillMark, writingMark } = require('./mark');

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

/** What every page of the app's own is drawn in, so a launch does not change colour on the
 *  way from one to the next: the window before its first page, this page, and the cloud
 *  view's "can't reach" page (lib/cloudview-paint.js). */
function colours(dark) {
  return dark
    ? { bg: '#111111', fg: '#dddddd', muted: '#999999', soft: '#2a2a2a' }
    : { bg: '#faf9f6', fg: '#222222', muted: '#555555', soft: '#e6e4de' };
}

/** The shell pages' one filled button, in the app's palette (packages/ui's accent-solid and
 *  fg-on-accent): Iris unless Classic was picked — lib/theme.js DEFAULT_THEME. */
function accent(dark, palette) {
  if (palette === 'classic') return { bg: '#4a7c59', fg: '#ffffff' };
  return dark ? { bg: '#7D7AFF', fg: '#101040' } : { bg: '#5E5CE6', fg: '#ffffff' };
}

// A page of the app's own, for before there is a server and for when there will not be
// one. `data:`, so lib/webui.js's navigateInApp reads it as "nothing loaded yet".
// `restart` adds the way forward: a button on the app's existing 'restart' channel
// (preload.js `varic.restart`), which stops what is left and starts everything again.
// `starting` is the page of a start under way: the mark writing itself and no words. A
// sentence sits under the mark at rest; no sentence and no start is a blank page.
function pageUrl(text, { restart = false, dark = true, starting = false } = {}) {
  const c = colours(dark);
  const button = restart
    ? `<button style="-webkit-app-region:no-drag;margin-top:1.2em;padding:.5em 1.4em;font:inherit;color:${c.fg};`
      + `background:${c.soft};border:0;border-radius:6px" onclick="this.disabled=true;window.varic.restart()">Restart Varic</button>`
    : '';
  const mark = starting ? writingMark(c) : text ? stillMark() : '';
  const sentence = text
    ? `<p style="max-width:34em;margin:0;padding:0 2em;text-align:center">${escapeHtml(text)}${button && `<br>${button}`}</p>`
    : '';
  const html = '<!doctype html><meta charset="utf-8"><title>Varic</title>'
    + '<body style="margin:0;height:100vh;display:flex;flex-direction:column;gap:18px;align-items:center;justify-content:center;'
    + `font:15px/1.5 -apple-system,system-ui,sans-serif;background:${c.bg};color:${c.fg};-webkit-app-region:drag">`
    + `${mark}${sentence}</body>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = { accent, pageUrl, colours, escapeHtml };
