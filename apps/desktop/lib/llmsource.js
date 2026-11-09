// The server prints every model exchange to stdout/stderr with each physical
// line prefixed '[llm] ' (R34 transparency log; per-line because the supervisor
// splits chunks on newlines). The shell re-sources those lines into the Debug
// drawer's dedicated 'llm' source, stripping the prefix before file/IPC.
const LLM_PREFIX = '[llm] ';

function resolveLlmSource(entry) {
  if (typeof entry.line === 'string' && entry.line.startsWith(LLM_PREFIX)) {
    return { ...entry, source: 'llm', line: entry.line.slice(LLM_PREFIX.length) };
  }
  return entry;
}

module.exports = { LLM_PREFIX, resolveLlmSource };
