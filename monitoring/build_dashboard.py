"""Generate the Grafana dashboard JSON (import format) from a short spec.

    uv run python monitoring/build_dashboard.py > monitoring/grafana/vantage-point.json

Metric names below are what the OTLP metrics in ``observability/metrics.py`` become once a
Prometheus-compatible backend (Grafana Cloud, or a collector + Prometheus) stores them:
counters gain ``_total``, the seconds histogram gains ``_seconds``. Edit this file, not the JSON.
"""

from __future__ import annotations

import json

DS = {"type": "prometheus", "uid": "${DS_PROMETHEUS}"}
LOKI = {"type": "loki", "uid": "${DS_LOKI}"}


def panel(title, exprs, *, kind="timeseries", unit=None, w=12, h=8, legend_fmt=None, ds=DS):
    targets = []
    for i, expr in enumerate(exprs):
        target = {"refId": chr(65 + i), "expr": expr, "datasource": ds}
        if legend_fmt:
            target["legendFormat"] = legend_fmt[i] if isinstance(legend_fmt, list) else legend_fmt
        targets.append(target)
    p = {
        "type": kind,
        "title": title,
        "datasource": ds,
        "targets": targets,
        "gridPos": {"w": w, "h": h, "x": 0, "y": 0},
        "fieldConfig": {"defaults": {}, "overrides": []},
        "options": {},
    }
    if unit:
        p["fieldConfig"]["defaults"]["unit"] = unit
    return p


def layout(panels, cols=2):
    width = 24 // cols
    x = y = 0
    for i, p in enumerate(panels):
        p["id"] = i + 1
        p["gridPos"].update({"x": x, "y": y, "w": p["gridPos"].get("w", width)})
        x += p["gridPos"]["w"]
        if x >= 24:
            x = 0
            y += p["gridPos"]["h"]
    return panels


PANELS = layout(
    [
        panel(
            "Questions per minute by status",
            ["sum by (status) (rate(vp_ask_requests_total[5m]) * 60)"],
            legend_fmt="{{status}}",
        ),
        panel(
            "Questions per minute by persona",
            ["sum by (persona) (rate(vp_ask_requests_total[5m]) * 60)"],
            legend_fmt="{{persona}}",
        ),
        panel(
            "Answer latency p50 / p95",
            [
                "histogram_quantile(0.5, sum by (le) (rate(vp_ask_duration_seconds_bucket[5m])))",
                "histogram_quantile(0.95, sum by (le) (rate(vp_ask_duration_seconds_bucket[5m])))",
            ],
            unit="s",
            legend_fmt=["p50", "p95"],
        ),
        panel(
            "Model tokens per minute",
            ["sum by (direction) (rate(vp_llm_tokens_total[5m]) * 60)"],
            legend_fmt="{{direction}}",
        ),
        panel(
            "Tool calls per minute",
            ["sum by (tool) (rate(vp_tool_calls_total[5m]) * 60)"],
            legend_fmt="{{tool}}",
        ),
        panel(
            "Tool errors per minute",
            ['sum by (tool) (rate(vp_tool_calls_total{ok="false"}[5m]) * 60)'],
            legend_fmt="{{tool}}",
        ),
        panel(
            "Denied and blocked (last hour)",
            [
                'sum(increase(vp_ask_requests_total{status="denied"}[1h]))',
                "sum(increase(vp_blocked_total[1h]))",
            ],
            kind="stat",
            legend_fmt=["denied", "blocked by input screen"],
        ),
        panel(
            "Guardrails on vs off (last hour)",
            ["sum by (guardrails) (increase(vp_ask_requests_total[1h]))"],
            kind="stat",
            legend_fmt="{{guardrails}}",
        ),
        panel(
            "HTTP requests per minute by route and status",
            [
                "sum by (http_route, http_status_code) "
                "(rate(http_server_duration_milliseconds_count[5m]) * 60)"
            ],
            legend_fmt="{{http_route}} {{http_status_code}}",
            w=24,
        ),
        panel(
            "Application events",
            ['{service_name="vantage-point"} |= "event="'],
            kind="logs",
            ds=LOKI,
            w=24,
            h=10,
        ),
    ]
)

DASHBOARD = {
    "__inputs": [
        {
            "name": "DS_PROMETHEUS",
            "label": "Prometheus",
            "type": "datasource",
            "pluginId": "prometheus",
        },
        {"name": "DS_LOKI", "label": "Loki", "type": "datasource", "pluginId": "loki"},
    ],
    "title": "Vantage Point",
    "uid": "vantage-point",
    "schemaVersion": 39,
    "version": 1,
    "editable": True,
    "time": {"from": "now-6h", "to": "now"},
    "refresh": "30s",
    "tags": ["vantage-point"],
    "panels": PANELS,
}

if __name__ == "__main__":
    print(json.dumps(DASHBOARD, indent=2))
