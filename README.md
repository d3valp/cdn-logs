# EdgeCast Nord — ELK final project

Ingest → store → dashboard → alert, for a small CDN's three log sources:
edge access logs, cache subsystem logs, and origin health probes.

## Architecture

```
generator/generate.py            docker compose (this repo)
   |  writes                     +--------------------------------------+
   v                             |                                      |
logs/edge-access.log  ---\       |   Logstash (logstash/pipeline/*.conf)|
logs/cache.log         ---+----> |   grok | dissect | json filter      |
logs/origin-health.log ---/      |   + geoip + useragent + computed    |
                                  |   fields, per-source                |
                                  |            |                        |
                                  |            v                        |
                                  |   Elasticsearch                     |
                                  |   cdn-logs-access-YYYY.MM.dd        |
                                  |   cdn-logs-cache-YYYY.MM.dd         |
                                  |   cdn-logs-health-YYYY.MM.dd        |
                                  |   cdn-logs-deadletter-YYYY.MM.dd    |
                                  |   (index templates from             |
                                  |    elasticsearch/mappings/*.json,   |
                                  |    applied by the `es-setup`        |
                                  |    one-off container before         |
                                  |    Logstash is allowed to start)    |
                                  |            |                        |
                                  |            v                        |
                                  |   Kibana: dashboard + alert rule    |
                                  +--------------------------------------+
```

## How to run

Two commands, on any machine with Docker:

```bash
docker compose up -d
scripts/seed.sh
```

`docker compose up -d` starts Elasticsearch, waits for it to be healthy, runs
`es-setup` to PUT every index template (so mappings exist before the first
document ever lands), then starts Kibana and Logstash. `scripts/seed.sh`
runs the generator for a deterministic batch of 5000 events; Logstash is
already tailing `logs/` and will pick them up within seconds.

Kibana: http://localhost:5601 — Elasticsearch: http://localhost:9200

`kibana/dashboard.ndjson` already exists (built and exported once, then
verified by re-importing it onto a completely fresh stack — see below). To
bring the dashboard back after `docker compose up -d` + `scripts/seed.sh`:

```bash
curl -s -X POST "http://localhost:5601/api/saved_objects/_import?overwrite=true" \
  -H 'kbn-xsrf: true' -F "file=@kibana/dashboard.ndjson"
```

This imports the dashboard, its 9 panels, and their 4 data views in one call
(no `scripts/create-data-views.sh` needed — the import brings its own data
views). `scripts/create-data-views.sh` is still useful if you want to
rebuild the dashboard from scratch following `kibana/DASHBOARD_GUIDE.md`, or
if you want the `cdn-logs-deadletter-*` data view too (it's not a dashboard
panel dependency so the export doesn't include it — recreate it directly if
you want to browse dead-lettered docs in Discover:
`POST /api/data_views/data_view` with
`{"data_view":{"title":"cdn-logs-deadletter-*","name":"CDN Dead Letter","timeFieldName":"@timestamp"}}`).

The alert rule and its `.index` connector are **not** part of
`dashboard.ndjson` (rules/connectors are a separate saved-object type from
dashboards) — recreate them via the Alerting API, see
`kibana/DASHBOARD_GUIDE.md` for the exact rule params.

To demonstrate the alert firing live: `python3 generator/generate.py`
(no `--batch`) for a minute or two — see "Alert threshold" below for why
the deterministic batch alone won't trigger a live rule.

To re-run from a clean slate: `docker compose down -v && rm -f logs/*.log logs/*.csv`.

## Choices & trade-offs

*(This section was rewritten to match what actually got built, after fixing
several bugs in the original scaffold — see "Bugs found and fixed" below.)*

**grok vs dissect.** The access log looks like Apache combined format but
isn't quite (it has a trailing edge-id field), so it needs `grok`'s pattern
matching. The cache log is a fixed pipe-delimited shape with no ambiguity —
`dissect` is used there instead: it's a plain positional split, faster, and
the config reads like the log line itself.

