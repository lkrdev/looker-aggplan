# Aggregate awareness plan: `gaming/events`

Generated 2026-11-18T18:04:12+00:00 · window 90 days · dialect `bigquery_standard_sql` · schema v1

## Summary

| Metric | Value |
|---|---|
| Distinct queries | 152 |
| Query shapes (eligible) | 34 |
| Total runs (incl. cache) | 2,557 |
| DB runs / DB runtime | 572 / 106,083.9s |
| Eligible DB runs / runtime | 493 / 97,943.0s |
| **Covered by plan** | **303 runs (53.0%) · 61,273.4s (57.8%)** |
| Base table rows | 3,654,795,534 |
| Wide-table row cap | 5,000,000 |
| Recommended tables | 10 |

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

| # | Name | Type | Domain | Grain | Dims | Measures | Filters | Marginal DB runs | Marginal DB runtime | Est. rows | Reduction |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `events__date__wide` | wide | events | date | 4 | 8 | 0 | 108 | 15,028.2s | 5,130 (estimate) | 712,436x |
| 2 | `events__date__scoped_number_of_users` | scoped | events | date | 1 | 2 | 2 | 41 | 11,956.7s | 59 (estimate) | 61,945,687x |
| 3 | `events__date__scoped_average_ad_revenue_per_user` | scoped | events | date | 1 | 5 | 2 | 39 | 6,689.3s | 59 (estimate) | 61,945,687x |
| 4 | `events__none__scoped_number_of_users` | scoped | events | — | 2 | 2 | 3 | 16 | 4,239.8s | 124 (estimate) | 29,474,158x |
| 5 | `events__none__scoped_d14_retention_rate` | scoped | events | — | 0 | 3 | 2 | 16 | 4,077.4s | 1 (estimate) | 3,654,795,534x |
| 6 | `events__none__scoped_average_ad_revenue_per_user` | scoped | events | — | 1 | 5 | 3 | 16 | 3,950.4s | 31 (estimate) | 117,896,630x |
| 7 | `events__none__scoped_d1_retention_rate` | scoped | events | — | 0 | 3 | 2 | 16 | 3,866.0s | 1 (estimate) | 3,654,795,534x |
| 8 | `events__date__scoped_d1_retention_rate` | scoped | events | date | 1 | 6 | 2 | 16 | 3,859.0s | 271 (estimate) | 13,486,330x |
| 9 | `events__none__scoped_percent_spenders` | scoped | events | — | 0 | 3 | 2 | 22 | 3,844.7s | 1 (estimate) | 3,654,795,534x |
| 10 | `events__date__scoped_number_of_new_users` | scoped | events | date | 2 | 1 | 2 | 13 | 3,761.9s | 118 (estimate) | 30,972,844x |

### 1. `events__date__wide` (wide)

Covers 8 shapes / 16 filter variants · 108 DB runs · 15,028.2s DB runtime (marginal: 108 runs, 15,028.2s)

**Dimensions**
```
events.event_date
events.game_name
events.iap_purchase_tier
events.install_group
```
**Measures**
```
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
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC).
- Queries use several timezones (America/Los_Angeles, UTC); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
- Includes fields required by always_filter/conditionally_filter/access filters: events.event_date
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.return_on_ad_spend, events.total_revenue_after_UA
- Small table (5,130 rows): no partition_keys/cluster_keys needed; increment_key events.event_date still lets Looker rebuild only recent data.
Example query ids: 1242, 43, 1254, 18672, 4714

### 2. `events__date__scoped_number_of_users` (scoped)

Covers 3 shapes / 3 filter variants · 41 DB runs · 11,956.7s DB runtime (marginal: 41 runs, 11,956.7s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Suggested materialization**
```
increment_key: "events.event_date"
increment_offset: 3
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC).
- Queries use several timezones (America/Los_Angeles, UTC); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Small table (59 rows): no partition_keys/cluster_keys needed; increment_key events.event_date still lets Looker rebuild only recent data.
Example query ids: 1255, 1235, 1236

### 3. `events__date__scoped_average_ad_revenue_per_user` (scoped)

Covers 5 shapes / 5 filter variants · 66 DB runs · 12,154.9s DB runtime (marginal: 39 runs, 6,689.3s)

