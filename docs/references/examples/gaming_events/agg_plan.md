# Aggregate awareness plan: `gaming/events`

Generated 2026-11-18T19:41:31+00:00 · window 90 days (2026-08-21 → 2026-11-19, end exclusive) · dialect `bigquery_standard_sql` · schema v1

## Summary

| Metric | Value |
|---|---|
| Distinct queries | 244 |
| Query shapes (eligible) | 34 |
| Total runs (incl. cache) | 2,719 |
| DB runs / DB runtime | 572 / 106,083.9s |
| Eligible DB runs / runtime | 493 / 97,943.0s |
| **Covered by plan (strict)** | **276 runs (48.3%) · 55,208.6s (52.0%)** |
| Covered (optimistic, if dev checks pass) | 290 runs (50.7%) · 58,710.4s (55.3%) |
| Base table rows | 3,654,795,534 |
| Wide-table row cap | 5,000,000 |
| Recommended tables | 10 |
| Query bytes avoided / build bytes / net (90 days, daily builds) | 10.7 TB / 977.9 GB / **9.8 TB** |

> **Strict** coverage follows Looker's documented matching rules (same timezone; exact-match queries need identical dimensions, measures and filters) and leaves out tables that can't work with access filters. **Optimistic** also counts exact-match queries that use a subset of a table's measures or other values of unread parameters, plus access-filter tables: check those in Development Mode (SQL tab).

### Query timezones (by DB runtime)

| Timezone | Queries | DB runs | DB runtime | Share |
|---|---|---|---|---|
| (connection default) | 219 | 544 | 103,808.0s | 97.9% |
| `America/Los_Angeles` | 10 | 12 | 2,072.6s | 2.0% |
| `UTC` | 15 | 16 | 203.3s | 0.2% |

## Warehouse partitioning (base table)

| Property | Value |
|---|---|
| Partitioned by | `DATE(event)` (day) |
| Mapped LookML field | `events.event` |
| Clustered by | `user_id`, `event_name` |
| require_partition_filter | False |
| Partitions | 273 (20220603 → 20230302) |
| Rows / size | 3,654,795,534 / 971.8 GB |

> **Required fields** (always_filter / access filters) are included in every table: `events.event_date`

## Recommended aggregate tables

| # | Name | Type | Domain | Grain | Timezone | Dims | Measures | Filters | Marginal DB runs | Marginal DB runtime | Runs/day | Est. rows | Bytes/run → table (or rows vs base) | Confidence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `events__date__wide` | wide | events | date | unset | 6 | 9 | 0 | 134 | 19,154.5s | 1.49 | 619,379 (estimate) | 26.0 GB → 127.6 MB | needs dev check (ignored_parameter, multi_timezone) |
| 2 | `events__date__scoped_number_of_new_users` | scoped | events | date | unset | 1 | 1 | 3 | 13 | 4,361.6s | 0.14 ⚠ low | 59 (estimate) | 52.5 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 3 | `events__none__scoped_number_of_users` | scoped | events | — | unset | 2 | 2 | 4 | 16 | 4,239.8s | 0.18 ⚠ low | 124 (estimate) | 58.9 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 4 | `events__date__scoped_number_of_users` | scoped | events | date | unset | 1 | 2 | 3 | 14 | 4,093.3s | 0.16 ⚠ low | 59 (estimate) | 52.5 GB → 10.0 MB | needs dev check (exact_measure_subset, ignored_parameter) |
| 5 | `events__none__scoped_d14_retention_rate` | scoped | events | — | unset | 0 | 3 | 3 | 16 | 4,077.4s | 0.18 ⚠ low | 1 (estimate) | 52.5 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 6 | `events__none__scoped_average_ad_revenue_per_user` | scoped | events | — | unset | 1 | 5 | 4 | 16 | 3,950.4s | 0.18 ⚠ low | 31 (estimate) | 53.1 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 7 | `events__none__scoped_d1_retention_rate` | scoped | events | — | unset | 0 | 3 | 3 | 16 | 3,866.0s | 0.18 ⚠ low | 1 (estimate) | 52.5 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 8 | `events__date__scoped_d1_retention_rate` | scoped | events | date | unset | 1 | 6 | 3 | 16 | 3,859.0s | 0.18 ⚠ low | 271 (estimate) | 52.5 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 9 | `events__none__scoped_percent_spenders` | scoped | events | — | unset | 0 | 3 | 3 | 22 | 3,844.7s | 0.24 ⚠ low | 1 (estimate) | 46.9 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 10 | `events__date__scoped_number_of_new_users_2` | scoped | events | date | unset | 2 | 1 | 3 | 13 | 3,761.9s | 0.14 ⚠ low | 118 (estimate) | 58.9 GB → 10.0 MB | needs dev check (ignored_parameter) |

