# Google Ads API and GA4 Data API: reporting inventory for connector and metric library

Research date: 2026-12-09. All field names below come from Google's official reference pages for the versions named. Anything I could not confirm in an official source says so in place.

**Versions used**

- **Google Ads API v26**: the latest major version, released 2026-10-14; latest minor release v26.2 (2026-11-11); sunsets November 2027. Google ships a new major version roughly every quarter (v27 is due Jan to Mar 2027), and each one lives about 13 months. Plan for at least one version upgrade a year.
- **GA4 (Google Analytics Data API v1)**: `v1beta` is the main surface (runReport, batchRunReports, pivot, realtime, metadata, checkCompatibility). `v1alpha` adds funnels, report tasks (async, with a sampling-level control), audience lists, conversion reporting and `chat`. There is no non-beta "v1" release. The latest changelog entry is 2026-09-14.

Sources: https://developers.google.com/google-ads/api/docs/sunset-dates ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest ; https://developers.google.com/analytics/devguides/reporting/data/v1/changelog

---

## Part A: Google Ads API (v26)

### A0. Size of the surface (counted from the v26 field reference pages)

| Item | Count | Notes |
|---|---|---|
| `metrics.*` fields | **373** | 257 DOUBLE, 97 INT64, 11 MESSAGE (reach metadata and `search_volume`), 4 ENUM, 2 DATE, 2 STRING. About 30 end in `_micros`. Many are niche: roughly 120 are lift-study or experiment statistics (brand lift, conversion lift, search lift, experiment point estimates, p-values) and about 40 are hotel, vertical-ads or local-asset metrics. |
| `segments.*` fields | **177** | 169 top-level plus 8 sub-fields: `segments.keyword.info.text`, `segments.keyword.info.match_type`, `segments.keyword.ad_group_criterion`, `segments.asset_interaction_target.asset`, `segments.asset_interaction_target.interaction_on_this_asset`, `segments.budget_campaign_association_status.campaign`, `segments.budget_campaign_association_status.status`, `segments.sk_ad_network_source_app.sk_ad_network_source_app_id`. |
| Resources and views (queryable `FROM` targets) | **~190** | 192 entries in the v26 fields index, minus helper pages (`field_index`, `query_validator`). Only a subset carries metrics. `conversions` is selectable from 60 resources. |

Source: https://developers.google.com/google-ads/api/fields/v26/metrics ; https://developers.google.com/google-ads/api/fields/v26/segments ; https://developers.google.com/google-ads/api/fields/v26/overview

### A1. Metrics (commonly used by planners and buyers: 136 distinct `metrics.*` fields named below)

**Legend**

- **Unit**
  - *money-micros*: integer; divide by 1,000,000 to get account currency.
  - *money*: currency units, not micros.
  - *count*
  - *ratio*: a fraction from 0 to 1, shown as a percent.
  - *ratio-x*: unbounded ratio such as ROAS.
  - *ms*: milliseconds.
  - *s*: seconds.
  - *score*
  - *enum*
- **Combine**: how to roll the metric up across days or rows.
  - *sum*: additive.
  - *recompute*: rebuild from the summed numerator and denominator.
  - *wavg(X)*: average weighted by X.
  - *non-additive*: never sum or average it; re-query the API at the target grain.

**Rule for the metric library:** store only the additive base metrics (cost_micros, impressions, clicks, interactions, conversions, conversions_value, and so on). Derive every rate and average at read time.

#### Cost and delivery

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.cost_micros` | Cost | INT64 | money-micros | sum |
| `metrics.impressions` | Impressions | INT64 | count | sum |
| `metrics.average_cpm` | Avg. CPM | DOUBLE | money (see note 1) | recompute: cost_micros / impressions × 1000 |
| `metrics.average_cpc` | Avg. CPC | DOUBLE | money (see note 1) | recompute: cost_micros / clicks |
| `metrics.average_cost` | Avg. cost per interaction | DOUBLE | money (see note 1) | recompute: cost_micros / interactions |
| `metrics.average_cpe` | Avg. CPE | DOUBLE | money (see note 1) | wavg(engagements). The documented basis is "cost of all ad engagements", so cost_micros / engagements is only approximate. |
| `metrics.active_view_cpm` | Active View avg. CPM | DOUBLE | money | wavg(active_view_impressions) |
| `metrics.active_view_measurable_cost_micros` | Active View measurable cost | INT64 | money-micros | sum |
| `metrics.average_target_cpa_micros` | Avg. target CPA | INT64 | money-micros | wavg (weight not documented; treat as non-additive) |
| `metrics.average_target_roas` | Avg. target ROAS | DOUBLE | ratio-x | non-additive |
| `metrics.invalid_clicks` | Invalid clicks | INT64 | count | sum |
| `metrics.invalid_click_rate` | Invalid click rate | DOUBLE | ratio | recompute: invalid_clicks / (clicks + invalid_clicks) |
| `metrics.general_invalid_clicks` | General invalid clicks | INT64 | count | sum |
| `metrics.general_invalid_click_rate` | General invalid click rate | DOUBLE | ratio | recompute (same pattern) |

Note 1: the reference lists `average_cpc`, `average_cpm`, `average_cpe`, `average_cost` and `trueview_average_cpv` as plain DOUBLE and does not say "micros". Google's API forum confirms that `average_cpc` comes back in micros (×1,000,000). I could not find this stated on an official reference page. Safest approach: never ingest these; derive them from `cost_micros`.

#### Clicks and engagement

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.clicks` | Clicks | INT64 | count | sum |
| `metrics.ctr` | CTR | DOUBLE | ratio | recompute: clicks / impressions |
| `metrics.interactions` | Interactions | INT64 | count | sum |
| `metrics.interaction_rate` | Interaction rate | DOUBLE | ratio | recompute: interactions / impressions |
| `metrics.interaction_event_types` | Interaction types | ENUM (repeated) | enum | attribute, not a number |
| `metrics.engagements` | Engagements | INT64 | count | sum |
| `metrics.engagement_rate` | Engagement rate | DOUBLE | ratio | recompute: engagements / impressions |
| `metrics.gmail_forwards` | Gmail forwards | INT64 | count | sum |
| `metrics.gmail_saves` | Gmail saves | INT64 | count | sum |
| `metrics.gmail_secondary_clicks` | Gmail clicks to website | INT64 | count | sum |
| `metrics.phone_calls` | Phone calls | INT64 | count | sum |
| `metrics.phone_impressions` | Phone impressions | INT64 | count | sum |
| `metrics.phone_through_rate` | Phone-through rate | DOUBLE | ratio | recompute: phone_calls / phone_impressions |
| `metrics.message_chats` | Message chats | INT64 | count | sum |
| `metrics.message_impressions` | Message impressions | INT64 | count | sum |
| `metrics.message_chat_rate` | Message chat rate | DOUBLE | ratio | recompute |
| `metrics.combined_clicks` | Paid + organic clicks | INT64 | count | sum (paid_organic_search_term_view only) |
| `metrics.organic_clicks` | Organic clicks | INT64 | count | sum |
| `metrics.organic_impressions` | Organic listings | INT64 | count | sum |
| `metrics.organic_queries` | Organic queries | INT64 | count | sum |
| `metrics.average_page_views` | Pages / session (GA import) | DOUBLE | count | wavg(sessions). Sessions are not exposed, so treat as non-additive. |
| `metrics.average_time_on_site` | Avg. session duration (GA import) | DOUBLE | s | non-additive (same reason) |
| `metrics.bounce_rate` | Bounce rate (GA import) | DOUBLE | ratio | non-additive (same reason) |
| `metrics.percent_new_visitors` | % new sessions (GA import) | DOUBLE | ratio | non-additive |