**Health source: `json` filter, not the input's `json_lines` codec.** The
scaffold originally used the file input's `codec => "json_lines"`. In this
environment that codec's file-watcher read the file once, then silently
stopped emitting events (0 out) — confirmed by live-appending known-good
JSON lines to the tailed file and watching them never arrive, with no error
logged anywhere. Rather than depend on that, `origin-health.log` is now read
with the plain (default) file input and parsed with an explicit `json`
filter (`source => "message"`, `tag_on_failure => ["_jsonparsefailure"]`) in
the filter stage — the same place grok and dissect already do their parsing
for the other two sources, with the same explicit failure-tagging. This is
also more consistent: all three sources now fail the same way instead of one
of them failing silently at the input layer.

**Dead-letter routing.** Every filter that can fail (`grok`, `dissect`, the
JSON codec) is left to tag failures with its default tag
(`_grokparsefailure`, `_dissectfailure`, `_jsonparsefailure`) rather than
being swallowed or dropped. The output stage checks for those tags first,
before checking `[type]` — so a malformed line always lands in
`cdn-logs-deadletter-*` and never in a business index. This is what makes
the "indexed + dead-lettered = generated" acceptance check hold: every input
line produces exactly one Logstash event, and every event produces exactly
one output document, so nothing can go missing.

**Mappings via index templates, not one-off PUTs.** Because Logstash writes
to date-suffixed indices (`cdn-logs-access-2026.07.26`, tomorrow a new one),
a static per-index mapping wouldn't apply automatically to future days. We
use composable index templates matching `cdn-logs-<source>-*`, applied by a
one-shot `es-setup` container that Logstash depends on
(`condition: service_completed_successfully`) — this guarantees the mapping
exists before the very first document is indexed, so nothing is ever
dynamically guessed for a business field. Operational metadata fields that
Logstash itself adds (`@version`) are left dynamic; that's not a business
decision the dashboard depends on.

**Index naming.** `<domain>-<source>-<date>` (`cdn-logs-access-*`,
`cdn-logs-cache-*`, `cdn-logs-health-*`, `cdn-logs-deadletter-*`), one data
view per pattern, matching the brief's suggested layout.

**Computed fields.** `object` strips the query string off `request_path` so
`/api/v2/prices?page=5` and `?page=6` count as the same object for the
"top 10 objects" question — otherwise every paginated request would be its
own row. `response_class` buckets `response_code` into `2xx/3xx/4xx/5xx`
for a status-distribution panel that doesn't need 15 legend entries.

**Enrichment.** `geoip` on `client_ip` is the one the kit explicitly asks
for (question 3 needs it). GeoIP database download over the internet works
fine in this environment (Logstash pulls `GeoLite2-City`/`GeoLite2-ASN` via
Elastic's geoip database service on first run — no manual database file
needed). `useragent` parsing was added on top since the field was already
there — a small bonus panel option, not required. Its `ecs_compatibility`
is explicitly set to `disabled`: the default (ECS v1) mode nests
`ua.device`/`ua.os` as objects (`{"name": "..."}`), which doesn't match the
flat `keyword` mapping in `cdn-logs-access.json` and made **every** access
document fail to index with a `document_parsing_exception` (a real bug in
the original scaffold — see below).

