import atexit
import logging
import os
import threading

from agents_core import trace

try:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.trace import SpanKind, StatusCode, set_span_in_context
except ImportError:
    TracerProvider = None

log = logging.getLogger('varic.host_agent')

ENDPOINTS = ('OTEL_EXPORTER_OTLP_ENDPOINT', 'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT')
FLUSH_MS = 2000
_built: list = []
_lock = threading.Lock()


def tracer() -> trace.Tracer:
    with _lock:
        if not _built:
            _built.append(_build())
        return _built[0]


def seal() -> None:
    """Build the tracer, then take OTEL_* out of the box's environment: the exporter has read
    them, and no child (a check script, a setup) gets the collector's key."""
    tracer()
    for name in [n for n in os.environ if n.upper().startswith('OTEL_')]:
        del os.environ[name]


def flush() -> None:
    """The desktop's box ends with os._exit, which skips atexit."""
    if _built and isinstance(_built[0], Otel):
        _built[0].provider.force_flush(FLUSH_MS)


def _build() -> trace.Tracer:
    if not any(os.environ.get(k) for k in ENDPOINTS):
        return trace.NULL
    if TracerProvider is None:
        log.warning('%s is set but opentelemetry is not installed: agent turns are not traced. '
                    'Install varic-host-agent[otel].', ENDPOINTS[0])  # fmt: skip
        return trace.NULL
    name = os.environ.get('OTEL_SERVICE_NAME') or 'varic-agent'
    try:
        provider = TracerProvider(resource=Resource.create({'service.name': name}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        atexit.register(provider.shutdown)
    except Exception:
        log.exception('could not set up agent turn tracing')
        return trace.NULL
    return Otel(provider)


class Otel:
    def __init__(self, provider):
        self.provider = provider
        self.tracer = provider.get_tracer('varic.agents')

    def turn(self, *, agent_id, agent_name, session, turn_id, source, harness, provider, model):
        root = {
            'gen_ai.operation.name': 'invoke_agent',
            'gen_ai.agent.id': str(agent_id),
            'gen_ai.agent.name': agent_name,
            'gen_ai.conversation.id': f'{agent_id}:{session}',
            'varic.turn.id': turn_id,
            'varic.turn.source': source,
            'varic.harness': harness,
        }
        asked = {'gen_ai.provider.name': provider, 'gen_ai.request.model': model}
        return _Turn(self, f'invoke_agent {agent_name}', root, asked, model)


def _present(attributes):
    return {k: v for k, v in attributes.items() if v not in (None, '')}


def _usage(usage):
    return {
        'gen_ai.usage.input_tokens': usage.get('input', 0),
        'gen_ai.usage.output_tokens': usage.get('output', 0),
        'gen_ai.usage.cache_read.input_tokens': usage.get('cached', 0),
    }


class _Turn:
    def __init__(self, otel, name, root, asked, model):
        self.otel, self.model, self.open_tools = otel, model, {}
        self.asked = _present(asked)
        self.root = otel.tracer.start_span(
            name.strip(), kind=SpanKind.INTERNAL, attributes={**_present(root), **self.asked}
        )
        self.context = set_span_in_context(self.root)

    def _child(self, name, kind, attributes, start_ns=None):
        return self.otel.tracer.start_span(
            name, context=self.context, kind=kind, attributes=attributes, start_time=start_ns
        )

    def chat(self, model, usage, start_ns, end_ns):
        attributes = {'gen_ai.operation.name': 'chat', **self.asked, **_usage(usage),
                      **_present({'gen_ai.response.model': model})}  # fmt: skip
        name = f'chat {model or self.model or ""}'.strip()
        self._child(name, SpanKind.CLIENT, attributes, start_ns).end(end_time=end_ns)

    def tool_started(self, call_id, name):
        attributes = {'gen_ai.operation.name': 'execute_tool', 'gen_ai.tool.name': name,
                      'gen_ai.tool.call.id': call_id}  # fmt: skip
        self.open_tools[call_id] = self._child(
            f'execute_tool {name}', SpanKind.INTERNAL, _present(attributes)
        )

    def tool_ended(self, call_id, error):
        span = self.open_tools.pop(call_id, None)
        if span is None:
            return
        if error:
            span.set_attribute('error.type', 'tool_error')
            span.set_status(StatusCode.ERROR)
        span.end()

    def end(self, status, model, usage, error):
        for span in self.open_tools.values():
            span.end()
        self.root.set_attributes({**_present({'gen_ai.response.model': model}), **_usage(usage)})
        if usage.get('cost'):
            self.root.set_attribute('varic.cost_usd', float(usage['cost']))
        if status == 'failed':
            self.root.set_attribute('error.type', 'turn_failed')
            self.root.set_status(StatusCode.ERROR)
        self.root.end()
