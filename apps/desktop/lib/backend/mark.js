// The Varic mark for the app's own pages (./page.js), which are drawn before there is a
// server or a bundle to import anything from. The two glyph paths, the gradient and the
// write (the 'v', then the loop, hold, dissolve) are packages/ui's VaricLoader, copied: the
// shell is plain Node outside the workspace and cannot import a .tsx. A change to the mark
// is made there first and carried here.
const GLYPH_V = 'M13 54 C13.29 58.57 14.63 61.45 17.19 65.19 C19.59 68.81 21.83 72.41 23.88 76.25 C27.35 82.74 31.16 89.01 34.97 95.30 C36.32 97.53 37.66 99.76 39 102 C39.46 102.77 39.93 103.53 40.41 104.32 C41.68 106.46 42.92 108.61 44.16 110.77 C44.54 111.44 44.93 112.10 45.33 112.79 C46.09 114.10 46.84 115.42 47.58 116.74 C50.46 121.67 53.78 125.39 59 128 C66.07 128.74 70.51 127.37 76.40 123.36 C79.66 120.40 81.31 117.31 83.29 113.42 C83.67 112.69 84.05 111.95 84.45 111.20 C85.66 108.87 86.86 106.53 88.06 104.19 C89.27 101.86 90.48 99.53 91.69 97.21 C92.44 95.77 93.19 94.32 93.93 92.87 C100.22 80.67 100.22 80.67 102.75 78.5 C106.23 77.73 109.56 78.12 113 79 C113.99 79.66 114.98 80.32 116 81 C116.99 81 117.98 81 119 81 C120.81 78.75 120.81 78.75 122 76 C121.15 73.39 120.38 72.25 118.08 70.73 C112.56 68.34 107.99 66.68 102 68.66 C93.73 72.28 89.46 79.33 85.65 87.20 C84.87 88.75 84.10 90.31 83.32 91.86 C82.12 94.28 80.93 96.71 79.74 99.13 C78.57 101.49 77.39 103.85 76.21 106.20 C75.87 106.92 75.52 107.65 75.16 108.39 C73.05 112.59 71.14 115.50 67 118 C63.69 118.75 63.69 118.75 61 119 C74.24 93.24 74.24 93.24 81.12 80.62 C81.56 79.82 82.00 79.01 82.45 78.18 C86.88 70.12 91.01 64.94 100 62 C107.60 60.92 113.95 61.77 120.88 65.03 C122.91 65.96 124.82 66.53 127 67 C127.99 64.69 128.98 62.38 130 60 C123.68 53.90 115.65 51.77 107.06 51.44 C97.03 51.77 89.03 55.36 81.72 62.16 C78.10 66.04 75.41 69.83 73.12 74.62 C70.29 80.53 67.16 86.26 64 92 C63.65 91.40 63.30 90.79 62.93 90.17 C43.15 56.30 43.15 56.30 35.23 52.77 C31.18 51.80 27.40 51.71 23.25 51.75 C22.48 51.74 21.72 51.73 20.93 51.73 C15.25 51.75 15.25 51.75 13 54 Z  M 26.00 61.00 C 31.37 60.49 33.80 61.70 38.00 65.00 C 39.57 67.18 40.88 69.19 42.16 71.52 C 42.52 72.15 42.88 72.77 43.25 73.41 C 44.39 75.39 45.51 77.38 46.62 79.38 C 47.75 81.36 48.89 83.34 50.02 85.31 C 50.72 86.54 51.42 87.77 52.11 89.00 C 53.72 91.85 55.39 94.57 57.25 97.26 C 59.00 100.00 59.00 100.00 58.94 102.56 C 57.90 105.27 56.59 107.58 55.00 110.00 C 50.98 105.37 48.06 100.21 45.00 94.94 C 43.85 92.97 42.70 91.01 41.55 89.04 C 40.97 88.04 40.38 87.05 39.78 86.02 C 38.03 83.06 36.26 80.11 34.48 77.18 C 33.93 76.26 33.37 75.35 32.80 74.41 C 31.74 72.66 30.68 70.92 29.61 69.17 C 29.13 68.39 28.66 67.60 28.17 66.80 C 27.75 66.11 27.33 65.42 26.90 64.71 C 26.00 63.00 26.00 63.00 26.00 61.00 Z';

