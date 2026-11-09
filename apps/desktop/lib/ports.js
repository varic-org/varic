// Free-port selection on 127.0.0.1. Pure-ish: binds a real socket to ask the OS
// for an ephemeral port, then releases it. Injectable server factory for tests.
const net = require('net');

function freePort(createServer = net.createServer) {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close((err) => (err ? reject(err) : resolve(port)));
    });
  });
}

module.exports = { freePort };
