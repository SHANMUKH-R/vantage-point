# Monitoring

Metrics and logs for the API, exported over OTLP and shown on one Grafana dashboard. It is
**off by default**: the app exports nothing unless `OTEL_ENABLED=true`.

```
app  --OTLP/HTTP-->  Grafana Cloud gateway (or a local collector)  -->  Prometheus + Loki  -->  Grafana
```

## What is recorded

From `src/vantage_point/observability/metrics.py`, labelled by persona, status and guardrails
state, never by content:

| Metric | What |
|---|---|
| `vp_ask_requests_total` | questions answered, by persona / status / guardrails |
| `vp_ask_duration_seconds` | wall time per question (histogram) |
| `vp_llm_calls_total`, `vp_llm_tokens_total` | model calls and tokens by provider and direction |
| `vp_tool_calls_total` | tool calls by tool and ok/error |
| `vp_blocked_total` | questions stopped by the input screen, by reason |
| `vp_citations` | citations per answered question (histogram) |
| `http_server_duration_*` | every HTTP request, from the FastAPI instrumentation |

One log event per question, `event=ask persona=… status=… llm_calls=… latency_ms=…`, on the
`vantage_point` logger. `tests/test_observability.py` fails if an event ever carries a question,
an answer or evidence text.

## Grafana Cloud (hosted backend)

1. In the Grafana Cloud portal open the stack, choose **OpenTelemetry → Configure**, create a
   token. The page shows an endpoint ending in `/otlp` and an `Authorization=Basic …` header.
2. Set three variables on the Render service (or locally):

   ```
   OTEL_ENABLED=true
   OTEL_EXPORTER_OTLP_ENDPOINT=https://otlp-gateway-<region>.grafana.net/otlp
   OTEL_EXPORTER_OTLP_HEADERS=Authorization=Basic <token>
   ```

   Enter the headers value **without quotation marks**. A quoted value is rejected by the
   OpenTelemetry library and echoed, token included, into the service log.
3. Import `monitoring/grafana/vantage-point.json` (Dashboards → New → Import), pick the
   stack's Prometheus and Loki data sources when asked.

Off switch: `OTEL_ENABLED=false`.

## Editing the dashboard

`monitoring/build_dashboard.py` generates the JSON. Edit the script, then:

```sh
uv run python monitoring/build_dashboard.py > monitoring/grafana/vantage-point.json
```