const GLYPH_A = 'M134 59 C131.82 62.24 129.94 65.64 128.06 69.06 C127.53 70.00 127.01 70.95 126.46 71.92 C124.27 75.84 122.10 79.77 120.03 83.76 C119.52 84.72 119.02 85.69 118.5 86.69 C118.30 87.09 118.30 87.09 117.28 89.14 C115.74 91.38 114.54 92.08 112 93 C107.63 93.31 104.79 93.17 101 91 C100.01 91 99.02 91 98 91 C96.19 93.25 96.19 93.25 95 96 C95.38 98.12 95.38 98.12 97 100 C102.30 103.03 106.95 103.75 113 103 C120.66 100.89 124.86 95.59 128.81 88.96 C130.65 85.56 132.43 82.13 134.19 78.69 C135.38 76.35 136.58 74.02 137.79 71.70 C138.31 70.68 138.84 69.65 139.37 68.60 C142.33 63.88 145.77 62.54 151 61 C145.58 71.56 140.08 82.09 134.25 92.44 C133.83 93.21 133.40 93.98 132.97 94.78 C129.51 100.84 125.55 105.39 119.11 108.31 C111.71 110.13 105.34 110.28 98 108 C97.56 107.73 97.56 107.73 95.34 106.35 C94.95 106.13 94.95 106.13 93 105 C92.50 105.16 92.50 105.16 90 106 C88.81 109.06 88.81 109.06 88 112 C93.88 117.88 101.97 119.13 110 119.44 C118.21 119.22 125.11 116.30 132 112 C132.39 112.66 132.78 113.33 133.18 114.01 C137.37 120.63 141.24 125.03 149 127 C154.33 127.61 159.67 127.59 165 127 C165.66 126.34 166.32 125.68 167 125 C166.67 121.24 165.47 118.83 163.30 115.79 C160.04 111.08 157.04 106.25 154.12 101.31 C153.63 100.50 153.13 99.68 152.62 98.84 C148.01 91.01 148.01 91.01 149 86 C150.19 83.10 151.65 80.41 153.19 77.69 C153.60 76.93 154.01 76.18 154.43 75.40 C156.14 72.27 157.89 69.18 159.75 66.14 C163.38 60.18 163.38 60.18 162.81 55.94 C162.68 55.45 162.68 55.45 162 53 C152.40 49.80 141.27 51.99 134 59 Z  M 140.00 98.00 C 144.12 99.37 145.09 102.13 147.06 105.75 C 147.41 106.37 147.77 106.99 148.13 107.63 C 150.01 111.01 151.66 114.37 153.00 118.00 C 149.57 117.93 146.95 117.81 144.27 115.52 C 141.71 112.55 139.53 109.63 138.00 106.00 C 138.35 103.15 139.09 100.73 140.00 98.00 Z';

const VIEW_BOX = '10 45 160 90';
const WIDTH = 176;
const SECONDS = 3.6;

const glyphs = (v = '', a = '') => `<path fill-rule="evenodd" d="${GLYPH_V}"${v}/><path fill-rule="evenodd" d="${GLYPH_A}"${a}/>`;

const svg = (attrs, inner) => `<svg width="${WIDTH}" viewBox="${VIEW_BOX}" focusable="false" ${attrs}>${inner}</svg>`;

// The mark at rest, dimmed: above a sentence that says the app did not start.
function stillMark() {
  return svg('aria-hidden="true"', `<g fill="currentColor" opacity=".3">${glyphs()}</g>`);
}

// The mark writing itself in its own colours over a faint silhouette, and a thin line
// moving under it. No words: the only text is what a screen reader is told.
function writingMark({ soft }) {
  const gradient = '<stop offset="0" stop-color="#1B6E86"/><stop offset=".55" stop-color="#20B2AA"/><stop offset="1" stop-color="#3FD9C6"/>';
  const mask = (id, cls, x, width) => `<mask id="${id}" maskUnits="userSpaceOnUse" x="0" y="0" width="180" height="180">`
    + `<rect class="${cls}" x="${x}" y="0" width="${width}" height="180" fill="url(#vw)"/></mask>`;
  const css = '@keyframes bv{0%{transform:translateX(0)}38%,100%{transform:translateX(140px)}}'
    + '@keyframes ba{0%,40%{transform:translateX(0)}76%,100%{transform:translateX(110px)}}'
    + '@keyframes fd{0%,88%{opacity:1}96%,100%{opacity:0}}'
    + '@keyframes sl{0%{transform:translateX(-110%)}100%{transform:translateX(270%)}}'
    + `.bv{animation:bv ${SECONDS}s linear infinite}.ba{animation:ba ${SECONDS}s linear infinite}.fd{animation:fd ${SECONDS}s linear infinite}`
    + `.bar{width:128px;height:2px;border-radius:2px;overflow:hidden;background:${soft}}`
    + '.bar i{display:block;width:38%;height:100%;background:linear-gradient(90deg,#1B6E86,#20B2AA 55%,#3FD9C6);animation:sl 1.5s cubic-bezier(.45,0,.55,1) infinite}'
    + '@media (prefers-reduced-motion:reduce){.bv{animation:none;transform:translateX(140px)}.ba{animation:none;transform:translateX(110px)}'
    + '.fd,.bar i{animation:none}.bar i{width:100%;opacity:.4}}';
  const defs = `<defs><linearGradient id="vg" x1="0" y1="0" x2="1" y2="0">${gradient}</linearGradient>`
    + '<linearGradient id="vw" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="white"/><stop offset=".82" stop-color="white"/>'
    + '<stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>'
    + `${mask('mv', 'bv', -127, 132)}${mask('ma', 'ba', -24, 110)}</defs>`;
  return `<style>${css}</style>`
    + svg('role="status" aria-label="Varic is loading"', `${defs}<g fill="currentColor" opacity=".12">${glyphs()}</g>`
      + `<g class="fd" fill="url(#vg)">${glyphs(' mask="url(#mv)"', ' mask="url(#ma)"')}</g>`)
    + '<div class="bar"><i></i></div>';
}

module.exports = { stillMark, writingMark };