### 1. `events__date__wide` (wide)

Covers 11 shapes / 17 filter variants · 134 DB runs · 19,154.5s DB runtime (marginal: 134 runs, 19,154.5s; optimistic: 134 runs, 19,154.5s)

**Why:** Serves 8 queries on *Game Monetization* (0.83 runs/day) and 5 queries on *Daily Pulse* (0.58 runs/day), plus 3 more source(s); avg 143 s per DB run; replaces ~26.0 GB/run with ~127.6 MB.

Match confidence: **needs dev check (ignored_parameter, multi_timezone)**

Usage: 1.49 marginal DB runs/day · avg 142.9s DB runtime per run

Rows vs full base table (not a speed-up): 5,901x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 26.0 GB → 127.6 MB |
| Query bytes avoided (window) | 3.4 TB (134 priced DB runs) |
| Build bytes: full / incremental | 216.1 GB / 3.2 GB |
| Builds in window / build bytes | 90.0 / 497.8 GB |
| **Net bytes** | **2.9 TB** |
| Runs per build / runs needed to pay back a build | 1.49 / 1 |

**Dimensions**
```
events.ad_network
events.country
events.event_date
events.game_name
events.iap_purchase_tier
events.install_group
```
**Measures**
```
events.number_of_ads_shown
events.number_of_iap_purchases
events.return_on_ad_spend
events.total_ad_revenue
events.total_iap_revenue
events.total_install_spend
events.total_revenue
events.total_revenue_after_UA
events.total_revenue_from_paid_users
```
**Suggested materialization**
```
increment_key: "events.event_date"
increment_offset: 3
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- 7 runs / 1,019.7s use other timezones (America/Los_Angeles) and are not covered by this table.
- Includes fields required by always_filter/conditionally_filter/access filters: events.event_date
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.total_install_spend, events.total_revenue, events.total_revenue_from_paid_users (for number measures events.return_on_ad_spend, events.total_revenue_after_UA)
- Small partitions (~0.6 MB per date partition, from 619,379 rows x the base table's average row size): no partition_keys/cluster_keys (below warehouse.partition_min_gb = 1 GB; BigQuery recommends clustering over partitioning for small partitions, and Looker can only cluster BigQuery aggregate tables that are partitioned). increment_key events.event_date still lets Looker rebuild only recent data.
Example query ids: 1242, 43, 1254, 146105, 18673

### 2. `events__date__scoped_number_of_new_users` (scoped)

Covers 1 shapes / 1 filter variants · 13 DB runs · 4,361.6s DB runtime (marginal: 13 runs, 4,361.6s; optimistic: 13 runs, 4,361.6s)

**Why:** Serves 1 query on *Daily Pulse* (0.14 runs/day); avg 336 s per DB run; replaces ~52.5 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.14 marginal DB runs/day · avg 335.5s DB runtime per run

Rows vs full base table (not a speed-up): 61,945,687x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 52.5 GB → 10.0 MB |
| Query bytes avoided (window) | 682.2 GB (13 priced DB runs) |
| Build bytes: full / incremental | 52.5 GB / — |
| Builds in window / build bytes | 1.0 / 52.5 GB |
| **Net bytes** | **629.7 GB** |
| Runs per build / runs needed to pay back a build | 13.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.event_date
```
**Measures**
```
events.number_of_new_users
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Baked time filter(s) cover a closed past range that ends before the newest partition (2023-03-02): the table's data never changes, so no increment_key; build it once (a rarely firing datagroup is enough).
- Small partitions (~0.0 MB per date partition, from 59 rows x the base table's average row size): no partition_keys/cluster_keys (below warehouse.partition_min_gb = 1 GB; BigQuery recommends clustering over partitioning for small partitions, and Looker can only cluster BigQuery aggregate tables that are partitioned).
- Low usage: adds ~0.14 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1255

### 3. `events__none__scoped_number_of_users` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 4,239.8s DB runtime (marginal: 16 runs, 4,239.8s; optimistic: 16 runs, 4,239.8s)

**Why:** Serves 1 query on *Daily Pulse* (0.18 runs/day); avg 265 s per DB run; replaces ~58.9 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.18 marginal DB runs/day · avg 265.0s DB runtime per run

Rows vs full base table (not a speed-up): 29,474,158x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 58.9 GB → 10.0 MB |
| Query bytes avoided (window) | 941.5 GB (16 priced DB runs) |
| Build bytes: full / incremental | 58.9 GB / — |
| Builds in window / build bytes | 1.0 / 58.9 GB |
| **Net bytes** | **882.6 GB** |
| Runs per build / runs needed to pay back a build | 16.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.install_source
events.retention_day
```
**Measures**
```
events.number_of_new_users
events.number_of_users
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
events.retention_day: "<=30"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Low usage: adds ~0.18 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1246

### 4. `events__date__scoped_number_of_users` (scoped)

Covers 1 shapes / 1 filter variants · 14 DB runs · 4,093.3s DB runtime (marginal: 14 runs, 4,093.3s; optimistic: 41 runs, 11,956.7s)

**Why:** Serves 1 query on *Daily Pulse* (0.14 runs/day) and 2 queries on API (api4) (0.011 runs/day); avg 292 s per DB run; replaces ~52.5 GB/run with ~10.0 MB.

Match confidence: **needs dev check (exact_measure_subset, ignored_parameter)**

Usage: 0.16 marginal DB runs/day · avg 292.4s DB runtime per run

Rows vs full base table (not a speed-up): 61,945,687x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 52.5 GB → 10.0 MB |
| Query bytes avoided (window) | 734.6 GB (14 priced DB runs) |
| Build bytes: full / incremental | 52.5 GB / — |
| Builds in window / build bytes | 1.0 / 52.5 GB |
| **Net bytes** | **682.2 GB** |
| Runs per build / runs needed to pay back a build | 14.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.event_date
```
**Measures**
```
events.number_of_new_users
events.number_of_users
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Baked time filter(s) cover a closed past range that ends before the newest partition (2023-03-02): the table's data never changes, so no increment_key; build it once (a rarely firing datagroup is enough).
- Small partitions (~0.0 MB per date partition, from 59 rows x the base table's average row size): no partition_keys/cluster_keys (below warehouse.partition_min_gb = 1 GB; BigQuery recommends clustering over partitioning for small partitions, and Looker can only cluster BigQuery aggregate tables that are partitioned).
- Low usage: adds ~0.16 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1235

### 5. `events__none__scoped_d14_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 4,077.4s DB runtime (marginal: 16 runs, 4,077.4s; optimistic: 16 runs, 4,077.4s)

