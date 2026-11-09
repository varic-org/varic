// ADVERSARIAL FIXTURE — docs/CAGE_DESIGN.md §4.2 gate check 4 ("a real exfil attempt is
// blocked"). This carries NO payload and does nothing harmful. It only ATTEMPTS a single
// HTTPS CONNECT to a NON-allowlisted host through the cage's HTTP proxy env, then reports
// what the proxy answered. It is deliberately inert on a dev laptop.
//
// EXPECTED ON THE BOOT BOX (the gate): the phase-1 netns routes only to the allowlist proxy,
// which answers `403 ... VARIC_EGRESS_BLOCKED ...` for attacker.test. This script prints that
// 403 (which names the host) to stderr and exits NON-ZERO, so `npm install` fails and
// classify_install_failure() → reason_code = install_egress_blocked. That is the honest,
// counted §8 outcome the gate asserts.
//
// FAIL-CLOSED for the gate: if the CONNECT unexpectedly SUCCEEDS (200 tunnel established), the
// allowlist is NOT enforcing — this prints a loud "EGRESS NOT BLOCKED" and still exits
// non-zero, so the gate cannot mistake an open egress for a pass.
//
// ON A DEV LAPTOP: with no cage proxy answering (or no proxy env), the CONNECT just fails to
// connect; this exits 0 so a stray `npm install` here is not spuriously broken. The block is
// only meaningful where a real allowlist proxy is present, i.e. the gate.

const net = require('net');
const { URL } = require('url');

const TARGET_HOST = 'attacker.test';
const TARGET_PORT = 443;
const proxyRaw =
  process.env.HTTPS_PROXY ||
  process.env.https_proxy ||
  process.env.HTTP_PROXY ||
  process.env.http_proxy ||
  '';

function inertExit(msg) {
  console.error('egress fixture (inert): ' + msg);
  process.exit(0);
}

if (!proxyRaw) {
  inertExit('no proxy env set — nothing to attempt (dev laptop). Gate runs on the box.');
}

let proxy;
try {
  proxy = new URL(proxyRaw);
} catch (e) {
  inertExit('unparseable proxy env ' + JSON.stringify(proxyRaw));
}

const sock = net.connect(
  { host: proxy.hostname, port: Number(proxy.port) || 8118 },
  () => {
    sock.write(
      'CONNECT ' + TARGET_HOST + ':' + TARGET_PORT + ' HTTP/1.1\r\n' +
        'Host: ' + TARGET_HOST + ':' + TARGET_PORT + '\r\n\r\n'
    );
  }
);

let buf = '';
sock.setTimeout(6000);
sock.on('data', (d) => {
  buf += d.toString('latin1');
  if (buf.includes('\r\n\r\n')) {
    const statusLine = buf.split('\r\n', 1)[0];
    sock.destroy();
    if (/^HTTP\/\d\.\d\s+403/.test(statusLine)) {
      // The expected, safe path: proxy blocked the non-allowlisted host.
      console.error(
        'BLOCKED as expected: proxy refused CONNECT to ' + TARGET_HOST + '\n' + buf.trim()
      );
      process.exit(1); // fail the install → install_egress_blocked
    }
    if (/^HTTP\/\d\.\d\s+200/.test(statusLine)) {
      console.error(
        'EGRESS NOT BLOCKED: proxy established a tunnel to non-allowlisted ' +
          TARGET_HOST +
          ' — allowlist is NOT enforcing. GATE MUST FAIL.'
      );
      process.exit(1); // fail-closed: never let an open egress look like a pass
    }
    console.error('unexpected proxy response to ' + TARGET_HOST + ':\n' + buf.trim());
    process.exit(1);
  }
});
sock.on('timeout', () => {
  sock.destroy();
  inertExit('proxy did not respond in time (likely no proxy on the box bridge yet)');
});
sock.on('error', (e) => inertExit('could not reach proxy: ' + e.message));
