// The window's page while there is no local server to load one from (./django.js).
const { stillMark, writingMark } = require('./mark');
const { DEFAULT_THEME } = require('../theme');

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

// packages/ui/src/theme/tokens/colors.ts, copied (the shell is plain Node outside the
// workspace): bg.canvas, fg.default, fg.muted, bg.hover (`fill`: a quiet button, an option),
// border.default (`soft`: a hairline, the loading bar's track), accent.solid, fg.onAccent,
// danger.solid, and brand.solid (`brand`: the mark, the same under both palettes). A change to
// those tokens is made there first and carried here — `npm run check:palettes` fails until it is.
const look = (bg, fg, muted, fill, soft, accent, onAccent, danger, brand) => ({ bg, fg, muted, fill, soft, accent, onAccent, danger, brand });
const LOOKS = {
  iris: {
    light: look('#FDFDFE', '#171A2C', '#5F6584', '#EDEEF4', '#E2E4EC', '#5E5CE6', '#FFFFFF', '#D33338', '#5E5CE6'),
    dark: look('#0F1017', '#EDEEF5', '#8E93AE', '#1E2030', '#272939', '#7D7AFF', '#101040', '#FF6369', '#7D7AFF'),
  },
  classic: {
    light: look('#FFFFFF', '#151310', '#5D5850', '#F5F3EE', '#E6E3DC', '#3D7A58', '#F4F5F6', '#C9322A', '#5E5CE6'),
    dark: look('#0F1113', '#E4E6E9', '#7C8390', '#232830', '#2B2F35', '#4A9470', '#F4F5F6', '#D94F47', '#7D7AFF'),
  },
};

/** What every page of the app's own is drawn in, so a launch does not change colour on the
 *  way from one to the next: the window before its first page, this page, and the cloud
 *  view's "can't reach" page (lib/cloudview-paint.js). In the app's palette: the default
 *  (lib/theme.js DEFAULT_THEME) unless another was picked. */
function colours(dark, palette) {
  return (LOOKS[palette] || LOOKS[DEFAULT_THEME])[dark ? 'dark' : 'light'];
}

/** The shell pages' one filled button. */
function accent(dark, palette) {
  const c = colours(dark, palette);
  return { bg: c.accent, fg: c.onAccent };
}

// A page of the app's own, for before there is a server and for when there will not be
// one. `data:`, so lib/webui.js's navigateInApp reads it as "nothing loaded yet".
// `restart` adds the way forward: a button on the app's existing 'restart' channel
// (preload.js `varic.restart`), which stops what is left and starts everything again.
// `starting` is the page of a start under way: the mark writing itself and no words. A
// sentence sits under the mark at rest; no sentence and no start is a blank page.
function pageUrl(text, { restart = false, dark = true, palette = null, starting = false } = {}) {
  const c = colours(dark, palette);
  const button = restart
    ? `<button style="-webkit-app-region:no-drag;margin-top:1.2em;padding:.5em 1.4em;font:inherit;color:${c.fg};`
      + `background:${c.fill};border:0;border-radius:6px" onclick="this.disabled=true;window.varic.restart()">Restart Varic</button>`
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