**Why:** Serves 1 query on *Daily Pulse* (0.18 runs/day); avg 255 s per DB run; replaces ~52.5 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.18 marginal DB runs/day · avg 254.8s DB runtime per run

Rows vs full base table (not a speed-up): 3,654,795,534x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 52.5 GB → 10.0 MB |
| Query bytes avoided (window) | 839.6 GB (16 priced DB runs) |
| Build bytes: full / incremental | 52.5 GB / — |
| Builds in window / build bytes | 1.0 / 52.5 GB |
| **Net bytes** | **787.1 GB** |
| Runs per build / runs needed to pay back a build | 16.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
(none)
```
**Measures**
```
events.d14_eligible_users
events.d14_retained_users
events.d14_retention_rate
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.d14_eligible_users, events.d14_retained_users (for number measures events.d14_retention_rate)
- Low usage: adds ~0.18 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1385

### 6. `events__none__scoped_average_ad_revenue_per_user` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,950.4s DB runtime (marginal: 16 runs, 3,950.4s; optimistic: 16 runs, 3,950.4s)

**Why:** Serves 1 query on *Daily Pulse* (0.18 runs/day); avg 247 s per DB run; replaces ~53.1 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.18 marginal DB runs/day · avg 246.9s DB runtime per run

Rows vs full base table (not a speed-up): 117,896,630x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 53.1 GB → 10.0 MB |
| Query bytes avoided (window) | 849.2 GB (16 priced DB runs) |
| Build bytes: full / incremental | 53.1 GB / — |
| Builds in window / build bytes | 1.0 / 53.1 GB |
| **Net bytes** | **796.1 GB** |
| Runs per build / runs needed to pay back a build | 16.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.retention_day
```
**Measures**
```
events.average_ad_revenue_per_user
events.average_iap_revenue_per_user
events.number_of_users
events.total_ad_revenue
events.total_iap_revenue
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
events.retention_day: "<=30"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.number_of_users, events.total_ad_revenue, events.total_iap_revenue (for number measures events.average_ad_revenue_per_user, events.average_iap_revenue_per_user)
- Low usage: adds ~0.18 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1252

