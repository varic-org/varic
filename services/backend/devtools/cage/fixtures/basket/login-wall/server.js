// Login-walled first screen (§8 basket). The dev server boots and `/` renders a real login
// form (a password field + a "Sign in" affordance) — login_walled(dump) should fire and the
// cage classifies `login_wall`, an honest success that feeds the Slice F login ladder.
//
// CAVEAT: login_wall depends on the login_walled() heuristic in preview_capture.py — confirm
// on the box that this markup trips it (password input + sign-in text is the usual signal).
const http = require('http');
const port = process.env.PORT || 5291;
const page =
  '<!doctype html><html><head><title>Sign in</title></head><body>' +
  '<main><h1>Sign in to continue</h1>' +
  '<form method="post" action="/login">' +
  '<label>Email <input type="email" name="email" autocomplete="username" /></label>' +
  '<label>Password <input type="password" name="password" autocomplete="current-password" /></label>' +
  '<button type="submit">Sign in</button>' +
  '</form></main></body></html>';
http
  .createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end(page);
  })
  .listen(port);
