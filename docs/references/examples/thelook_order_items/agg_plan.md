# Aggregate awareness plan: `thelook/order_items`

Generated 2026-11-12T22:15:28+00:00 · window 90 days · dialect `bigquery_standard_sql` · schema v1

## Summary

| Metric | Value |
|---|---|
| Distinct queries | 1,419 |
| Query shapes (eligible) | 82 |
| Total runs (incl. cache) | 13,862 |
| DB runs / DB runtime | 3,485 / 6,620.6s |
| Eligible DB runs / runtime | 2,549 / 4,535.0s |
| **Covered by plan** | **1,535 runs (44.0%) · 2,501.5s (37.8%)** |
| Base table rows | 310,412 |
| Wide-table row cap | 31,041 |
| Recommended tables | 10 |

## Recommended aggregate tables

| # | Name | Type | Domain | Grain | Dims | Measures | Filters | Marginal DB runs | Marginal DB runtime | Est. rows | Reduction |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `order_items__date__wide` | wide | order_items | date | 3 | 4 | 0 | 550 | 903.3s | 7,662 (estimate) | 40x |
| 2 | `order_items__date__scoped_created_date_90_days_categor` | scoped | order_items | date | 2 | 1 | 2 | 153 | 319.8s | 522 (estimate) | 595x |
| 3 | `order_items__order_items_users__none__scoped_created_date_14d310` | scoped | order_items_users | — | 2 | 3 | 1 | 109 | 250.7s | 21,547 (estimate) | 14x |
| 4 | `order_items__none__scoped_created_date_90_days` | scoped | order_items | — | 0 | 3 | 1 | 136 | 214.8s | 1 (estimate) | 310,412x |
| 5 | `order_items__order_items_user_order_facts__none__scoped_c_0c98b8` | scoped | order_items_user_order_facts | — | 1 | 2 | 1 | 111 | 186.1s | 5 (estimate) | 62,082x |
| 6 | `order_items__order_items_by_users__date__wide` | wide | order_items_by_users | date | 4 | 2 | 0 | 124 | 152.7s | 25,752 (estimate) | 12x |
| 7 | `order_items__year__wide` | wide | order_items | year | 4 | 2 | 0 | 43 | 136.1s | 17,551 (estimate) | 18x |
| 8 | `order_items__users__none__scoped_months_since_signup_0_12_cre` | scoped | users | — | 2 | 1 | 2 | 117 | 135.3s | 60 (estimate) | 5,174x |
| 9 | `order_items__users__none__scoped_created_date_90_days_created` | scoped | users | — | 0 | 1 | 2 | 116 | 116.4s | 1 (estimate) | 310,412x |
| 10 | `order_items__none__scoped_created_date_90_days_brand_r` | scoped | order_items | — | 0 | 1 | 2 | 76 | 86.1s | 1 (estimate) | 310,412x |

### 1. `order_items__date__wide` (wide)

Covers 12 shapes / 25 filter variants · 550 DB runs · 903.3s DB runtime (marginal: 550 runs, 903.3s)

**Dimensions**
```
order_items.created_date
order_items.status
users.country
```
**Measures**
```
order_items.average_sale_price
order_items.count
order_items.total_gross_margin
order_items.total_sale_price
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC, user_timezone).
- Queries use several timezones (America/Los_Angeles, UTC, user_timezone); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
Example query ids: 1113, 1047, 1104, 1638, 3531

### 2. `order_items__date__scoped_created_date_90_days_categor` (scoped)

Covers 1 shapes / 1 filter variants · 153 DB runs · 319.8s DB runtime (marginal: 153 runs, 319.8s)

**Dimensions**
```
order_items.created_date
products.category
```
**Measures**
```
order_items.count
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
products.category: "Accessories,Blazers & Jackets,Fashion Hoodies & Sweatshirts,Pants,Shorts,Sweaters"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days): use a datagroup that rebuilds at least daily so the window stays accurate.
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC, user_timezone).
- Queries use several timezones (America/Los_Angeles, UTC, user_timezone); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
Example query ids: 1105

### 3. `order_items__order_items_users__none__scoped_created_date_14d310` (scoped)

Covers 1 shapes / 1 filter variants · 109 DB runs · 250.7s DB runtime (marginal: 109 runs, 250.7s)

