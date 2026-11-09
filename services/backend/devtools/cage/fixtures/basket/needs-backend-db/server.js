// DB-needing first screen (§8 basket). The dev server comes up (200, so the readiness poll
// passes), but `/` renders an EMPTY body because the data lives in a database the cage cannot
// reach (phase-2 is --network=none). classify_dump() sees no elements → needs_backend, an
// honest, actionable outcome (not a crash, not a hang).
//
// CAVEAT: whether the DOM-walk kernel treats a bare <body> as "no elements" is the deciding
// detail — confirm the code lands `needs_backend` (not `ok`) on the box; adjust the emptiness
// of this response if the kernel counts structural nodes.
const http = require('http');
const port = process.env.PORT || 5291;
http
  .createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end('<!doctype html><html><head></head><body></body></html>');
  })
  .listen(port);