**Dimensions**
```
events.event_date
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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Suggested materialization**
```
increment_key: "events.event_date"
increment_offset: 3
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC).
- Queries use several timezones (America/Los_Angeles, UTC); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.average_ad_revenue_per_user, events.average_iap_revenue_per_user
- Small table (59 rows): no partition_keys/cluster_keys needed; increment_key events.event_date still lets Looker rebuild only recent data.
Example query ids: 1236, 4723, 4721, 4713, 1254

### 4. `events__none__scoped_number_of_users` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 4,239.8s DB runtime (marginal: 16 runs, 4,239.8s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
events.retention_day: "<=30"
```
**Developer notes**
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
Example query ids: 1246

### 5. `events__none__scoped_d14_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 4,077.4s DB runtime (marginal: 16 runs, 4,077.4s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.d14_retention_rate
Example query ids: 1385

### 6. `events__none__scoped_average_ad_revenue_per_user` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,950.4s DB runtime (marginal: 16 runs, 3,950.4s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
events.retention_day: "<=30"
```
**Developer notes**
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.average_ad_revenue_per_user, events.average_iap_revenue_per_user
Example query ids: 1252

### 7. `events__none__scoped_d1_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,866.0s DB runtime (marginal: 16 runs, 3,866.0s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.d1_retention_rate
Example query ids: 1384

### 8. `events__date__scoped_d1_retention_rate` (scoped)

Covers 1 shapes / 1 filter variants · 16 DB runs · 3,859.0s DB runtime (marginal: 16 runs, 3,859.0s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC).
- Queries use several timezones (America/Los_Angeles, UTC); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.d1_retention_rate, events.d7_retention_rate
Example query ids: 1386

### 9. `events__none__scoped_percent_spenders` (scoped)

Covers 1 shapes / 1 filter variants · 22 DB runs · 3,844.7s DB runtime (marginal: 22 runs, 3,844.7s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Developer notes**
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Includes building-block measures for number measures: events.percent_spenders
Example query ids: 1253

### 10. `events__date__scoped_number_of_new_users` (scoped)

Covers 1 shapes / 1 filter variants · 13 DB runs · 3,761.9s DB runtime (marginal: 13 runs, 3,761.9s)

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
events.event_date: "2023/01/01 to 2023/03/01"
events.game_name: "Lookerwood Farm"
```
**Suggested materialization**
```
increment_key: "events.event_date"
increment_offset: 3
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC).
- Queries use several timezones (America/Los_Angeles, UTC); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Queries also pass parameter(s) events.drill_by that none of their fields read; confirm on a dev branch that Looker still picks this table (SQL tab comment) when they are present.
- Small table (118 rows): no partition_keys/cluster_keys needed; increment_key events.event_date still lets Looker rebuild only recent data.
Example query ids: 1245

## Approximate count-distinct opportunities

- `events.number_of_new_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_new_users would let wide tables roll it up (~2% error), covering up to 59 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_spenders` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_spenders would let wide tables roll it up (~2% error), covering up to 63 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_users would let wide tables roll it up (~2% error), covering up to 36 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.d7_eligible_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.d7_eligible_users would let wide tables roll it up (~2% error), covering up to 16 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.d7_retained_users` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.d7_retained_users would let wide tables roll it up (~2% error), covering up to 16 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `events.number_of_sesssions` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on events.number_of_sesssions would let wide tables roll it up (~2% error), covering up to 14 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.

## Top uncovered shapes

| Dims | Measures | Filter fields | Class | DB runs | DB runtime | Why |
|---|---|---|---|---|---|---|
| — | `events.d7_retention_rate` | `events.event_date`<br>`events.game_name` | exact | 16 | 3,740.0s | exact-match; not selected within max_tables / target_coverage |
| `events.device_platform`<br>`events.install_source` | `events.number_of_new_users`<br>`events.return_on_ad_spend`<br>`events.total_install_spend`<br>`events.total_revenue` | `events.event_date`<br>`events.game_name`<br>`events.install_group` | exact | 14 | 3,466.0s | exact-match; not selected within max_tables / target_coverage |
| `events.install_group` | `events.number_of_new_users` | `events.event_date`<br>`events.game_name` | exact | 14 | 3,396.7s | exact-match; not selected within max_tables / target_coverage |
| — | `events.average_revenue_per_spender` | `events.event_date`<br>`events.game_name` | exact | 17 | 3,292.0s | exact-match; not selected within max_tables / target_coverage |
| `events.event_date` | `events.average_revenue_per_spender`<br>`events.total_revenue` | `events.event_date`<br>`events.game_name` | exact | 16 | 3,188.4s | exact-match; not selected within max_tables / target_coverage |
| — | `events.cost_per_install` | `events.event_date`<br>`events.game_name`<br>`events.install_group` | exact | 14 | 2,955.0s | exact-match; not selected within max_tables / target_coverage |
| — | `events.number_of_ads_shown`<br>`events.number_of_sesssions` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,451.0s | exact-match; not selected within max_tables / target_coverage |
| `events.country`<br>`events.retention_day` | `events.average_revenue_per_user`<br>`events.cost_per_install` | `events.event_date`<br>`events.game_name`<br>`events.retention_day`<br>`top_countries.is_top_10_country` | exact | 13 | 2,438.8s | exact-match; not selected within max_tables / target_coverage |
| `events.retention_day` | `events.percent_spenders`<br>`events.total_iap_revenue` | `events.event_date`<br>`events.game_name`<br>`events.retention_day` | exact | 14 | 2,296.8s | exact-match; not selected within max_tables / target_coverage |
| — | `events.transactions_per_spender` | `events.event_date`<br>`events.game_name` | exact | 14 | 2,121.9s | exact-match; not selected within max_tables / target_coverage |
| `events.ad_network` | `events.number_of_ads_shown`<br>`events.total_ad_revenue` | `events.event_date`<br>`events.game_name` | exact | 11 | 1,905.7s | exact-match; not selected within max_tables / target_coverage |
| — | `events.number_of_ads_shown`<br>`events.total_ad_revenue` | `events.event_date`<br>`events.game_name` | exact | 11 | 1,696.0s | exact-match; not selected within max_tables / target_coverage |
| `events.country` | `events.number_of_ads_shown`<br>`events.total_ad_revenue` | `events.event_date`<br>`events.game_name` | exact | 11 | 1,544.3s | exact-match; not selected within max_tables / target_coverage |
| — | `events.percent_spenders` | `events.event_date`<br>`events.game_name` | exact | 2 | 408.6s | exact-match measures; each filter variant below scoped threshold (50 DB runs / 1,061s DB runtime) |
| `events.event_date` | `events.average_iap_revenue_per_user` | `events.event_date`<br>`events.game_name` | exact | 1 | 332.5s | exact-match measures; each filter variant below scoped threshold (50 DB runs / 1,061s DB runtime) |

## Excluded queries

| Reason | Queries | DB runs | DB runtime | Examples (query id) |
|---|---|---|---|---|
| below_threshold | 40 | 60 | 7,764.8s | 141886, 141884, 141895, 141897, 141899 |
| liquid | 16 | 17 | 221.6s | 143744 (events.drill_field), 143750 (events.drill_field), 143752 (events.drill_field), 143984 (events.drill_field), 143985 (events.drill_field) |
| custom_field_or_unknown | 2 | 2 | 154.5s | 143988 (ltv_ads), 18671 (events.is_top_10_country) |
| dimension_only | 1 | 0 | 0.0s | 143717 |

## Developer checklist

- [ ] Add each table as an `aggregate_table` in an explore refinement (`explore: +events { ... }`) using the dimensions, measures and filters above.
- [ ] Pick a `datagroup_trigger` (daily or faster for relative date filters).
- [ ] Match the aggregate table timezone to user queries.
- [ ] On a dev branch, run a few example queries and check the SQL tab for the aggregate table comment (or why it was skipped).

## Matching rules used

- **rollup**: count/sum/average/min/max (and number measures built only from them) roll up from a finer aggregate table (https://cloud.google.com/looker/docs/aggregate_awareness).
- **exact**: count_distinct, *_distinct, median, percentile, list etc. only use an aggregate table that exactly matches the query's dimensions and filters (https://cloud.google.com/looker/docs/aggregate_awareness).
- **approx**: count_distinct with allow_approximate_optimization: yes on an HLL dialect can roll up (https://cloud.google.com/looker/docs/aggregate_awareness).
- **fanout**: Measures affected by join fan-out (symmetric aggregates) are treated as exact-match.
- **timeframe**: The aggregate table timeframe must be equal or finer than the query's (week does not roll up to month).
- **filters**: Every filtered field must be a table dimension, or an identical filter baked into the table; every baked-in filter must be present in the query.
- **timezone**: query_timezone of the aggregate table must match the user queries.
