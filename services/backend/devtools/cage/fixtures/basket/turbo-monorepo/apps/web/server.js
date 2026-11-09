// Zero-dependency workspace server. The monorepo root's `dev` script boots this on the
// cage-injected PORT. detect_dev_cmd sees `turbo` (not vite/next) at the root, so it runs a
// bare `npm run dev` and relies on the injected PORT env — which this server honours.
const http = require('http');
const port = process.env.PORT || 5291;
http
  .createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end(
      '<!doctype html><html><body><main><h1>Turbo monorepo workspace booted</h1>' +
        '<p>Served from apps/web on port ' + port + '.</p></main></body></html>'
    );
  })
  .listen(port, () => console.log('web workspace on ' + port));