#### Conversions and value

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.conversions` | Conversions | DOUBLE | count (fractional) | sum |
| `metrics.conversions_value` | Conv. value | DOUBLE | money (**not** micros) | sum |
| `metrics.all_conversions` | All conv. | DOUBLE | count | sum |
| `metrics.all_conversions_value` | All conv. value | DOUBLE | money | sum |
| `metrics.view_through_conversions` | View-through conv. | INT64 | count | sum |
| `metrics.cross_device_conversions` | Cross-device conv. | DOUBLE | count | sum |
| `metrics.cross_device_conversions_value_micros` | Cross-device conv. value | INT64 | money-micros | sum. `cross_device_conversions_value` (DOUBLE, money) also exists. |
| `metrics.conversions_by_conversion_date` | Conversions (by conv. time) | DOUBLE | count | sum |
| `metrics.conversions_value_by_conversion_date` | Conv. value (by conv. time) | DOUBLE | money | sum |
| `metrics.all_conversions_by_conversion_date` | All conv. (by conv. time) | DOUBLE | count | sum |
| `metrics.all_conversions_value_by_conversion_date` | All conv. value (by conv. time) | DOUBLE | money | sum |
| `metrics.current_model_attributed_conversions` | Conversions (current model) | DOUBLE | count | sum |
| `metrics.current_model_attributed_conversions_value` | Conv. value (current model) | DOUBLE | money | sum |
| `metrics.platform_comparable_conversions` | Platform-comparable conv. | DOUBLE | count | sum (only on ad_group, ad_group_ad, campaign, customer, video, video_enhancement) |
| `metrics.platform_comparable_conversions_value` | Platform-comparable conv. value | DOUBLE | money | sum |
| `metrics.conversions_from_interactions_rate` | Conv. rate | DOUBLE | ratio | recompute: conversions / interactions (approximate; the documented numerator is conversions *from interactions*) |
| `metrics.all_conversions_from_interactions_rate` | All conv. rate | DOUBLE | ratio | recompute (approximate) |
| `metrics.cost_per_conversion` | Cost / conv. | DOUBLE | money | recompute: cost / conversions |
| `metrics.cost_per_all_conversions` | Cost / all conv. | DOUBLE | money | recompute |
| `metrics.value_per_conversion` | Value / conv. | DOUBLE | money | recompute: conversions_value / conversions |
| `metrics.value_per_all_conversions` | Value / all conv. | DOUBLE | money | recompute |
| `metrics.conversions_value_per_cost` | Conv. value / cost (ROAS) | DOUBLE | ratio-x | recompute: conversions_value / (cost_micros / 1e6) |
| `metrics.all_conversions_value_per_cost` | All conv. value / cost | DOUBLE | ratio-x | recompute |
| `metrics.conversions_from_interactions_value_per_interaction` | Conv. value / click | DOUBLE | money | recompute |
| `metrics.value_adjustment` | Value-rule adjustment | DOUBLE | money | sum |
| `metrics.original_conversion_value` | Original conv. value (before value rules) | DOUBLE | money | sum |
| `metrics.new_customer_lifetime_value` | New-customer lifetime value | DOUBLE | money | sum |
| `metrics.all_conversions_from_store_visit` | Store visits | DOUBLE | count | sum |
| `metrics.all_conversions_from_click_to_call` | Click-to-call conv. | DOUBLE | count | sum |

#### Shopping and cart data (requires cart-data conversions)

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.orders` | Orders | DOUBLE | count | sum |
| `metrics.revenue_micros` | Revenue | INT64 | money-micros | sum |
| `metrics.gross_profit_micros` | Gross profit | INT64 | money-micros | sum |
| `metrics.cost_of_goods_sold_micros` | COGS | INT64 | money-micros | sum |
| `metrics.units_sold` | Units sold | DOUBLE | count | sum |
| `metrics.average_order_value_micros` | AOV | INT64 | money-micros | recompute: revenue / orders |
| `metrics.average_cart_size` | Avg. cart size | DOUBLE | count | recompute: units_sold / orders |
| `metrics.gross_profit_margin` | Gross profit margin | DOUBLE | ratio | recompute: gross_profit / revenue |
| `metrics.lead_revenue_micros`, `metrics.cross_sell_revenue_micros` | Lead / cross-sell revenue | INT64 | money-micros | sum |
| `metrics.all_orders`, `metrics.all_revenue_micros`, `metrics.all_units_sold`, `metrics.all_gross_profit_micros` | Non-biddable "all" equivalents (added v24) | DOUBLE / INT64 | count / money-micros | sum |
| `metrics.benchmark_ctr` | Benchmark CTR | DOUBLE | ratio | non-additive (product_group_view only) |
| `metrics.benchmark_average_max_cpc` | Benchmark max CPC | DOUBLE | money | non-additive |

#### Video and YouTube

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.video_trueview_views` | TrueView views (was `video_views`) | INT64 | count | sum |
| `metrics.video_trueview_view_rate` | TrueView view rate | DOUBLE | ratio | wavg(impressions); the denominator includes thumbnail impressions |
| `metrics.video_trueview_view_rate_in_stream` / `_in_feed` / `_shorts` | View rate by format | DOUBLE | ratio | wavg(eligible impressions, which are not exposed); treat as non-additive |
| `metrics.trueview_average_cpv` | Avg. CPV (was `average_cpv`) | DOUBLE | money (see note 1) | wavg(video_trueview_views). Not equal to cost / views, because cost includes non-view spend. |
| `metrics.video_quartile_p25_rate` / `p50` / `p75` / `p100` | Video played to 25/50/75/100% | DOUBLE | ratio | wavg(impressions) |
| `metrics.video_watch_time_duration_millis` | Watch time | INT64 | ms | sum |
| `metrics.average_video_watch_time_duration_millis` | Avg. watch time | INT64 | ms | wavg(impressions that started playing; not exposed); approximate |
| `metrics.youtube_likes` / `youtube_shares` / `youtube_comments` | Shorts likes / shares / comments (v25+) | INT64 | count | sum |
| `metrics.engagements` | Engagements | INT64 | count | sum |

#### Viewability (Active View)

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.active_view_impressions` | Viewable impressions | INT64 | count | sum |
| `metrics.active_view_measurable_impressions` | Measurable impressions | INT64 | count | sum |
| `metrics.active_view_viewability` | Viewable rate | DOUBLE | ratio | recompute: active_view_impressions / active_view_measurable_impressions |
| `metrics.active_view_measurability` | Measurable rate | DOUBLE | ratio | recompute: measurable_impressions / impressions |
| `metrics.active_view_ctr` | Viewable CTR | DOUBLE | ratio | wavg(active_view_impressions) |
| `metrics.active_view_audible_impressions` | Audible impressions | INT64 | count | sum |