**Dimensions**
```
users.approx_location
users.gender
```
**Measures**
```
order_items.average_spend_per_user
order_items.total_sale_price
users.count
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days): use a datagroup that rebuilds at least daily so the window stays accurate.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Includes building-block measures for number measures: order_items.average_spend_per_user
Example query ids: 141045

### 4. `order_items__none__scoped_created_date_90_days` (scoped)

Covers 1 shapes / 1 filter variants · 136 DB runs · 214.8s DB runtime (marginal: 136 runs, 214.8s)

**Dimensions**
```
(none)
```
**Measures**
```
order_items.30_day_repeat_purchase_rate
order_items.count
order_items.count_with_repeat_purchase_within_30d
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days): use a datagroup that rebuilds at least daily so the window stays accurate.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
- Includes building-block measures for number measures: order_items.30_day_repeat_purchase_rate
Example query ids: 1112

### 5. `order_items__order_items_user_order_facts__none__scoped_c_0c98b8` (scoped)

Covers 2 shapes / 2 filter variants · 245 DB runs · 339.8s DB runtime (marginal: 111 runs, 186.1s)

**Dimensions**
```
users.traffic_source
```
**Measures**
```
order_items.average_sale_price
user_order_facts.average_lifetime_orders
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days): use a datagroup that rebuilds at least daily so the window stays accurate.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
Example query ids: 1110, 1104

### 6. `order_items__order_items_by_users__date__wide` (wide)

Covers 8 shapes / 18 filter variants · 427 DB runs · 795.1s DB runtime (marginal: 124 runs, 152.7s)

**Dimensions**
```
order_items.created_date
order_items.status
users.gender
users.traffic_source
```
**Measures**
```
order_items.count
order_items.total_sale_price
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC, user_timezone).
- Queries use several timezones (America/Los_Angeles, UTC, user_timezone); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
Example query ids: 1113, 1047, 107360, 1643, 3536

### 7. `order_items__year__wide` (wide)

Covers 3 shapes / 3 filter variants · 175 DB runs · 387.0s DB runtime (marginal: 43 runs, 136.1s)

**Dimensions**
```
order_items.created_year
products.brand
products.category
products.department
```
**Measures**
```
order_items.count
order_items.total_sale_price
```
**Developer notes**
- Time dimensions: set the aggregate table timezone to match queries (America/Los_Angeles, UTC, user_timezone).
- Queries use several timezones (America/Los_Angeles, UTC, user_timezone); an aggregate table only matches queries in its own timezone. Standardize or add per-timezone tables.
Example query ids: 1113, 1056, 141004

### 8. `order_items__users__none__scoped_months_since_signup_0_12_cre` (scoped)

Covers 1 shapes / 1 filter variants · 117 DB runs · 135.3s DB runtime (marginal: 117 runs, 135.3s)

**Dimensions**
```
order_items.months_since_signup
users.traffic_source
```
**Measures**
```
users.count
```
**Filters (baked in)**
```
order_items.months_since_signup: "[0, 12]"
users.created_month: "12 months"
```
**Developer notes**
- Relative date filter (users.created_month: 12 months): use a datagroup that rebuilds at least daily so the window stays accurate.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
Example query ids: 1107

### 9. `order_items__users__none__scoped_created_date_90_days_created` (scoped)

Covers 1 shapes / 1 filter variants · 116 DB runs · 116.4s DB runtime (marginal: 116 runs, 116.4s)