**Alert threshold.** ">100 cache MISS events in 5 minutes" is the kit's
number, applied via the Alerting API as an `.es-query` rule on
`cdn-logs-cache-*` filtered to `result: "MISS"`, count aggregation, 5-minute
window, action = `.index` connector writing to `cdn-alerts`. No cardinality
or scripted metric needed. One thing worth flagging: this rule's time window
is always evaluated against real wall-clock time (`now-5m` to `now`), but
`scripts/seed.sh`'s deterministic batch always timestamps events on
`2026-07-26` (fixed by `generator/generate.py`'s `SEED`/`BASE` constants) —
so the batch's historical data will never fall inside a live 5-minute
window, no matter when you run it. To *demonstrate* the alert firing live,
run `python3 generator/generate.py` with no `--batch` flag (continuous
mode) for a minute or two instead — it uses real current timestamps and
cycles through the same anomaly logic every 1,000 events. That's how this
was verified end-to-end: the rule's status flipped `ok` → `active` and real
documents (`matched_count: 179`, `193`, ...) landed in `cdn-alerts`, all
against live data. The deterministic `--batch` mode stays the right tool for
the acceptance-count check; continuous mode is the right tool for the alert
demo — they're answering different questions.

**Dashboard built via Kibana's saved-objects APIs, not by hand-clicking.**
Every panel is a Lens (or Maps) saved object created with
`POST /api/saved_objects/lens` (or `/map`), each one opened afterward via
its own editor URL to confirm it actually renders against real data with no
error banner — and independently cross-checked against the same numbers
pulled straight from Elasticsearch's aggregation API. One deliberate design
change from the panel-by-panel spec: the "hit ratio" panels (Q2, Q4, Q7) use
100%-stacked charts (bucket by `result`, i.e. HIT/MISS as bands that always
sum to 100%) and a `Filters`-bucket pie (Q8) instead of Lens `Formula`
columns doing an explicit division. Both approaches show the same thing
visually; the stacked/filters approach doesn't depend on Lens's Formula
Monaco editor, which turned out to be unreliable to drive from this
environment's browser automation (typing `kql=` reproducibly typed `kql==`
via the editor's autocomplete, corrupting every formula). Q4's "hit ratio"
is a total-count column next to a HIT-filtered count column (a per-metric
KQL filter, not a Formula) — same information, one arithmetic step for the
reader instead of Lens doing the division.

**Kibana encryption keys.** The original `docker-compose.yml` never set
`xpack.encryptedSavedObjects.encryptionKey` (or the security/reporting
equivalents) for Kibana. Without it, Kibana silently disables the entire
Actions and Alerting HTTP APIs — `POST /api/actions/connector` returns a
bare `500 Internal Server Error` with no explanation anywhere in the
response; the real reason only shows up as a `WARN` in Kibana's own startup
log ("APIs are disabled because the Encrypted Saved Objects plugin is
missing encryption key"). Since the alert rule is a hard requirement of this
project, this would have silently broken it for anyone who ran the stack
exactly as scaffolded. Fixed by setting three fixed (non-secret) keys as
Kibana environment variables in `docker-compose.yml` — fine for a
single-node, security-disabled grading stack; a real deployment would
generate these with `bin/kibana-encryption-keys` and keep them out of
version control.

**What we didn't do:** no ILM policy, no security/TLS, no multi-node
cluster — this is a grading-scoped, single-node, security-disabled stack
(see `docker-compose.yml`). That's a deliberate scope cut for a course
project with a hard deadline, not an oversight, and it's worth saying so
plainly at the defense if asked.

## Bugs found and fixed in the original scaffold

1. **`logstash/pipeline/cdn.conf`: `mutate` used inside the `output {}`
   block.** `mutate` is a filter plugin, not an output plugin — Logstash
   refused to start at all (`Couldn't find any output plugin named
   'mutate'`). Moved the `log_source` field-tagging into the filter stage,
   right before the output routing checks for the failure tags.
2. **Health source silently indexed 0 documents.** The `json_lines` file
   input codec stopped emitting events after its first read, with no error
   logged. Replaced with a plain file input + explicit `json` filter (see
   "Health source" above).
3. **Every access document failed to index.** `useragent`'s default ECS
   output nests `device`/`os` as objects; the mapping declares them as flat
   keywords. Every document hit a `document_parsing_exception` and was
   silently dropped by the Elasticsearch output (not even dead-lettered,
   since the failure happens after all filters succeed). Fixed with
   `ecs_compatibility => "disabled"` on the `useragent` filter.
4. **Actions/Alerting APIs disabled.** Missing
   `xpack.encryptedSavedObjects.encryptionKey` on Kibana (see above).

All four were caught by actually running the stack and checking real
`_count`/`_mapping` output against expectations, not by reading the config.

One more, self-inflicted rather than inherited: while diagnosing an
unrelated dashboard-rendering issue, the dashboard's `timeRestore` got
toggled off and never turned back on, so opening it fell back to Kibana's
default "Last 15 minutes" — showing "No results found" even though the data
(dated `2026-07-26`) was sitting right there in Elasticsearch. Fixed by
setting `timeRestore: true` / `timeFrom: now-1y` / `timeTo: now` back on the
dashboard saved object and re-exporting `kibana/dashboard.ndjson`. Worth
checking for on any dashboard that mysteriously looks empty: **Refresh** the
page and check the time picker before assuming the data's gone.

## Repo layout

```
docker-compose.yml
README.md
generator/generate.py          # from the kit, unmodified
logs/                          # generator output, Logstash tails this
logstash/pipeline/cdn.conf     # the ingestion pipeline
elasticsearch/mappings/*.json  # index templates + the apply script
kibana/DASHBOARD_GUIDE.md      # panel-by-panel build guide (read this!)
kibana/dashboard.ndjson        # exported saved objects (already built, see below)
scripts/seed.sh                # the one seed command
scripts/create-data-views.sh   # creates the 4 Kibana data views
```

## My Checklist before submission

- [x] `docker compose up -d` + `scripts/seed.sh` on a machine that isn't
      yours → everything works. Verified by tearing the stack all the way
      down (`docker compose down -v`, logs cleared) and bringing it back up
      from nothing.
- [x] Acceptance count holds: for the 5000-event batch, `cdn-logs-access-*`
      (4907) + `cdn-logs-deadletter-*` filtered to `log_source: access` (93)
      = 5000; `cdn-logs-cache-*` (4896) + deadletter/cache (104) = 5000;
      `cdn-logs-health-*` (98) + deadletter/health (0) = 98. Checked with
      real `_count`/`_search` calls, reproduced identically on the fresh
      stack after the down/up cycle (the generator is seeded deterministically).
- [x] `GET cdn-logs-access-*/_mapping` (etc.) shows explicit types for every
      business field (`client_ip`→ip, `response_code`→integer, `bytes`→long,
      `edge`/`obj`/`result`→keyword, `healthy`→boolean, `rtt_ms`/`age`→integer,
      `geoip.location`→geo_point, ...). Only Logstash's own operational
      fields (`@version`, `message`, `tags`, `event.original`, `host.name`,
      `log.file.path`) are dynamic — not business fields the dashboard reads.
- [x] `kibana/dashboard.ndjson` imports cleanly on a fresh stack (15/15
      objects, 0 warnings) and was reseeded afterward — the acceptance
      counts and a spot-checked panel (Q7) both came back identical. Every
      panel was also individually confirmed to load and query correctly
      against real, independently-cross-checked data (opened its own
      Lens/Maps editor URL, no error state, aggregation matches the raw ES
      query).

      ![Dashboard: Q1 requests per edge, Q5 status distribution, Q2 global hit ratio, Q2b MISS share by edge](kibana/screenshots/dashboard.png)

- [x] Alert rule created (`.es-query` on `cdn-logs-cache-*`, `result: MISS`,
      count > 100 in 5m, `.index` action to `cdn-alerts`), fired live against
      the continuous generator (real timestamps — see "Alert threshold"
      below for why the deterministic batch alone can't trigger a *live*
      rule): status went `Recovered` → **Active**, and real documents landed
      in `cdn-alerts` (`matched_count: 202` shown below, `> 100` threshold).

      ![Alert rule status: Active, "Cache MISS storm (>100 in 5m)"](kibana/screenshots/alert.png)
      ![cdn-alerts document: matched_count 202, "Document count is 202 in the last 5m in cdn-logs-cache-* index. Alert when greater than 100."](kibana/screenshots/output.png)
- [x] This choices & trade-offs section matches what was actually built,
      including every bug found along the way (see "Bugs found and fixed").

## Some Defense notes

- Demo order: `docker compose up -d` → wait for healthy → `scripts/seed.sh`
  → open the dashboard, data already flowing → point at the Q7 panel →
  start `python3 generator/generate.py` (continuous mode) in a terminal →
  show the alert's execution history flip to Active within ~1-2 minutes.
- "What if" prep: scaling to a 4th source (e.g. a WAF log) would mean one
  more `file` input block + filter branch + index template — the pipeline's
  per-source `if [type] ==` structure is built to extend that way without
  touching the other branches. A mapping change (e.g. splitting `object`
  into path + query params as separate fields) would mean updating the
  index template and re-running `es-setup`; existing indices keep their old
  mapping (that's how templates work — only new indices pick up changes),
  which is itself worth mentioning if asked about schema evolution.