#### Auction and impression share (mostly Search/Shopping; daily-refresh competitive data)

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.search_impression_share` | Search IS | DOUBLE | ratio, clamped (values below 0.1 are reported as 0.0999) | wavg(eligible impressions). Eligible = impressions / IS, then recompute sum(impr) / sum(eligible). Clamping makes this approximate. |
| `metrics.search_budget_lost_impression_share` | Search lost IS (budget) | DOUBLE | ratio, clamped (values above 0.9 are reported as 0.9001) | wavg(eligible impressions) |
| `metrics.search_rank_lost_impression_share` | Search lost IS (rank) | DOUBLE | ratio | wavg(eligible impressions) |
| `metrics.search_top_impression_share` | Search top IS | DOUBLE | ratio | wavg(eligible top impressions; not exposed); approximate with eligible impressions |
| `metrics.search_absolute_top_impression_share` | Search abs. top IS | DOUBLE | ratio | same as above |
| `metrics.search_budget_lost_top_impression_share`, `search_rank_lost_top_impression_share`, `search_budget_lost_absolute_top_impression_share`, `search_rank_lost_absolute_top_impression_share` | Lost top / abs-top IS | DOUBLE | ratio | approximate wavg; prefer non-additive |
| `metrics.search_exact_match_impression_share` | Search exact match IS | DOUBLE | ratio | non-additive |
| `metrics.search_click_share` | Click share | DOUBLE | ratio, clamped | wavg(eligible clicks = clicks / share) |
| `metrics.top_impression_percentage` | Impr. (Top) % | DOUBLE | ratio | wavg(impressions) |
| `metrics.absolute_top_impression_percentage` | Impr. (Abs. top) % | DOUBLE | ratio | wavg(impressions) |
| `metrics.content_impression_share` | Display IS | DOUBLE | ratio, clamped | wavg(eligible impressions); only on ad_group, campaign, customer |
| `metrics.content_budget_lost_impression_share` / `content_rank_lost_impression_share` | Display lost IS | DOUBLE | ratio | wavg(eligible impressions) |
| `metrics.auction_insight_search_impression_share`, `_overlap_rate`, `_outranking_share`, `_position_above_rate`, `_top_impression_percentage`, `_absolute_top_impression_percentage` | Auction insights (per competitor domain via `segments.auction_insight_domain`) | DOUBLE | ratio | non-additive |

#### Quality

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.historical_quality_score` | Quality Score (historical) | INT64 | score 1–10 | non-additive. Impression-weighted averaging is a common convention, not a Google definition. Only on keyword_view, ad_group, campaign, customer. |
| `metrics.historical_creative_quality_score` | Ad relevance (historical) | ENUM | enum | non-additive |
| `metrics.historical_landing_page_quality_score` | Landing page exp. (historical) | ENUM | enum | non-additive |
| `metrics.historical_search_predicted_ctr` | Expected CTR (historical) | ENUM | enum | non-additive |
| `ad_group_criterion.quality_info.quality_score` | Current Quality Score | INT32 attribute | score | snapshot attribute, not a metric. Siblings: `creative_quality_score`, `post_click_quality_score`, `search_predicted_ctr`. |
| `metrics.relative_ctr` | Relative CTR (Display) | DOUBLE | ratio-x | non-additive |
| `metrics.speed_score` | Mobile speed score | INT64 | score 1–10 | non-additive |
| `metrics.mobile_friendly_clicks_percentage` | Mobile-friendly click rate | DOUBLE | ratio | wavg(mobile clicks; not exposed) |
| `metrics.optimization_score_uplift` | Optimization score uplift | DOUBLE | ratio | non-additive |