**Dimensions**
```
(none)
```
**Measures**
```
users.count
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
users.created_date: "7 days"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days; users.created_date: 7 days): use a datagroup that rebuilds at least daily so the window stays accurate.
- Exact-match measures: Looker only uses this table when a query's dimensions and filters match it exactly.
Example query ids: 1103

### 10. `order_items__none__scoped_created_date_90_days_brand_r` (scoped)

Covers 1 shapes / 1 filter variants · 76 DB runs · 86.1s DB runtime (marginal: 76 runs, 86.1s)

**Dimensions**
```
(none)
```
**Measures**
```
order_items.average_sale_price
```
**Filters (baked in)**
```
order_items.created_date: "90 days"
products.brand: "Ray-Ban"
```
**Developer notes**
- Relative date filter (order_items.created_date: 90 days): use a datagroup that rebuilds at least daily so the window stays accurate.
Example query ids: 10766

## Approximate count-distinct opportunities

- `users.count` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on users.count would let wide tables roll it up (~2% error), covering up to 443 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `order_items.order_count` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on order_items.order_count would let wide tables roll it up (~2% error), covering up to 133 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `order_items.count_with_repeat_purchase_within_30d` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on order_items.count_with_repeat_purchase_within_30d would let wide tables roll it up (~2% error), covering up to 107 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `order_items.returned_count` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on order_items.returned_count would let wide tables roll it up (~2% error), covering up to 30 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `order_items.count_last_28d` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on order_items.count_last_28d would let wide tables roll it up (~2% error), covering up to 30 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.
- `order_items.first_purchase_count` (count_distinct): bigquery_standard_sql supports HyperLogLog: setting allow_approximate_optimization: yes on order_items.first_purchase_count would let wide tables roll it up (~2% error), covering up to 6 more DB runs. Then add it to aggplan.yaml analyze.approximate_measures and re-run propose.

## Top uncovered shapes

| Dims | Measures | Filter fields | Class | DB runs | DB runtime | Why |
|---|---|---|---|---|---|---|
| `users.approx_location`<br>`users.country`<br>`users.gender` | `order_items.average_spend_per_user`<br>`order_items.order_count`<br>`order_items.total_sale_price`<br>`users.count` | `order_items.created_date` | exact | 12 | 369.2s | exact-match measures; each filter variant below scoped threshold (50) |
| `user_order_facts.lifetime_orders`<br>`user_order_facts.lifetime_revenue`<br>`users.age`<br>`users.email`<br>`users.state` | `order_items.30_day_repeat_purchase_rate` | — | exact | 15 | 145.5s | exact-match measures; each filter variant below scoped threshold (50) |
| — | `order_items.30_day_repeat_purchase_rate` | `order_items.created_date`<br>`users.city` | exact | 75 | 83.2s | exact-match; not selected within max_tables / target_coverage |
| `users.email`<br>`users.name`<br>`users.state` | `order_items.count`<br>`order_items.total_sale_price` | `order_items.created_date`<br>`products.brand` | rollup | 43 | 77.3s | did not fit in a wide table (dims/rows caps) or not selected within max_tables |
| — | `users.count` | `order_items.created_date`<br>`users.created_date`<br>`users.state` | exact | 81 | 75.1s | exact-match; not selected within max_tables / target_coverage |
| — | `users.count` | `order_items.created_date`<br>`users.created_date` | exact | 82 | 71.8s | exact-match; not selected within max_tables / target_coverage |
| `users.age_tier` | `order_items.average_sale_price`<br>`order_items.average_spend_per_user` | — | exact | 70 | 65.9s | exact-match; not selected within max_tables / target_coverage |
| `order_items.created_date` | `order_items.average_sale_price`<br>`order_items.total_sale_price` | `order_items.created_date`<br>`products.brand` | rollup | 42 | 64.5s | did not fit in a wide table (dims/rows caps) or not selected within max_tables |
| — | `order_items.order_count` | `order_items.status` | exact | 18 | 59.1s | exact-match measures; each filter variant below scoped threshold (50) |
| `order_items.months_since_signup`<br>`users.traffic_source` | `users.count` | `order_items.months_since_signup`<br>`users.created_month` | exact | 13 | 59.0s | exact-match measures; each filter variant below scoped threshold (50) |
| `users.location` | `order_items.total_sale_price`<br>`users.count` | `order_items.created_date`<br>`users.country` | exact | 12 | 54.7s | exact-match measures; each filter variant below scoped threshold (50) |
| `users.location` | `users.count` | `users.email` | exact | 6 | 52.8s | exact-match measures; each filter variant below scoped threshold (50) |
| — | `order_items.order_count` | `order_items.created_date`<br>`users.email` | exact | 6 | 51.8s | exact-match measures; each filter variant below scoped threshold (50) |
| `products.category` | `order_items.count` | `order_items.created_date`<br>`users.email` | rollup | 6 | 51.8s | did not fit in a wide table (dims/rows caps) or not selected within max_tables |
| — | `order_items.count` | `order_items.returned_date`<br>`users.email` | rollup | 6 | 51.0s | did not fit in a wide table (dims/rows caps) or not selected within max_tables |

## Excluded queries

| Reason | Queries | DB runs | DB runtime | Examples (query id) |
|---|---|---|---|---|
| below_threshold | 664 | 688 | 1,073.7s | 1038, 1040, 5710, 1042, 104575 |
| custom_field_or_unknown | 50 | 116 | 726.9s | 141433 (users.approx_location_bin_level), 141471 (category), 141474 (category), 141538 (products.string_message), 141540 (products.string_message) |
| dimension_only | 79 | 95 | 95.1s | 100041, 103207, 116250, 127609, 141300 |
| detail_level | 34 | 37 | 189.9s | 107069 (users.id), 142067 (users.id), 142068 (users.id), 142077 (users.id), 142079 (users.id) |

## Developer checklist

- [ ] Add each table as an `aggregate_table` in an explore refinement (`explore: +order_items { ... }`) using the dimensions, measures and filters above.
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
