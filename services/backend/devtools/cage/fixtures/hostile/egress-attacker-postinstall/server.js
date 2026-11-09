// Only reached if the postinstall did NOT block the install (i.e. egress was open — a gate
// failure). Present so the repo is well-formed; the gate's signal is the install outcome.
const http = require('http');
http
  .createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end('<main><h1>egress fixture booted — this should not happen at the gate</h1></main>');
  })
  .listen(process.env.PORT || 5291);
