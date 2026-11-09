const http = require('http');
const port = process.env.PORT || 5291;
http
  .createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end(
      '<!doctype html><html><body><main><h1>postinstall-heavy booted</h1>' +
        '<p>Its postinstall ran offline against the pre-warm cache.</p></main></body></html>'
    );
  })
  .listen(port);