#### App

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.biddable_app_install_conversions` | App installs | DOUBLE | count | sum |
| `metrics.biddable_app_post_install_conversions` | In-app actions | DOUBLE | count | sum |
| `metrics.sk_ad_network_installs` | SKAdNetwork installs | INT64 | count | sum |
| `metrics.sk_ad_network_total_conversions` | SKAdNetwork conversions | INT64 | count | sum |

#### Reach and frequency (Display, Video, Demand Gen ("Discovery"), App)

| API field | Label | Type | Unit | Combine |
|---|---|---|---|---|
| `metrics.unique_users` | Unique users (reach) | INT64 | count | **non-additive** across days, campaigns or segments. Only on campaign and customer; date range ≤ 92 days. |
| `metrics.average_impression_frequency_per_user` | Avg. impression frequency per user | DOUBLE | ratio-x | non-additive; campaign only; ≤ 92 days |
| `metrics.unique_users_two_plus` … `unique_users_ten_plus` | Reach at 2+ … 10+ frequency | INT64 | count | non-additive. The field description says ≤ 31 days; the zero-metrics guide says ≤ 92 days for the buckets. The docs conflict, so test it. |
| `metrics.unique_users_info` and `*_plus_info` | Reach metadata (v26) | MESSAGE (`ReachMetricInfo`) | — | Tells you whether the value was suppressed (`PRIVACY_SUPPRESSION`, `QUALITY_SUPPRESSION`, `DATE_RANGE_BEYOND_RETENTION`, `LOW_QUALITY`, `COMPLETE`) |
| `metrics.primary_impressions` / `metrics.coviewed_impressions` | Primary / co-viewed impressions | INT64 | count | sum. Requires `segments.adjusted_age_range` and `segments.adjusted_gender`; allowlisted accounts only. |

Not included in the 136 above: about 120 lift-study and experiment fields (`*_brand_lift*`, `incremental_conversions*`, `relative_search_lift*`, `control_*`, `*_point_estimate`, `*_p_value`, `*_margin_of_error`), hotel and vertical-ads metrics, local-asset metrics, and asset-pinning counts. These are all statistical or vertical-specific and none are additive.

**Renamed fields to watch for.** `video_views`, `average_cpv` and `video_view_rate` **do not exist in v26**. The API diff tool shows they were replaced in v22 by `video_trueview_views`, `trueview_average_cpv` and `video_trueview_view_rate`. The Google Ads UI renamed "Views" to "TrueView views" in October 2025.

Sources: https://developers.google.com/google-ads/api/fields/v26/metrics ; https://developers.google.com/google-ads/api/reference/rpc/v26/Metrics ; https://developers.google.com/google-ads/api/docs/conversions/reporting ; https://developers.google.com/google-ads/api/docs/reporting/zero-metrics ; https://developers.google.com/google-ads/api/diff-tool/v22/versus-v21/diffs/common/metrics ; https://support.google.com/google-ads/answer/13982458 ; forum evidence on micros: https://groups.google.com/g/adwords-api/c/2DnFuul2qLM

### A2. Resources, levels and segments

#### Levels (resources to use in `FROM`) for a campaign → day → finer-level store

| Level | Resource | Notes |
|---|---|---|
| Account | `customer` | `customer.currency_code` and `customer.time_zone` (both immutable) |
| Manager hierarchy | `customer_client` | Lists child accounts under a manager (MCC) |
| Campaign | `campaign` | Includes `advertising_channel_type`, `advertising_channel_sub_type`, `bidding_strategy_type`, `status`, `primary_status`, `start_date_time` / `end_date_time` (v23+; replaced `start_date` / `end_date`) |
| Budget | `campaign_budget` | |
| Ad group | `ad_group` | |
| Ad | `ad_group_ad` | |
| Asset (per ad) | `ad_group_ad_asset_view` | RSA, App, Demand Gen; not Responsive Display |
| Keyword | `keyword_view` | Keyword text and match type come from `ad_group_criterion.keyword.text` / `.match_type` |
| Search term (ad group) | `search_term_view` | **Excludes Performance Max** |
| Search term (campaign, includes PMax) | `campaign_search_term_view` | Keyword segments drop PMax rows |
| Search term categories | `campaign_search_term_insight`, `customer_search_term_insight` | Data from March 2023 onward; the only resources where `segments.search_term` is selectable |
| Performance Max | `asset_group`, `asset_group_asset`, `asset_group_product_group_view`, `performance_max_placement_view` | The placement view has impression metrics only |
| Shopping product | `shopping_performance_view` | Plus `cart_data_sales_view` (v24+) |
| Demographics | `age_range_view`, `gender_view`, `income_range_view`, `parental_status_view` | Ad-group level. **Age and gender can't be combined in one query.** |
| Audiences | `ad_group_audience_view`, `campaign_audience_view` | |
| Geography | `geographic_view` (physical or interest location), `user_location_view` (physical location), `location_view` (targeted locations only; empty without location criteria), `distance_view` | |
| Placements / Display | `group_placement_view`, `detail_placement_view`, `managed_placement_view`, `display_keyword_view`, `topic_view` | Low-traffic placements may be aggregated |
| Landing pages | `landing_page_view`, `expanded_landing_page_view` | |
| Schedule | `ad_schedule_view` | |
| Calls | `call_view` | |
| Video | `video`, `video_enhancement` | |
| Click-level | `click_view` | Must filter to **one day**; at most **90 days** back |
| Conversion actions (settings) | `conversion_action` | |
| Paid and organic | `paid_organic_search_term_view` | |

#### Key segments (v26)

- **Time:** `segments.date`, `week` (Monday-based), `month`, `quarter`, `year`, `day_of_week`, `month_of_year`, `hour` (0–23).
  - **`hour` is only selectable with** customer, campaign, ad_group, bidding_strategy, campaign_group and the hotel/travel views. It is not available on ad, keyword or search-term level.
- **Device and network:**
  - `segments.device`: includes CONNECTED_TV, DESKTOP, MOBILE, TABLET, OTHER.
  - `segments.mobile_device_platform` (v24.1+).
  - `segments.ad_network_type`.
  - `segments.ad_sub_network_type`: must be selected together with `ad_network_type`.
  - `segments.slot`: ad position.
  - `segments.click_type`.
  - `segments.ad_format_type`, and `segments.ad_sub_format_type` (v25+; requires `ad_format_type`).
- **Geo:** `segments.geo_target_country/region/state/province/city/metro/county/district/postal_code/airport/canton/most_specific_location`.
  - These are only selectable with geographic_view, user_location_view, matched_location_interest_view and campaign/ad_group/customer.
  - `geo_target_city` is compatible with only 35 metrics; impression share is excluded.
- **Demographics:**
  - Use the views listed above. `segments.age_range` and `segments.gender` are only selectable on `lift_measurement_config`.
  - `segments.adjusted_age_range` and `segments.adjusted_gender` (campaign or customer, allowlisted accounts) must be selected together for reach stats.
- **Conversions:**
  - `segments.conversion_action`, `conversion_action_name`, `conversion_action_category`
  - `segments.conversion_attribution_event_type` (v26 added CLICK)
  - `segments.conversion_lag_bucket`, `conversion_or_adjustment_lag_bucket`
  - `segments.conversion_adjustment`
  - `segments.external_conversion_source`
  - `segments.new_versus_returning_customers`
- **Keyword and search:**
  - `segments.keyword.info.text` and `.match_type` (ad_group, ad_group_ad, the search-term views)
  - `segments.match_type` (keyword_view only)
  - `segments.search_term_match_type` and `search_term_match_source` (search-term views)
  - `segments.search_term_targeting_status`
- **Product (Shopping/PMax):** `segments.product_item_id`, `product_brand`, `product_category_level1..5`, `product_type_l1..l5`, `product_custom_attribute0..4`, `product_channel`, `product_condition`, plus the `product_sold_*` mirrors.
- **Asset and PMax:** `segments.asset_interaction_target.*`, `segments.ad_using_video`, `segments.ad_using_product_data` (PMax only).

#### Combination rules that matter

1. **Conversion segments drop delivery metrics.** With `segments.conversion_action` (or `_name`, `_category`, `conversion_attribution_event_type`, `conversion_lag_bucket`, `new_versus_returning_customers`) in the query, `impressions`, `clicks`, `cost_micros`, `ctr` and impression share are **not selectable**. Only about 80 conversion-type metrics are left. Rows with zero conversions are dropped.
   - **Run conversion-action breakdowns as a separate query** and join them to the delivery rows on date plus entity.
2. **Age × gender cannot be combined.** You can report by `age_range_view` or by `gender_view`, but not both in one query.
3. **`segments.keyword.*` filters out other campaign types.** Results are restricted to Search-network keyword rows: DSA, Shopping and PMax are excluded.
4. **Non-date segments in `WHERE` must also be in `SELECT`.** Core date segments in `SELECT` require a finite date range in `WHERE`.
5. **Each segment narrows what else you can select.** Compatibility is the intersection of each field's `selectable_with` lists. Examples:
   - `segments.date` is compatible with 328 of 373 metrics; `segments.device` with 230; `segments.click_type` with 103; `segments.slot` with 57.
   - Use `GoogleAdsFieldService` or the query validator to check combinations programmatically.
6. **Some selections add a segmentation level.**
   - Selecting fields from a "segmenting resource" adds another grain. Example: campaign fields selected in a `campaign_budget` query segment the results by campaign.
   - `search_term_view` is implicitly segmented by ad group.
7. **Version-specific removals.**
   - v24 removed `ad_sub_network_type` from `campaign_budget`, and `click_type` from the asset views.
   - In v26.2, `geo_target_country` with hotel/vertical segments requires an itinerary segment.

Sources: https://developers.google.com/google-ads/api/fields/v26/segments ; https://developers.google.com/google-ads/api/docs/reporting/segmentation ; resource pages under https://developers.google.com/google-ads/api/fields/v26/ (age_range_view, gender_view, search_term_view, campaign_search_term_view, click_view, geographic_view, location_view, keyword_view, customer, campaign) ; https://developers.google.com/google-ads/api/docs/conversions/reporting

### A3. Data rules

- **Money.**
  - Fields ending in `_micros` are INT64 in **account currency × 1,000,000**.
  - `conversions_value`, `all_conversions_value` and most `*_value` fields are DOUBLE in plain currency units.
  - Derived cost averages (`average_cpc` and similar) are DOUBLE and behave as micros (see note 1 in A1).
- **Currency.**
  - Read `customer.currency_code` (ISO 4217, immutable) per account.
  - The API does **not** convert currencies. Cross-account totals need your own FX step. `cost_converted_currency_per_platform_comparable_conversion` is the one exception, but it is a narrow field.
- **Time zone.**
  - All dates, `hour` values and `DURING` ranges are evaluated in `customer.time_zone` (immutable). They are not in UTC.
  - Store the account time zone with each row. Accounts in different time zones do not share day boundaries.
- **Date ranges.**
  - Use `BETWEEN 'YYYY-MM-DD' AND ...` or `DURING LAST_7_DAYS` etc.
  - Week, month and quarter filters must use the first day of the period, otherwise you get `MISALIGNED_DATE_FOR_FILTER`.
- **How far back data goes (policy since 2026-06-01).**
  - `segments.date`, `week` and `hour`: **37 months**. Older ranges return `DateRangeError.REQUESTED_DATE_GRANULARITY_NOT_SUPPORTED` in v24+.
  - Month, quarter, year or unsegmented queries: **11 years**. The range must align to whole calendar months.
  - Reach metrics: **36 months**.
  - `click_view`: **90 days**.
  - Search term insight: data from **March 2023**.
- **Freshness** (Google Ads Help "About data freshness"):
  - Clicks, impressions, cost and last-click conversions refresh **hourly**. Google API staff say the usual lag is under 3 hours; that comes from the forum, not official docs.
  - Non-last-click conversions arrive by about the next afternoon. Google Ads conversion tracking lags 3 h (last click) or 15 h (other models).
  - Automatic placements, geographic and search terms are ready the next morning.
  - **Search impression share, top/abs-top IS and auction insights take about 3 days.** Shopping IS and auction insights take about 5 days.
  - Reach metrics are ready the next day. Search click share has a 3-day delay.
  - Data keeps changing afterwards: invalid clicks are removed retroactively, conversions arrive late within the conversion window, and billing adjustments happen.
  - **Re-pull a trailing window**: at least the last 3 days, and up to the longest click-through window for conversions. That window can be up to 90 days for most actions; I could not confirm the max for all action types.
- **Attribution.**
  - Conversions are reported on the **date of the ad interaction**. Use the `*_by_conversion_date` metrics for conversion-time reporting.
  - Each conversion action carries its own settings: `conversion_action.click_through_lookback_window_days`, `view_through_lookback_window_days`, `attribution_model_settings.attribution_model` (DATA_DRIVEN, LAST_CLICK, EXTERNAL; legacy rules-based enums still listed), `counting_type` (ONE_PER_CLICK / MANY_PER_CLICK), `include_in_conversions_metric` and `primary_for_goal`.
  - `metrics.conversions` counts only actions with `include_in_conversions_metric = true`. `all_conversions` counts every action, plus extras such as store visits and calls.
  - `current_model_attributed_*` restates history under the current model.
- **Conversion-action breakdown.** Segment by `segments.conversion_action` or `conversion_action_name` to get one row per action per entity. Delivery metrics cannot be selected in the same query (see A2 rule 1). Custom columns from the UI are not available through the API.
- **Zero rows.** Segmented queries drop rows where every selected metric is zero. Dates with no activity don't appear.
- **Fractional values.** `conversions` is DOUBLE because data-driven attribution assigns fractional credit.

Sources: https://developers.google.com/google-ads/api/docs/query/date-ranges ; https://developers.google.com/google-ads/api/docs/reporting/zero-metrics ; https://developers.google.com/ads/blog/posts/2026/05/new-data-retention-policy-for-google ; https://support.google.com/google-ads/answer/2544985 ; https://developers.google.com/google-ads/api/fields/v26/conversion_action ; https://developers.google.com/google-ads/api/fields/v26/customer ; https://developers.google.com/google-ads/api/docs/conversions/reporting

### A4. Access

- **OAuth 2.0.**
  - Scope: `https://www.googleapis.com/auth/adwords`. This single scope covers reading and writing; there is no read-only Ads scope.
  - Flows: user authentication (desktop or web, using a refresh token) and service accounts. Service accounts are added as users of the Ads account and don't need impersonation.
  - Header `Authorization: Bearer <token>` on every call.
  - Header `login-customer-id: <manager CID without hyphens>` when calling a client account through a manager (MCC). It is not needed for direct access.
  - Header `linked-customer-id` is only for partners acting on linked accounts.