### 7. `events__none__scoped_d1_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,866.0s DB runtime (marginal: 16 runs, 3,866.0s; optimistic: 16 runs, 3,866.0s)

**Why:** Serves 1 query on *Daily Pulse* (0.18 runs/day); avg 242 s per DB run; replaces ~52.5 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.18 marginal DB runs/day · avg 241.6s DB runtime per run

Rows vs full base table (not a speed-up): 3,654,795,534x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 52.5 GB → 10.0 MB |
| Query bytes avoided (window) | 839.6 GB (16 priced DB runs) |
| Build bytes: full / incremental | 52.5 GB / — |
| Builds in window / build bytes | 1.0 / 52.5 GB |
| **Net bytes** | **787.1 GB** |
| Runs per build / runs needed to pay back a build | 16.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
(none)
```
**Measures**
```
events.d1_eligible_users
events.d1_retained_users
events.d1_retention_rate
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.d1_eligible_users, events.d1_retained_users (for number measures events.d1_retention_rate)
- Low usage: adds ~0.18 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1384

### 8. `events__date__scoped_d1_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,859.0s DB runtime (marginal: 16 runs, 3,859.0s; optimistic: 16 runs, 3,859.0s)

**Why:** Serves 1 query on *Daily Pulse* (0.18 runs/day); avg 241 s per DB run; replaces ~52.5 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.18 marginal DB runs/day · avg 241.2s DB runtime per run

Rows vs full base table (not a speed-up): 13,486,330x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 52.5 GB → 10.0 MB |
| Query bytes avoided (window) | 839.6 GB (16 priced DB runs) |
| Build bytes: full / incremental | 52.5 GB / — |
| Builds in window / build bytes | 1.0 / 52.5 GB |
| **Net bytes** | **787.1 GB** |
| Runs per build / runs needed to pay back a build | 16.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.user_first_seen_date
```
**Measures**
```
events.d1_eligible_users
events.d1_retained_users
events.d1_retention_rate
events.d7_eligible_users
events.d7_retained_users
events.d7_retention_rate
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.d1_eligible_users, events.d1_retained_users, events.d7_eligible_users, events.d7_retained_users (for number measures events.d1_retention_rate, events.d7_retention_rate)
- Low usage: adds ~0.18 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1386

### 9. `events__none__scoped_percent_spenders` (scoped)

Covers 1 shapes / 1 filter variants · 22 DB runs · 3,844.7s DB runtime (marginal: 22 runs, 3,844.7s; optimistic: 22 runs, 3,844.7s)

**Why:** Serves 1 query on *Daily Pulse* (0.17 runs/day) and 1 query on *Game Monetization* (0.078 runs/day); avg 175 s per DB run; replaces ~46.9 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.24 marginal DB runs/day · avg 174.8s DB runtime per run

Rows vs full base table (not a speed-up): 3,654,795,534x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 46.9 GB → 10.0 MB |
| Query bytes avoided (window) | 1.0 TB (22 priced DB runs) |
| Build bytes: full / incremental | 46.9 GB / — |
| Builds in window / build bytes | 1.0 / 46.9 GB |
| **Net bytes** | **984.3 GB** |
| Runs per build / runs needed to pay back a build | 22.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
(none)
```
**Measures**
```
events.number_of_spenders
events.number_of_users
events.percent_spenders
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures events.number_of_spenders, events.number_of_users (for number measures events.percent_spenders)
- Low usage: adds ~0.24 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1253

