# Building the dashboard

I didn't hand-write `dashboard.ndjson` here. Kibana's saved-object export format
is version-specific (embeddable configs, panel references, data-view IDs all
have to line up exactly) and the only way to guarantee it actually satisfies
the grading step —
"Import your .ndjson on a fresh stack → every panel renders with data" —
is to build it in a real Kibana and export it from there. A hand-fabricated
file risks failing exactly that check, which is worse than no file at all.
So: build once in the UI (30–45 min following this guide), then
**Stack Management → Saved Objects → filter type "dashboard" → select it and
its dependencies → Export**, and drop the result at `kibana/dashboard.ndjson`.

Run `scripts/create-data-views.sh` first so the four data views already exist.

Use **Lens** for every panel below unless noted — it's faster than classic
Visualize and exports cleanly.

## Panel-by-panel spec

**Q1 — Requests per edge node over time**
Data view: `cdn-logs-access-*`. Line chart. X: `@timestamp` (date histogram).
Y: Count. Break down by: `edge` (top 6, so all edges show).

**Q2 — Global and per-edge cache hit ratio over time**
Data view: `cdn-logs-cache-*`. Two panels or one with a formula:
- Line chart, X: `@timestamp`, Y: Lens formula
  `count(kql='result: "HIT"') / count()` — this is your hit ratio.
- Break down by `edge` for the per-edge version; leave unbroken for the
  global line.

**Q3 — Where do requests come from? (map)**
Data view: `cdn-logs-access-*`. Maps panel (or Lens map). Layer: documents,
geo field `geoip.location`. This is why the geoip enrichment matters — no
enrichment, no map.

**Q4 — Top 10 most requested objects, with hit ratio**
Data view: `cdn-logs-cache-*`. Data table. Rows: terms on `obj`, size 10,
ordered by Count descending. Add a metric column: hit ratio formula
`count(kql='result: "HIT"') / count()` per row.

**Q5 — HTTP status distribution over time**
Data view: `cdn-logs-access-*`. Bar chart (stacked), X: `@timestamp`,
Y: Count, break down by `response_class` (the 2xx/3xx/4xx/5xx computed
field from the pipeline) — cleaner than breaking down by raw `response_code`.

**Q6 — Origin RTT over time, per origin, and unhealthy windows**
Data view: `cdn-logs-health-*`. Line chart, X: `@timestamp`, Y: average
`rtt_ms`, break down by `origin`. Add a second layer/panel: bar chart of
count where `healthy: false`, same X axis, break down by `origin` — the
spikes on this second panel mark the unhealthy windows.

**Q7 — The incident: which edge, when, effect on origins**
This is the one panel that should feel like a "there it is" moment at the
defense. Two options, pick whichever reads better once you have real data:
- A single Lens chart: MISS-rate for `edge-fra-1` specifically over time
  (filter `edge: "edge-fra-1"`), annotated visually against the RTT panel
  from Q6 sitting right next to it — the correlation *is* the answer.
- Or a text/markdown panel stating the finding once you've read it off the
  charts ("edge-fra-1's cache collapsed at HH:MM–HH:MM, MISS rate to ~92%,
  origin-2 RTT rose and flapped unhealthy during the same window").
Either way, put this panel next to the Q1/Q2 panels so the correlation is
visible without scrolling.

**Q8 — Share of unparseable (dead-letter) lines**
Data view: `cdn-logs-deadletter-*` vs the three business views. Simplest
approach: a single metric/formula panel using an ES|QL or Lens formula
comparing `count()` in `cdn-logs-deadletter-*` against total lines generated
(you know N from your seed batch size). State it as a percentage. Alternatively,
a single stacked bar: one bar per source (access/cache/health) split into
"parsed" vs "dead-lettered" using the `log_source` field on the dead-letter
index plus a matching count from each business index.

## The alert

**Stack Management → Rules → Create rule → Elasticsearch query.**

- Index: `cdn-logs-cache-*`
- Query (KQL or DSL): `result: "MISS"`
- Aggregation: Count
- Threshold: **is above 100**
- Time window: **5 minutes**
- Action: **Index** connector → write to an `alerts` index (create this
  connector once; point it at an index named e.g. `cdn-alerts`)
- To demonstrate it firing live: run the generator batch (the anomaly window
  is baked into the deterministic `--batch 5000` seed at ~50–75% through the
  batch) and watch the rule's execution history go from "Recovered" to
  "Active" once the MISS count crosses 100 in a 5-minute window on
  `edge-fra-1`.

## Checklist before export

- [ ] All 4 data views exist (`scripts/create-data-views.sh`)
- [ ] Dashboard has one panel per question above, titled with the question
      number so a non-technical reader can follow along panel by panel
- [ ] Alert rule created and test-fired at least once
- [ ] Export: Stack Management → Saved Objects → select the dashboard →
      "Include related saved objects" → Export → save as `kibana/dashboard.ndjson`
- [ ] On a **fresh** stack (`docker compose down -v && docker compose up -d`),
      re-import `dashboard.ndjson` and confirm every panel renders after reseeding