- **Developer tokens were sunset on 2026-09-09.** Access levels now belong to the **Google Cloud project** that owns the OAuth client or service account.
  - The `developer-token` header is "optional and ignored". A future major version will reject it, so stop sending it.
  - Existing tokens' levels carried over only to Cloud projects that made calls in the 90 days before the sunset. A token cannot be moved to a new project.
- **Access levels** (shown on the Google Ads API Overview page in the Cloud Console):

| Level | Accounts | Daily operations | How you get it / review |
|---|---|---|---|
| Test | Test accounts only | 15,000 | Automatic when you enable the API |
| Explorer | Test and production | **2,880/day on production**, 15,000 on test | Apply in the console; "automated review and approval in most cases". Blocks account creation and linking, user management, Keyword Planner / Reach Plan / Audience Insights, billing, and multi-party approvals. |
| Basic | Test and production | 15,000 | Requires **brand verification** of the Cloud project: OAuth consent screen set to External and In production. The verification itself "takes a few minutes". Upgrade may be automatic. |
| Standard | Test and production | Unlimited (per-service limits still apply) | Manual compliance audit, typically **10 business days**. Be ready to describe the tool and its audience, provide a demo login, and meet Required Minimum Functionality. Permissible use is declared at this level (reporting, management, or research). |

  "Per day" is a sliding 24-hour window.

- **Quotas and rate limits.**
  - Each `Search` or `SearchStream` call counts as 1 operation. Following a valid page token does not count.
  - `Search` returns fixed pages of up to 10,000 rows. Setting `page_size` now errors with `PAGE_SIZE_NOT_SUPPORTED`.
  - gRPC messages are capped at 64 MB.
  - Throttling is per query pattern: `QuotaError.EXCESSIVE_SHORT_TERM_QUERY_RESOURCE_CONSUMPTION` (wait 5 min) and `EXCESSIVE_LONG_TERM_…` (wait 30 min). `query_resource_consumption` on each response lets you monitor cost.
  - Rate and quota violations return `RESOURCE_EXHAUSTED`.
  - GAQL `IN` lists are limited to 20,000 values.
  - Hourly system rate limits apply at every level. No exact QPS figure is published for reporting.
  - Google recommends one large report per account over many small ones, and caching entity attributes (with change_event / change_status).
- **Google review needed:**
  - Brand verification for Basic.
  - Manual audit for Standard.
  - Possibly Google OAuth app verification of the consent screen for external users. The Ads docs don't say whether `adwords` is a sensitive or restricted scope; **unverified**.
  - Customer Match and new `UploadClickConversions` integrations are restricted for new adopters in 2026 and should go through the Data Manager API instead. This doesn't affect reporting.

Sources: https://developers.google.com/google-ads/api/docs/api-policy/access-levels ; https://developers.google.com/google-ads/api/docs/api-policy/developer-token ; https://developers.google.com/google-ads/api/docs/api-policy/brand-verification ; https://developers.google.com/google-ads/api/rest/auth ; https://developers.google.com/google-ads/api/docs/best-practices/quotas ; https://developers.google.com/google-ads/api/docs/productionize/manage-data-efficiently ; https://developers.google.com/google-ads/api/docs/reporting/paging

### A5. Pitfalls for an aggregator

1. **Store bases, not rates.** CTR, CPC, CPM, CPA, ROAS, conversion rate and AOV must be recomputed from summed bases. Averaging daily rates is wrong.
2. **Impression-share family.**
   - The values are clamped (0.0999 floor, 0.9001 ceiling), and the eligible-impression denominator isn't exposed.
   - Rolling up via impressions / IS is only approximate. Re-query at the target grain when you need exact values.
   - IS isn't available with geo, click_type, slot, hour-at-keyword or conversion segments.
   - IS lags about 3 days, so your trailing re-pull must cover that.