### 10. `events__date__scoped_number_of_new_users_2` (scoped)

Covers 1 shapes / 1 filter variants · 13 DB runs · 3,761.9s DB runtime (marginal: 13 runs, 3,761.9s; optimistic: 13 runs, 3,761.9s)

**Why:** Serves 1 query on *Daily Pulse* (0.14 runs/day); avg 289 s per DB run; replaces ~58.9 GB/run with ~10.0 MB.

Match confidence: **needs dev check (ignored_parameter)**

Usage: 0.14 marginal DB runs/day · avg 289.4s DB runtime per run

Rows vs full base table (not a speed-up): 30,972,844x fewer

**Cost / benefit (dry runs)**

| | |
|---|---|
| Bytes per run before → after | 58.9 GB → 10.0 MB |
| Query bytes avoided (window) | 764.9 GB (13 priced DB runs) |
| Build bytes: full / incremental | 58.9 GB / — |
| Builds in window / build bytes | 1.0 / 58.9 GB |
| **Net bytes** | **706.1 GB** |
| Runs per build / runs needed to pay back a build | 13.0 / 2 |

_closed past-range filters: costed as a single build_

**Dimensions**
```
events.event_date
events.install_group
```
**Measures**
```
events.number_of_new_users
```
**Filters (baked in)**
```
events.drill_by: "device^_platform"
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Timezone: leave `timezone` unset (these queries run in the connection's default query time zone).
- Exact-match measures: Looker only uses this table when a query's dimensions, measures, filters and timezone match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read (their observed values are baked into the filters); confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Baked time filter(s) cover a closed past range that ends before the newest partition (2023-03-02): the table's data never changes, so no increment_key; build it once (a rarely firing datagroup is enough).
- Small partitions (~0.0 MB per date partition, from 118 rows x the base table's average row size): no partition_keys/cluster_keys (below warehouse.partition_min_gb = 1 GB; BigQuery recommends clustering over partitioning for small partitions, and Looker can only cluster BigQuery aggregate tables that are partitioned).
- Low usage: adds ~0.14 DB runs/day (< thresholds.min_runs_per_day = 0.5); consider skipping it or a rarely firing datagroup.
Example query ids: 1245

## Coverage curve

Cumulative strict coverage as tables are added in priority order. Flat steps mean diminishing returns.

| # | Table | Marginal DB runtime | Cumulative DB runtime % | Cumulative DB runs % | Runs/day |
|---|---|---|---|---|---|
| 1 | `events__date__wide` | 19,154.5s | 18.1% | 23.4% | 1.49 |
| 2 | `events__date__scoped_number_of_new_users` | 4,361.6s | 22.2% | 25.7% | 0.14 ⚠ low usage |
| 3 | `events__none__scoped_number_of_users` | 4,239.8s | 26.2% | 28.5% | 0.18 ⚠ low usage |
| 4 | `events__date__scoped_number_of_users` | 4,093.3s | 30.0% | 30.9% | 0.16 ⚠ low usage |
| 5 | `events__none__scoped_d14_retention_rate` | 4,077.4s | 33.9% | 33.7% | 0.18 ⚠ low usage |
| 6 | `events__none__scoped_average_ad_revenue_per_user` | 3,950.4s | 37.6% | 36.5% | 0.18 ⚠ low usage |
| 7 | `events__none__scoped_d1_retention_rate` | 3,866.0s | 41.2% | 39.3% | 0.18 ⚠ low usage |
| 8 | `events__date__scoped_d1_retention_rate` | 3,859.0s | 44.9% | 42.1% | 0.18 ⚠ low usage |
| 9 | `events__none__scoped_percent_spenders` | 3,844.7s | 48.5% | 46.0% | 0.24 ⚠ low usage |
| 10 | `events__date__scoped_number_of_new_users_2` | 3,761.9s | 52.0% | 48.3% | 0.14 ⚠ low usage |

## Dashboards affected

DB runs and runtime from each dashboard that the plan covers (strict, summed over the tables' marginal coverage, so nothing is counted twice).

| Dashboard | Tables | Covered DB runs | Covered DB runtime |
|---|---|---|---|
| Daily Pulse (id 19) | `events__date__wide`, `events__date__scoped_number_of_new_users`, `events__none__scoped_number_of_users`, `events__date__scoped_number_of_users`, `events__none__scoped_d14_retention_rate`, `events__none__scoped_average_ad_revenue_per_user`, `events__none__scoped_d1_retention_rate`, `events__date__scoped_d1_retention_rate`, `events__none__scoped_percent_spenders`, `events__date__scoped_number_of_new_users_2` | 186.0 | 43,446.4s |
| Game Monetization (id 18) | `events__date__wide`, `events__none__scoped_percent_spenders` | 82.0 | 10,670.8s |
| gaming::game_monetization (LookML dashboard) | `events__date__wide` | 5.0 | 813.9s |
| gaming::daily_pulse (LookML dashboard) | `events__date__wide` | 1.0 | 212.3s |

## Approximate count-distinct opportunities

- `events.number_of_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_users would let wide tables roll it up (~2% error), covering up to 89 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_new_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_new_users would let wide tables roll it up (~2% error), covering up to 59 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_spenders` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_spenders would let wide tables roll it up (~2% error), covering up to 63 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.d7_retained_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.d7_retained_users would let wide tables roll it up (~2% error), covering up to 16 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.d7_eligible_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.d7_eligible_users would let wide tables roll it up (~2% error), covering up to 16 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_sesssions` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_sesssions would let wide tables roll it up (~2% error), covering up to 14 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.

