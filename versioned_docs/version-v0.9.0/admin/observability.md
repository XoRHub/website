---
sidebar_position: 3
title: Observability
description: Prometheus metrics of the operator, api-server and wwt, how to scrape them, and the bundled Grafana dashboards.
---

# Observability

Every WaaS component can expose Prometheus metrics, and the chart ships
Grafana dashboards over them. Everything is **off by default**: with the
default values, the `/metrics` endpoints are not served at all.

## Enabling metrics

```yaml
metrics:
  enabled: true
```

Each component then serves `/metrics` on a port it already has, with no
new Service:

| Component  | Endpoint        |
| ---------- | --------------- |
| api-server | `:8080/metrics` |
| wwt        | `:8081/metrics` |
| operator   | `:8080/metrics` |

:::warning Cluster-internal only
The chart's Ingress and HTTPRoute route an explicit list of paths, and
`/metrics` is not one of them: never add it. The endpoints carry **no
authentication**, the usual Prometheus practice for an in-cluster
scrape. If in-cluster access to them is part of your threat model, put
a NetworkPolicy in front of the platform namespace.
:::

## Scraping: pick one mechanism

All three need `metrics.enabled`.

### Scrape annotations (plain Prometheus)

```yaml
metrics:
  enabled: true
  scrapeAnnotations: true
```

Stamps `prometheus.io/scrape`, `prometheus.io/port` and
`prometheus.io/path` on the operator, api-server and wwt pods, for a
Prometheus using annotation-based `kubernetes_sd` discovery. No CRDs
needed.

### PodMonitor and ServiceMonitor (prometheus-operator)

```yaml
metrics:
  enabled: true
  podMonitor:          # the operator
    enabled: true
    labels: {}         # e.g. release: prometheus
    interval: 30s
  serviceMonitor:      # the api-server and wwt
    enabled: true
    labels: {}
    interval: 30s
```

The operator gets a **PodMonitor** because it has no Service to scrape
through; the api-server and wwt get a **ServiceMonitor** each, on their
existing Service.

If your Prometheus selects monitors by label (kube-prometheus-stack does
by default), set `labels` to whatever its `podMonitorSelector` and
`serviceMonitorSelector` match.

The chart does not install the `monitoring.coreos.com` CRDs. With these
toggles off, it installs on a cluster without them.

## Metrics

Series are prefixed `waas_<component>_`. Every component also exposes
the standard Go and process metrics, and the operator the usual
controller-runtime ones (`controller_runtime_reconcile_total`,
`workqueue_*`, `rest_client_*`…).

### Operator

| Metric | Type | Meaning |
| ------ | ---- | ------- |
| `waas_operator_workspaces{phase}` | gauge | Workspaces by phase (every phase reported, zero included). |
| `waas_operator_workspaces_drifted` | gauge | Workspaces whose `TemplateDrifted` condition is true: running on an older template version until their next resume or reload. |
| `waas_operator_namespace_reclaims_total` | counter | Namespaces deleted by the namespace janitor (empty, under `cleanup: DeleteWhenEmpty` or after their owner's account was deleted). |
| `waas_operator_teardown_failures_total` | counter | Failed workspace teardowns, each retry counted: the metric side of the [`TeardownFailed`](../concepts/workspace-deletion.md#when-teardown-fails) event. |

### api-server

| Metric | Type | Meaning |
| ------ | ---- | ------- |
| `waas_api_http_requests_total{route,method,status}` | counter | Requests by route pattern (`/api/v1/workspaces/{id}`, never the raw path; unrouted requests are `route="unmatched"`). |
| `waas_api_http_request_duration_seconds{route,method}` | histogram | Request latency, same labels. |
| `waas_api_sse_clients` | gauge | Connected live-event streams. |
| `waas_api_active_sessions` | gauge | Open desktop sessions, refreshed by the session sweeper (every minute by default). |
| `waas_api_audit_events_total{action}` | counter | Audit entries by action. |

To alert on policy refusals, use
`waas_api_audit_events_total{action="workspace.denied"}`.

### wwt

| Metric | Type | Meaning |
| ------ | ---- | ------- |
| `waas_wwt_active_tunnels{protocol}` | gauge | Live desktop streams: `guacd` (VNC, RDP, SSH tunnels) `kasmvnc` and `selkies` (desktop streams; page and asset requests do not count). |
| `waas_wwt_proxied_bytes_total{direction}` | counter | Bytes relayed through guacd tunnels, `to_browser` or `to_desktop`. KasmVNC and Selkies traffic is not counted. |
| `waas_wwt_token_validation_failures_total` | counter | Connection tokens rejected. A spike points at a token TTL misconfiguration or forged tokens. |
| `waas_wwt_clipboard_blocked_total{direction}` | counter | Clipboard streams the proxy dropped (policy, connection parameters or the session-menu toggle), `copy` (workspace to browser) or `paste` (browser to workspace). |

## Grafana dashboards

The chart bundles one dashboard per component (operator, api-server,
wwt). Each has a `datasource` variable, so any Prometheus data source
works. Two delivery modes:

### `configmap` (default)

```yaml
grafana:
  dashboards:
    enabled: true
    mode: configmap
    folder: WaaS
```

One ConfigMap per dashboard, labeled `grafana_dashboard: "1"` and
annotated `grafana_folder`: the convention of the dashboard sidecar in
the official Grafana chart and kube-prometheus-stack.

### `operator` (grafana-operator)

```yaml
grafana:
  dashboards:
    enabled: true
    mode: operator
    folder: WaaS
    instanceSelector:
      matchLabels:
        dashboards: grafana   # must match your Grafana CR's labels
    allowCrossNamespaceImport: true
    resyncPeriod: 24h
```

One `GrafanaDashboard` (`grafana.integreatly.org/v1beta1`) per
dashboard, attached to the Grafana instances `instanceSelector`
matches. The chart does not install the grafana-operator CRDs, nor a
Grafana instance.

The full value reference (`metrics.*`, `grafana.*`) is the chart
[README](https://github.com/XoRHub/waas/blob/main/helm/waas/README.md).