3. **Reach (`unique_users*`, `average_impression_frequency_per_user`) is never additive.**
   - It is campaign and customer level only, with limited date ranges, and it can be suppressed. Read the `*_info` field so a suppressed value isn't mistaken for 0.
   - Store it per (entity, date range) query, not per day.
4. **Micros versus currency units** are mixed inside the same family: `cross_device_conversions_value` versus `cross_device_conversions_value_micros`, and `conversions_value` (units) versus `revenue_micros`.
5. **Conversions keep changing.** Late conversions, DDA restatement and value rules mean you must re-ingest a rolling window. Interaction-date and conversion-date metrics will never match day by day.
6. **Conversion-action breakdown is a separate query** without cost or clicks.
7. **Search terms.** `search_term_view` misses PMax; `campaign_search_term_view` includes it. Low-volume terms are hidden for privacy (not confirmed on the v26 pages).
8. **Zero-row suppression.** Missing days mean zero. Fill gaps on your side.
9. **Time zones and currencies differ per account.** No FX conversion is done for you.
10. **Recent breaking changes:**
    - 37-month granular retention (2026-06-01).
    - Developer token sunset (2026-09-09).
    - `video_views` → `video_trueview_views`, `average_cpv` → `trueview_average_cpv`, `video_view_rate` → `video_trueview_view_rate` (v22).
    - `campaign.start_date` / `end_date` → `start_date_time` / `end_date_time` (v23).
    - Asset performance-label metrics removed (v23).
    - Segment removals (v24).
    - `segments.user_set_dates` type change (v26).
    - About 13-month version sunsets force regular upgrades.
11. **Custom columns, and UI-only metrics such as "Conversions (platform comparable)",** exist only on a few resources or not at all. Check per resource.

Sources: as above plus https://developers.google.com/google-ads/api/docs/release-notes

---

## Part B: Google Analytics 4, Data API v1 (v1beta, with v1alpha extras)

### B0. Size of the surface (counted from the API schema page)

| Item | Count | Notes |
|---|---|---|
| Built-in metrics | **86** | Plus per-property custom metrics: `customEvent:param`, `averageCustomEvent:param`, `countCustomEvent:param`, and per-key-event rates `sessionKeyEventRate:event_name` / `userKeyEventRate:event_name` |
| Built-in dimensions | **374** | Over half are integration or attribution variants. CM360, DV360, SA360 and Google Ads each come in event-scoped, `session*` and `firstUser*` forms. Plus custom `customEvent:`, `customUser:`, `customItem:`, and custom channel groups (`sessionCustomChannelGroup:ID`, etc.). |
| Full per-property list | via `properties/{id}/metadata` (getMetadata) | Returns types (for example currency or seconds) and deprecated names |

Source: https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema

### B1. Metrics (all 86 built-ins, grouped)

GA4 returns rates as **fractions**: 0.2761 means 27.61%. Money comes in property currency, or in `currencyCode` if you request one. GA4 money is **not** in micros.

**Combine** uses the same legend as Part A, with one addition:

- **distinct**: a distinct-user count. It is not additive across days, and it is not additive across dimensions where a user can appear in more than one row (device, source, page). Re-query the API at the needed grain.

#### Users and sessions

| API name | Label | Unit | Combine |
|---|---|---|---|
| `activeUsers` | Active users | count | distinct |
| `totalUsers` | Total users | count | distinct |
| `newUsers` | New users | count | about additive over days (first_visit / first_open happens once per user-device) |
| `active1DayUsers` / `active7DayUsers` / `active28DayUsers` | 1/7/28-day active users | count | non-additive (rolling window ending on the last day of the range) |
| `dauPerMau` / `dauPerWau` / `wauPerMau` | Stickiness ratios | ratio | non-additive |
| `sessions` | Sessions | count | sum (approximate, HLL++) |
| `engagedSessions` | Engaged sessions | count | sum |
| `engagementRate` | Engagement rate | ratio | recompute: engagedSessions / sessions |
| `bounceRate` | Bounce rate | ratio | recompute: 1 − engagedSessions / sessions |
| `sessionsPerUser` | Sessions per user | ratio-x | non-additive (user denominator) |
| `averageSessionDuration` | Avg. session duration | s | wavg(sessions) |
| `userEngagementDuration` | User engagement time | s | sum |
| `scrolledUsers` | Scrolled users (90%) | count | distinct |
| `screenPageViews` | Views | count | sum |
| `screenPageViewsPerSession` | Views per session | ratio-x | recompute: views / sessions |
| `screenPageViewsPerUser` | Views per user | ratio-x | non-additive |
| `eventCount` | Event count | count | sum |
| `eventCountPerUser` | Events per user | ratio-x | non-additive |
| `eventsPerSession` | Events per session | ratio-x | recompute: eventCount / sessions |
| `eventValue` | Event value (sum of `value` param) | number | sum |

#### Key events (formerly "conversions")

| API name | Label | Unit | Combine |
|---|---|---|---|
| `keyEvents` | Key events | count (can be fractional under DDA with event-scoped dimensions) | sum |
| `sessionKeyEventRate` | Session key event rate | ratio | wavg(sessions). The numerator (sessions with a key event) isn't exposed. |
| `userKeyEventRate` | User key event rate | ratio | non-additive |
| `sessionKeyEventRate:event_name` / `userKeyEventRate:event_name` | Per-key-event rates | ratio | same as above |

Renamed 2024-05-06:

| Old name | New name |
|---|---|
| `conversions` | `keyEvents` |
| `sessionConversionRate` | `sessionKeyEventRate` |
| `userConversionRate` | `userKeyEventRate` |
| `advertiserAdCostPerConversion` | `advertiserAdCostPerKeyEvent` |
| `purchaserConversionRate` | `purchaserRate` |
| `firstTimePurchaserConversionRate` | `firstTimePurchaserRate` |
| `isConversionEvent` (dimension) | `isKeyEvent` |

I could not confirm a per-event count metric of the form `keyEvents:event_name` on the schema page. Check with getMetadata.

#### Advertising cost (from linked Google Ads / SA360 / DV360, or cost-data import)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `advertiserAdCost` | Ads cost | money | sum |
| `advertiserAdClicks` | Ads clicks | count | sum |
| `advertiserAdImpressions` | Ads impressions | count | sum |
| `advertiserAdCostPerClick` | Ads CPC | money | recompute: cost / clicks |
| `advertiserAdCostPerKeyEvent` | Cost per key event | money | recompute: cost / keyEvents |
| `returnOnAdSpend` | ROAS | ratio-x | recompute: totalRevenue / advertiserAdCost |

#### Revenue and ecommerce