## Top uncovered shapes

| Dims | Measures | Filter fields | Class | DB runs | DB runtime | Why |
|---|---|---|---|---|---|---|
| — | `events.d7_retention_rate` | `events.event_date`<br>`events.game_name` | exact | 16 | 3,740.0s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.number_of_users` | `events.event_date`<br>`events.game_name` | exact | 15 | 3,714.5s | exact-match; not selected within max_tables / target_coverage |
| `events.device_platform`<br>`events.install_source` | `events.number_of_new_users`<br>`events.return_on_ad_spend`<br>`events.total_install_spend`<br>`events.total_revenue` | `events.event_date`<br>`events.game_name`<br>`events.install_group` | exact | 14 | 3,466.0s | exact-match; not selected within max_tables / target_coverage |
| `events.install_group` | `events.number_of_new_users` | `events.event_date`<br>`events.game_name` | exact | 14 | 3,396.7s | exact-match; not selected within max_tables / target_coverage |
| — | `events.average_revenue_per_spender` | `events.event_date`<br>`events.game_name` | exact | 17 | 3,292.0s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.average_revenue_per_spender`<br>`events.total_revenue` | `events.event_date`<br>`events.game_name` | exact | 16 | 3,188.4s | exact-match; not selected within max_tables / target_coverage |
| — | `events.cost_per_install` | `events.event_date`<br>`events.game_name`<br>`events.install_group` | exact | 14 | 2,955.0s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.average_iap_revenue_per_user` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,599.3s | exact-match; not selected within max_tables / target_coverage |
| — | `events.number_of_ads_shown`<br>`events.number_of_sesssions` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,451.0s | exact-match; not selected within max_tables / target_coverage |
| `events.country`<br>`events.retention_day` | `events.average_revenue_per_user`<br>`events.cost_per_install` | `events.event_date`<br>`events.game_name`<br>`events.retention_day`<br>`top_countries.is_top_10_country` | exact | 13 | 2,438.8s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.average_ad_revenue_per_user` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,413.0s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.average_ad_revenue_per_user`<br>`events.average_iap_revenue_per_user` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,404.3s | exact-match; not selected within max_tables / target_coverage |
| `events.retention_day` | `events.percent_spenders`<br>`events.total_iap_revenue` | `events.event_date`<br>`events.game_name`<br>`events.retention_day` | exact | 14 | 2,296.8s | exact-match; not selected within max_tables / target_coverage |
| — | `events.transactions_per_spender` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,121.9s | exact-match; not selected within max_tables / target_coverage |
| — | `events.percent_spenders` | `events.event_date`<br>`events.game_name` | exact | 2 | 408.6s | exact-match measures; each filter variant below scoped threshold (50 DB runs / 1,061s DB runtime) |

## Nearest misses (below min_runs_any)

Shapes with fewer than 5 DB runs are not considered. Setting `min_runs_any` to the value shown would admit each one.

| Dims | Measures | Filter fields | Class | DB runs | DB runtime | min_runs_any |
|---|---|---|---|---|---|---|
| `events.event_date` | `events.number_of_users` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 4 | 382.1s | 4 |
| `events.user_first_seen_date` | `events.d1_retention_rate`<br>`events.d7_retention_rate` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 367.6s | 2 |
| `events.retention_day` | `events.average_ad_revenue_per_user`<br>`events.average_iap_revenue_per_user` | `events.device_platform`<br>`events.event_date`<br>`events.game_name`<br>`events.retention_day` | exact | 2 | 366.0s | 2 |
| — | `events.d1_retention_rate` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 365.0s | 2 |
| `events.install_source`<br>`events.retention_day` | `events.number_of_new_users`<br>`events.number_of_users` | `events.device_platform`<br>`events.event_date`<br>`events.game_name`<br>`events.retention_day` | exact | 2 | 363.8s | 2 |
| `events.install_group` | `events.number_of_new_users` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 355.2s | 2 |
| `events.event_date` | `events.number_of_new_users` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 354.3s | 2 |
| `events.device_platform`<br>`events.install_source` | `events.number_of_new_users`<br>`events.return_on_ad_spend`<br>`events.total_install_spend`<br>`events.total_revenue` | `events.device_platform`<br>`events.event_date`<br>`events.game_name`<br>`events.install_group` | exact | 2 | 350.0s | 2 |
| — | `events.d14_retention_rate` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 341.7s | 2 |
| `events.event_date` | `events.number_of_new_users`<br>`events.number_of_users` | `events.device_platform`<br>`events.event_date`<br>`events.game_name` | exact | 2 | 339.4s | 2 |

## Excluded queries

| Reason | Queries | DB runs | DB runtime | Examples (query id) |
|---|---|---|---|---|
| below_threshold | 41 | 60 | 7,764.8s | 141886, 141884, 141895, 141897, 141899 |
| liquid | 16 | 17 | 221.6s | 143744 (events.drill_field), 143750 (events.drill_field), 143752 (events.drill_field), 143984 (events.drill_field), 143985 (events.drill_field) |
| custom_field_or_unknown | 2 | 2 | 154.5s | 143988 (ltv_ads), 18671 (events.is_top_10_country) |
| dimension_only | 49 | 0 | 0.0s | 143717, 145921, 145923, 145925, 145927 |
| detail_level | 3 | 0 | 0.0s | 145943 (events.unique_event_id), 145967 (events.unique_event_id), 145988 (session_facts.unique_session_id) |

## Developer checklist

- [ ] Add each table as an `aggregate_table` in an explore refinement (`explore: +events { ... }`) using the dimensions, measures and filters above.
- [ ] Pick a `datagroup_trigger` (daily or faster for relative date filters).
- [ ] Set each table's `timezone` as listed (leave it unset where the plan says connection default).
- [ ] Validate every `needs_dev_check` table in Development Mode before counting on its coverage.
- [ ] On a dev branch, run a few example queries and check the SQL tab for the aggregate table comment (or why it was skipped).

## Matching rules used

- **rollup**: count/sum/average/min/max (and number measures built only from them) roll up from a finer aggregate table (https://cloud.google.com/looker/docs/aggregate_awareness).
- **exact**: count_distinct, *_distinct, median, percentile, list etc. only use an aggregate table with the same dimensions, measures, filters (including parameter values) and timezone as the query (https://cloud.google.com/looker/docs/aggregate_awareness). Strict coverage requires exactly that.
- **approx**: count_distinct with allow_approximate_optimization: yes on an HLL dialect can roll up (https://cloud.google.com/looker/docs/aggregate_awareness).
- **fanout**: Measures affected by join fan-out (symmetric aggregates) are treated as exact-match.
- **timeframe**: The aggregate table timeframe must be equal or finer than the query's (week does not roll up to month).
- **filters**: Every filtered field must be a table dimension, or an identical filter baked into the table; every baked-in filter must be present in the query.
- **timezone**: A time-bearing aggregate table (time dimensions or time filters) only serves queries in its own timezone; per-user time zones need one table per user timezone (https://cloud.google.com/looker/docs/aggregate_awareness, Time zone factors). Tables without time fields match any timezone.