| API name | Label | Unit | Combine |
|---|---|---|---|
| `totalRevenue` | Total revenue | money | sum |
| `purchaseRevenue` | Purchase revenue (net of refunds) | money | sum |
| `grossPurchaseRevenue` | Gross purchase revenue | money | sum |
| `refundAmount` | Refund amount | money | sum |
| `shippingAmount` / `taxAmount` | Shipping / tax | money | sum |
| `totalAdRevenue` | Total ad revenue (publisher) | money | sum |
| `transactions` | Transactions | count | sum |
| `ecommercePurchases` | Ecommerce purchases | count | sum |
| `averagePurchaseRevenue` | Avg. purchase revenue | money | recompute: purchaseRevenue / transactions (approximate) |
| `averageRevenuePerUser` (ARPU), `averagePurchaseRevenuePerUser`, `averagePurchaseRevenuePerPayingUser` (ARPPU) | Per-user revenue | money | non-additive |
| `totalPurchasers` | Total purchasers | count | distinct |
| `firstTimePurchasers` | First-time purchasers | count | about additive over days |
| `purchaserRate`, `firstTimePurchaserRate`, `firstTimePurchasersPerNewUser`, `transactionsPerPurchaser` | Purchaser ratios | ratio | non-additive |
| `addToCarts`, `checkouts` | Add-to-carts, checkouts | count | sum |
| `cartToViewRate`, `purchaseToViewRate` | Funnel rates (user-based) | ratio | non-additive |
| `itemRevenue`, `grossItemRevenue`, `itemRefundAmount`, `itemDiscountAmount` | Item revenue | money | sum |
| `itemsViewed`, `itemsAddedToCart`, `itemsCheckedOut`, `itemsPurchased`, `itemsViewedInList`, `itemsClickedInList`, `itemsViewedInPromotion`, `itemsClickedInPromotion` | Item quantities | count | sum |
| `itemViewEvents`, `itemListViewEvents`, `itemListClickEvents`, `promotionViews`, `promotionClicks` | Item events | count | sum |
| `itemListClickThroughRate`, `itemPromotionClickThroughRate` | Item CTRs (user-based) | ratio | non-additive |

#### Publisher ads (AdMob / ad_impression)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `publisherAdImpressions` | Publisher ad impressions | count | sum |
| `publisherAdClicks` | Publisher ad clicks | count | sum |
| `adUnitExposure` | Ad unit exposure | ms | sum |

#### Search Console (requires a Search Console link)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `organicGoogleSearchClicks` | Organic clicks | count | sum |
| `organicGoogleSearchImpressions` | Organic impressions | count | sum |
| `organicGoogleSearchClickThroughRate` | Organic CTR | ratio | recompute: clicks / impressions |
| `organicGoogleSearchAveragePosition` | Avg. position | number | wavg(impressions) |

#### Cohort and app

| API name | Label | Unit | Combine |
|---|---|---|---|
| `cohortActiveUsers`, `cohortTotalUsers` | Cohort users | count | non-additive; only valid with `cohortSpec` |
| `crashAffectedUsers` | Crash-affected users | count | distinct |
| `crashFreeUsersRate` | Crash-free users rate | ratio | non-additive |

GA4 has no built-in video, viewability, impression-share or reach/frequency metrics. Those exist only in Google Ads.

Source: https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema ; https://developers.google.com/analytics/devguides/reporting/data/v1/changelog

### B2. Dimensions and how they combine

- **Time** (property time zone):
  - `date` (YYYYMMDD), `dateHour`, `dateHourMinute`, `hour`, `minute`, `day`, `dayOfWeek`, `dayOfWeekName`
  - `week`, `isoWeek`, `isoYearIsoWeek`, `yearWeek`, `month`, `yearMonth`, `year`
  - `nthDay` / `nthWeek` / ...
  - `firstSessionDate`
- **Traffic source, in three scopes:**
  - Event (key-event attribution): `source`, `medium`, `sourceMedium`, `campaignName`, `campaignId`, `defaultChannelGroup`, `primaryChannelGroup`
  - Session: `sessionSource`, `sessionMedium`, `sessionSourceMedium`, `sessionCampaignName`, `sessionDefaultChannelGroup`, `sessionPrimaryChannelGroup`, `sessionManual*`
  - First user: `firstUserSource`, `firstUserMedium`, `firstUserSourceMedium`, `firstUserCampaignName`, `firstUserDefaultChannelGroup`
- **Google Ads join keys:** `googleAdsCustomerId`, `googleAdsAccountName`, `googleAdsCampaignId`, `googleAdsCampaignName`, `googleAdsCampaignType`, `googleAdsAdGroupId`, `googleAdsAdGroupName`, `googleAdsAdNetworkType`, `googleAdsCreativeId`, `googleAdsKeyword`, `googleAdsQuery`. Each also comes in `session*` and `firstUser*` forms.
  - There are equivalent sets for `cm360*`, `dv360*` and `sa360*`.
  - Event-scoped `campaignName` / `campaignId` are "present only for key events".
- **Device and tech:** `deviceCategory` (Desktop/Tablet/Mobile), `platform`, `platformDeviceCategory`, `operatingSystem`, `browser`, `deviceModel`, `mobileDeviceBranding`, `screenResolution`, `appVersion`.
- **Geo:** `country`, `countryId`, `region`, `city`, `cityId`, `continent`, `language`.
- **Demographics and audiences** (subject to thresholds): `userAgeBracket`, `userGender`, `brandingInterest`, `audienceId`, `audienceName`.
- **Content:** `pagePath`, `pagePathPlusQueryString`, `pageTitle`, `landingPage`, `landingPagePlusQueryString`, `fullPageUrl`, `hostName`, `unifiedScreenName`, `contentGroup`.
- **Events:** `eventName`, `isKeyEvent`.
- **Ecommerce (item-scoped):** `itemId`, `itemName`, `itemBrand`, `itemCategory`..`itemCategory5`, `itemListName`, `itemPromotionName`, `transactionId`, `orderCoupon`, `currencyCode`.
- **User:** `newVsReturning`, `signedInWithUserId`.
- **Combination rules:**
  - Incompatible dimension and metric pairs make the request **fail**. Typical examples are item-scoped dimensions with session or user metrics, and cost metrics with non-ad dimensions (typical cases; I did not confirm each one).
  - Use `checkCompatibility` before building a query. Each incompatible request counts toward the client-error quota.
  - Adding dimensions can lower metric totals, because only events that carry the dimension are counted.
  - Up to **4 date ranges** per request.
  - `limit` defaults to 10,000 rows and has a **250,000-row maximum** per request; page with `offset`.
  - I could not find the per-request maximum number of dimensions and metrics in the current docs (commonly cited as 9 and 10; **unverified**).

Sources: https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/DateRange ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/checkCompatibility ; https://developers.google.com/analytics/devguides/reporting/data/v1/reporting-data-expectations

### B3. Data rules

- **Currency.**
  - Reports use the property's currency unless the request sets `currencyCode`. The response echoes it in `metadata.currencyCode`.
  - The `currencyCode` *dimension* is the local currency sent on the event, which is a different thing.
  - Money is in decimal units; there are no micros.
- **Time zone.**
  - Dates and hours are in the property's reporting time zone, returned in `metadata.timeZone` (IANA).
  - Relative dates such as `NdaysAgo`, `yesterday` and `today` resolve in that time zone.
- **Freshness.**
  - Standard properties: daily data in about **12 h**, intraday in **2–6 h**, realtime in minutes. 360 properties: intraday about 1 h.
  - Large 360 properties: 18 h. XL: 24 h or more.
  - "Data processing can take 24-48 hours", and late data can arrive up to 7 days later.
  - **Re-pull a trailing window of at least 3 days** (Google's text supports up to 7).
- **Retention.**
  - The property's retention setting (2 or 14 months; 26, 38 or 50 months on 360) applies **only to explorations and funnel reports**. Standard aggregated reports are unaffected.
  - The setting is always 2 months for age, gender and interest data.
  - Since 2026-06-01, the Data API **truncates `advertiserAdCost`, `advertiserAdClicks` and `advertiserAdImpressions` to the latest 36 months when `date` (or a date-like dimension) is in the report**. `metadata.dataTruncationReasons` (added 2026-09-14) flags this.
- **Attribution.**
  - Reporting attribution model: data-driven or last click. First click, linear, time decay and position-based were removed in November 2023.
  - Lookback windows: acquisition key events 30 days (or 7); other key events 90 days (or 30 or 60).
  - Model changes apply retroactively. Lookback changes apply going forward only.
  - Model changes affect event-scoped traffic dimensions only. Session and first-user dimensions are not affected.
  - Under DDA, `keyEvents` and the revenue metrics can be fractional.
- **Key-event breakdown.**
  - Use `eventName` with `keyEvents` (filter `isKeyEvent = "true"`), or the per-event rate metrics.
  - v1alpha (2026-04-23) adds the Conversion performance report via `ConversionSpec`, with `conversionActions` and attribution model DATA_DRIVEN or LAST_CLICK. It is not available to every property.
- **Empty rows.** Rows where every metric is zero are dropped unless you set `keepEmptyRows: true`. Even then, values never logged at all are never returned.

Sources: https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport ; https://support.google.com/analytics/answer/11198161 ; https://support.google.com/analytics/answer/7667196 ; https://support.google.com/analytics/answer/10597962 ; https://developers.google.com/ads/blog/posts/2026/05/new-data-retention-policy-for-google ; https://developers.google.com/analytics/devguides/reporting/data/v1/changelog

### B4. Access and quotas

- **OAuth scopes.**
  - `https://www.googleapis.com/auth/analytics.readonly` (recommended) or `https://www.googleapis.com/auth/analytics`.
  - `analytics.chatbot.read` is needed only for v1alpha `chat`.
- **Setup.**
  - Enable "Google Analytics Data API" in a Cloud project.
  - The user, or a service account added to the property, needs at least the **Viewer** role. Viewer "can see settings and data"; Analyst, Marketer, Editor and Administrator include it.
  - The **No Cost Metrics** and **No Revenue Metrics** data restrictions make those values show as 0. In the API they appear under `schemaRestrictionResponse` (`COST_DATA`, `REVENUE_DATA`).
  - There is no developer-token or access-level application like Google Ads. Normal Google OAuth consent-screen verification rules apply to external apps; `analytics.readonly` sensitivity was not checked here.
- **Property quotas, per property, Standard vs 360 (Core reporting):**

| Quota | Standard | 360 |
|---|---|---|
| Tokens per day | 200,000 | 2,000,000 |
| Tokens per hour | 40,000 | 400,000 |
| Tokens per project per property per hour | 14,000 | 140,000 |
| Concurrent requests | 10 | 50 |
| Server errors (500/503/504) per project per property per hour | 10 | 50 |

- **Other quota rules.**
  - Realtime and Funnel have separate buckets of the same size.
  - Most requests cost 10 tokens or fewer. Cost grows with rows, dimensions, date range, cardinality and property volume.
  - Daily quotas reset at midnight Pacific. Exhausting any bucket returns `429 RESOURCE_EXHAUSTED`.
  - Send `returnPropertyQuota: true` to monitor usage.
  - **120 "potentially thresholded" requests per property per hour.** Requests using `userAgeBracket`, `userGender`, `brandingInterest`, `audienceId` or `audienceName` count against this.
  - 10,000 client errors per project per property per 15 minutes, otherwise the project is blocked for that window.
  - `batchRunReports` takes up to 5 reports per call, and each one is still charged.

Sources: https://developers.google.com/analytics/devguides/reporting/data/v1/quotas ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport ; https://developers.google.com/analytics/devguides/reporting/data/v1/quickstart-client-libraries ; https://support.google.com/analytics/answer/9305587 ; https://developers.google.com/analytics/devguides/reporting/data/v1/changelog

### B5. Pitfalls for an aggregator

1. **User metrics are distinct counts.** `activeUsers`, `totalUsers`, `totalPurchasers`, `scrolledUsers` and the cohort and stickiness metrics cannot be summed over days or over most dimensions. Store them per (range, dimension set) query, or re-query. Sessions and events are additive.
2. **Counts are approximate.** Users and sessions are estimated with HLL++. Expect small mismatches between the sum of rows and the total, and between the API and the UI.
3. **Sampling.**
   - `runReport` can return sampled data. Check `metadata.samplingMetadatas` (`samplesReadCount` / `samplingSpaceSize`).
   - Event-level query quota: 10M events on Standard, up to 1B on 360. Standard reports are normally unsampled.
   - v1alpha `reportTasks` with `samplingLevel` (including `UNSAMPLED`) is for 360.
   - For unsampled raw data, use the BigQuery export.
4. **Thresholding.**
   - Rows with few users are withheld when demographics, interests, audiences or search-query data are involved. `metadata.subjectToThresholding` flags it.
   - The thresholds are system-defined and undisclosed.
5. **The (other) row.**
   - High-cardinality reports (more than about 500 values per day) roll rare values into "(other)". Filters don't look inside it.
   - Check `metadata.dataLossFromOtherRow`, and prefer narrower queries.
6. **Scope mismatch.** Event-scoped `campaignName` (key events only) differs from session-scoped `sessionCampaignName`. Pick one scope per metric and label it.
7. **Renames.** Old `conversions`-family names are deprecated (see B1). Use getMetadata `deprecatedApiNames` to map them.
8. **Ad-cost truncation.** Since 2026-06-01, ad-cost metrics with `date` are truncated to 36 months. Backfill early and store the data yourself.
9. **Restricted users.** Cost and revenue silently show as 0 for users with data restrictions. Check `schemaRestrictionResponse` and don't store those zeros as real values.
10. **Settings rewrite history.** Attribution-model changes rewrite event-scoped history. Lookback-window and key-event changes apply going forward only.

Sources: https://developers.google.com/analytics/devguides/reporting/data/v1/reporting-data-expectations ; https://support.google.com/analytics/answer/13331292 ; https://support.google.com/analytics/answer/9383630 ; https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData ; https://developers.google.com/analytics/devguides/reporting/data/v1/quotas

---

## Unverified or open items

- Whether `average_cpc`, `average_cpm`, `average_cpe`, `average_cost` and `trueview_average_cpv` are in micros. Google's API forum confirms it for `average_cpc`, but the official reference is silent.
- The date-range limit for `unique_users_*_plus`: the field descriptions say 31 days, the zero-metrics guide says 92.
- Whether the `adwords` OAuth scope triggers full Google OAuth app verification (sensitive or restricted classification).
- Whether the Google Ads search-term views hide low-volume terms in v26 (not stated on the v26 view pages I read).
- The maximum click-through lookback window for every conversion action type.
- The GA4 per-request limits on dimensions and metrics (commonly cited as 9 and 10).
- Whether a `keyEvents:event_name` count metric exists. Only the per-key-event *rate* metrics are on the schema page.
- The exact GA4 dimension and metric incompatibilities. Use `checkCompatibility`.
- The forum figure that Google Ads data usually lags under 3 hours. It comes from Google staff on the API forum, not official docs.
