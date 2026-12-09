# Meta Ads Insights API and TikTok API for Business (Reporting): connector and metric-library research

Research date: 9 December 2026.

## Versions and how the sources were read

**Meta.** Marketing API changelog: latest is **v27.0** (released 4 Nov 2026). v26.0 came out 29 Jul 2026. v25.0 runs until 23 Feb 2027 and v24.0 until 10 Nov 2026. The narrative guides (Insights overview, Breakdowns, Limits and Best Practices, Rate Limiting, Authorization) show v27.0 in their examples. The auto-generated insights edge reference pages (ad, ad set, campaign, account) still show **v25.0** in their examples. I read the docs as Markdown from `developers.facebook.com/documentation/ads-commerce/...md` (the old `/docs/marketing-api/...` URLs now return 404 or redirect).

The v25 reference page leaves out several fields that are still live, such as `quality_ranking`, `unique_ctr` and `video_thruplay_watched_actions`. I therefore also checked them against Meta's machine-readable API spec, `api_specs/specs/AdsInsights.json` in the facebook-business-sdk-codegen repo. The Marketing API changelog links to that repo as the source of out-of-cycle changes. I used the copy last regenerated on 19 Nov 2026; it lists 237 fields.

**TikTok.** I used API **v1.3**: the endpoint is `https://business-api.tiktok.com/open_api/v1.3/report/integrated/get/`, and all doc URLs are `/portal/docs/.../v1.3`. **I could not open the TikTok docs portal (business-api.tiktok.com).** It returned HTTP 403 to both automated fetch tools, and the in-app browser was refused. The TikTok facts below come from three places:

- (a) The official TikTok GitHub SDK, `github.com/tiktok/tiktok-business-api-sdk`. Its OpenAPI YAML for `report/integrated/get` and `report/task/create` gives the exact parameter names and enums.
- (b) Text excerpts of official business-api.tiktok.com pages returned by web search. These are marked **[TT-doc]**.
- (c) For metric field names only: the open-source Airbyte TikTok Marketing connector (`airbyte-integrations/connectors/source-tiktok-marketing/manifest.yaml`). It sends these names to the live API, but it is a secondary source and is marked **[conn]**.

TikTok's own help centre (ads.tiktok.com/help) was readable and is used for attribution defaults. **Treat every TikTok item marked [conn], and any item marked "unverified", as needing a check against the portal before you ship.**

Legend used below:

- Agg (how a metric combines across days and rows):
  - **SUM**: additive.
  - **RECALC**: recompute from summed components. Never average the ratios.
  - **NON-ADD**: cannot be derived from daily or row data; query the platform for the exact date range and grouping.
  - **N/A**: attribute or label, not a number.
- Aggregation rules are my derivation from each metric's definition, except where a doc is cited.

---

# PART A: META (Facebook/Instagram) ADS INSIGHTS API

## A1. How the API is shaped

- Edges: `GET /act_{ad_account_id}/insights`, `/{campaign_id}/insights`, `/{adset_id}/insights` and `/{ad_id}/insights`. A `POST` to the same edges creates an async `AdReportRun`.
- Key parameters, with defaults from the reference:
  - `level` = `account|campaign|adset|ad`.
  - `fields`: defaults to `impressions,spend`.
  - `date_preset`: default `last_30d`; also `today`, `yesterday`, `last_3d/7d/14d/28d/30d/90d`, `this_month`, `last_month`, `this_quarter`, `last_quarter`, `this_year`, `last_year`, `maximum`, `data_maximum`, and the week variants.
  - `time_range {since, until}`: YYYY-MM-DD only, no Unix timestamps.
  - `time_ranges`: a list; it overrides `time_increment`.
  - `time_increment`: `all_days` (default), `monthly`, or an integer from 1 to 90. **Use `1` for one row per day.**
  - `breakdowns` and `action_breakdowns`: `action_breakdowns` defaults to `["action_type"]` and requires `actions` in `fields`.
  - `action_attribution_windows`, `action_report_time`, `use_account_attribution_setting` and `use_unified_attribution_setting`.
  - `filtering`: a list of `{field, operator, value}`, e.g. `ad.impressions GREATER_THAN 0`.
  - `sort`: at most one element.
  - `summary` and `default_summary`.
  - `limit`.
  - `product_id_limit`.
  - `export_format` (`csv`/`xls`), which makes the request async.
- Numbers come back as **numeric strings**. Money is in the ad account currency in major units, e.g. `"spend": "5339.5"`.
- `account_currency` and `attribution_setting` are fields you can request.
- Each row carries `date_start` and `date_stop`.

## A2. Metrics (field name, plain label, unit, how it aggregates)

**Count: 79 table rows covering about 125 distinct metric field names (plus action types in A3).** Fields marked † appear in Meta's live API spec (AdsInsights.json, Nov 2026) but are **missing from the v25 reference page**. Re-test each one with a live call. "List" means the field returns a `list<AdsActionStats>` keyed by `action_type`; see A3.

### Delivery and cost
| Field | Label | Unit | Agg |
|---|---|---|---|
| `impressions` | Impressions | count | SUM |
| `spend` | Amount spent (estimated, per Meta) | account currency | SUM |
| `social_spend` | Spend on impressions shown with social context | currency | SUM |
| `cpm` | Cost per 1,000 impressions | currency | RECALC: spend/impressions×1000 |
| `cpc` | Cost per click (all) | currency | RECALC: spend/clicks |
| `cpp` | Cost per 1,000 people reached (estimated) | currency | NON-ADD (depends on reach) |
| `cost_per_inline_link_click` | Cost per link click | currency | RECALC: spend/inline_link_clicks |
| `cost_per_inline_post_engagement` | Cost per post engagement | currency | RECALC |
| `cost_per_outbound_click` | Cost per outbound click (list) | currency | RECALC per action_type |
| `cost_per_action_type` | Cost per action, by action_type (list) | currency | RECALC: spend / matching `actions` value |
| `cost_per_result` | Cost per result (objective-based, `AdsInsightsResult`) | currency | RECALC (result definition can vary by ad set) |
| `cost_per_one_thousand_ad_impression` | Cost per 1,000 in-app ad impressions (list) | currency | RECALC |
| `account_currency` | Ad account currency | ISO code | N/A |
| `buying_type`, `objective`, `optimization_goal` | Buying type, objective, optimisation goal | enum | N/A |

### Reach and frequency
| Field | Label | Unit | Agg |
|---|---|---|---|
| `reach` | Reach: accounts that saw the ad at least once (estimated) | people | **NON-ADD** across days, ads, campaigns and breakdown rows. Query each range and level separately. |
| `frequency` | Average times each person saw the ad (estimated) | ratio | **NON-ADD**; = impressions/reach for the same scope |
| `unique_impressions` (on reference page; not in the spec) | Same idea as reach | people | NON-ADD. Not confirmed in the spec; prefer `reach`. |
| `full_view_impressions` / `full_view_reach` | Full views of the Page post / people with a full view | count / people | SUM / NON-ADD |
| `estimated_ad_recallers`† | Estimated ad recall lift (people) | people | NON-ADD |
| `estimated_ad_recall_rate`† | Estimated ad recall rate | % | NON-ADD |
| `cost_per_estimated_ad_recallers`† | Cost per ad recall lift person | currency | NON-ADD |

### Clicks and engagement
| Field | Label | Unit | Agg |
|---|---|---|---|
| `clicks` | Clicks (all) | count | SUM |
| `ctr` | CTR (all) | % | RECALC: clicks/impressions×100 |
| `inline_link_clicks` | Link clicks | count | SUM |
| `inline_link_click_ctr` | Link-click CTR | % | RECALC |
| `outbound_clicks` | Outbound clicks (list; action_type `outbound_click`) | count | SUM |
| `outbound_clicks_ctr` | Outbound CTR (list) | % | RECALC |
| `website_ctr` | Link-click CTR to website (list) | % | RECALC |
| `unique_clicks` | Unique clicks (all) (estimated) | people | NON-ADD |
| `unique_ctr`† | Unique CTR (all) | % | NON-ADD |
| `unique_inline_link_clicks`† | Unique link clicks | people | NON-ADD |
| `unique_inline_link_click_ctr`† / `unique_link_clicks_ctr`† | Unique link-click CTR | % | NON-ADD |
| `unique_outbound_clicks`† / `unique_outbound_clicks_ctr`† | Unique outbound clicks / CTR (list) | people / % | NON-ADD |
| `cost_per_unique_click` / `cost_per_unique_inline_link_click` / `cost_per_unique_outbound_click` | Cost per unique click / link click / outbound click (estimated) | currency | NON-ADD |
| `inline_post_engagement` | Post engagements | count | SUM |
| `instagram_profile_visits` † (added 29 Oct 2025, per changelog) | Instagram profile visits | count | SUM |
| `instagram_profile_follow`† | Instagram follows | count | SUM (not confirmed in the docs) |
| `call_to_action_clicks` (reference page only) | CTA button clicks | count | SUM |
| `website_clicks`, `deeplink_clicks`, `app_store_clicks` (reference page only) | Clicks to website, deep link, app store | count | SUM. `app_store_clicks` can't be used with breakdowns. |
| `landing_page_view_per_link_click` | Landing page views per link click | ratio | RECALC |
| `canvas_avg_view_time` / `canvas_avg_view_percent` | Instant Experience average view time / % | seconds / % | NON-ADD (no denominator returned) |
| `instant_experience_clicks_to_open` / `_to_start` / `instant_experience_outbound_clicks` | Instant Experience interactions | count | SUM |
| `quality_ranking`†, `engagement_rate_ranking`†, `conversion_rate_ranking`† | Ad relevance diagnostics | enum (e.g. above/below average) | N/A; ad level only; never aggregate |

### Video
All of these return lists. Read the entry with `action_type` = `video_view`.

| Field | Label | Unit | Agg |
|---|---|---|---|
| `video_play_actions` | Video plays (starts), one per impression, replays excluded; "in development" | count | SUM |
| `video_continuous_2_sec_watched_actions` | 2-second continuous video plays | count | SUM |
| `video_6_sec_watched_actions` | 6-second video plays | count | SUM |
| `video_15_sec_watched_actions`† | 15-second video plays | count | SUM |
| `video_30_sec_watched_actions` | 30-second video plays (or near full length if shorter) | count | SUM |
| `video_thruplay_watched_actions`† | ThruPlays (15s or complete) | count | SUM |
| `video_p25_watched_actions` … `video_p50_` `video_p75_` `video_p95_` `video_p100_watched_actions` | Plays to 25/50/75/95/100% | count | SUM. Not available with the `region` breakdown. |
| `video_avg_time_watched_actions` | Average video play time | seconds | Weighted average. The weight is not stated in the docs; the description is "per impression". Prefer summing `video_time_watched_actions` and dividing. |
| `video_time_watched_actions` (reference page only) | Total video time watched | seconds | SUM |
| `cost_per_thruplay` | Cost per ThruPlay ("in development") | currency | RECALC |
| `cost_per_2_sec_continuous_video_view`, `cost_per_6_sec_video_view`†, `cost_per_15_sec_video_view` | Cost per 2s / 6s / 15s view | currency | RECALC |
| `unique_video_continuous_2_sec_watched_actions`†, `unique_video_view_15_sec`† | Unique 2s / 15s viewers | people | NON-ADD |
| `video_play_curve_actions`, `video_play_retention_*_actions` | Retention curve (histogram) | % per second bucket | NON-ADD |

`video_*` fields cannot be requested with hourly breakdowns.

### Conversions, actions and values
| Field | Label | Unit | Agg |
|---|---|---|---|
| `actions` | All attributed actions by `action_type` (list) | count | SUM per action_type, but **only within one attribution window**. Do **not** sum across action_types: they are hierarchical. |
| `action_values` | Value of attributed conversions by action_type (list) | currency | SUM per action_type and window |
| `conversions` | Conversions (list; custom and standard conversion events) | count | SUM |
| `conversion_values` | Conversion values (list) | currency | SUM |
| `cost_per_conversion` | Cost per conversion (list) | currency | RECALC |
| `total_actions` (reference page only) | Top-level actions only | count | SUM. Differs from the sum of `actions`. |
| `results` / `objective_results` | Results for the objective (`AdsInsightsResult`) | count | SUM only where the result definition is the same |
| `result_rate` / `objective_result_rate` | Results ÷ impressions | % | RECALC |
| `purchase_roas` | Purchase ROAS (list; `omni_purchase`) | ratio | RECALC: purchase value/spend |
| `website_purchase_roas` | Website purchase ROAS (list) | ratio | RECALC |
| `mobile_app_purchase_roas` | App purchase ROAS (list) | ratio | RECALC |
| `purchase_per_landing_page_view`, `purchases_per_link_click`† | Purchase rates | ratio | RECALC |
| `subscribe_actions`/`subscribe_value`, `start_trial_actions`/`_value`, `submit_application_actions`/`_value`, `schedule_actions`/`_value`, `contact_actions`/`_value`, `donate_actions`/`_value`, `find_location_actions`/`_value`, `customize_product_actions`/`_value`, `recurring_subscription_payment_actions`, `cancel_subscription_actions` | Per-event conversion counts and values (lists, with `_total/_website/_mobile_app/_offline` action types) | count / currency | SUM |
| `cost_per_subscribe`, `cost_per_start_trial`, `cost_per_submit_application`, `cost_per_schedule`, `cost_per_contact`, `cost_per_donate`, `cost_per_find_location`, `cost_per_customize_product` | Cost per event (lists) | currency | RECALC |
| `unique_actions`†, `cost_per_unique_action_type`, `unique_conversions`†, `cost_per_unique_conversion` | Unique actions / cost | people / currency | NON-ADD. Many action types were removed on 30 Oct 2024, and since 12 Jan 2026 breakdowns of these fields keep only 13 months of history. |
| `attribution_setting` | Attribution setting used for the row | string | N/A |

### Lead
Leads are reported through `actions`, using these action types:
- `lead`: all off-site plus on-Facebook leads.
- `onsite_conversion.lead_grouped`: all on-Facebook leads.
- `leadgen_grouped`: Messenger plus Instant Forms.
- `offsite_conversion.fb_pixel_lead`: Pixel leads.

Cost per lead comes from `cost_per_action_type` with the same keys. Related fields:
- `conversion_leads`† and `cost_per_conversion_lead`† (conversion-leads optimisation): SUM and RECALC respectively.
- `conversion_lead_rate`†: RECALC.
- `qualifying_question_qualify_answer_rate`: NON-ADD.

### App (including SKAdNetwork)
- `actions` with these types:
  - `mobile_app_install` and `app_install`
  - `omni_app_install`
  - `app_custom_event.fb_mobile_purchase`, `…add_to_cart`, `…complete_registration`, etc.
  - `app_use`
- `mobile_app_purchase_roas`
- `ad_click_actions` and `ad_impression_actions` (in-app ad monetisation)
- `mmp_credited_install`† and `cost_per_mmp_credited_install`†
- `total_postbacks`† and `total_postbacks_detailed`† / `_v4`†: SKAN postbacks. Breakdowns: `app_id`, `skan_conversion_id`, `skan_campaign_id`, `is_conversion_id_modeled`, `postback_sequence_index`, `fidelity_type`, `hsid`, `coarse_conversion_value`, `redownload`, `skan_version`.
- Agg: counts SUM; ROAS and costs RECALC.

### Catalog and shopping
| Field | Label | Unit | Agg |
|---|---|---|---|
| `catalog_segment_actions` / `catalog_segment_value` | Actions / value for a catalog segment (lists) | count / currency | SUM |
| `catalog_segment_value_omni_purchase_roas` / `_website_` / `_mobile_` | Catalog segment ROAS | ratio | RECALC |
| `converted_product_quantity` / `converted_product_value` | Units / value of products purchased (by product_id) | count / currency | SUM |
| `converted_product_omni_purchase`, `converted_product_omni_purchase_values`, `converted_product_website_pixel_purchase(_value)`, `converted_product_app_custom_event_fb_mobile_purchase(_value)`, `converted_product_offline_purchase(_value)` | Product-level purchases by channel | count / currency | SUM |
| `converted_promoted_product_*` (same suffixes) | Purchases of the promoted product | count / currency | SUM |
| `product_views` | Product views | count (string) | SUM |
| `shops_assisted_purchases`, `shop_clicks`† | Shops metrics | count | SUM |

### Messaging (marketing messages)
- `marketing_messages_sent`†, `marketing_messages_delivered`, `marketing_messages_read`† and `marketing_messages_spend`†: SUM.
- `marketing_messages_*_rate`: RECALC.
- `messages_delivered` and `cost_per_message_delivered`: account/campaign reference only.

### Other diagnostics (not for aggregation)
`auction_bid`, `auction_competitiveness`, `auction_max_competitor_bid`, `deduping_ratio`, `creative_fatigue_*`, `creative_diversity_*`, `opportunity_score_l4`.

Source: https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/adgroup/insights (also `/ad-account/insights`, `/ad-campaign/insights`), https://github.com/facebook/facebook-business-sdk-codegen/blob/main/api_specs/specs/AdsInsights.json, https://developers.facebook.com/documentation/ads-commerce/marketing-api/out-of-cycle-changes/occ-2025

## A3. How `actions` / `action_values` (AdsActionStats) work

- `actions`, `action_values`, `cost_per_action_type`, `conversions` and the many `*_actions` fields return **arrays of AdsActionStats objects**. Each object has:
  - `action_type`, e.g. `link_click`, `landing_page_view`, `video_view`, `offsite_conversion.fb_pixel_purchase`, `omni_purchase`, `lead`, `mobile_app_install`, `onsite_conversion.messaging_conversation_started_7d`, `post_engagement`, `page_engagement`, `offsite_conversion.custom.<custom_conversion_id>`.
  - `value`: the default attribution window.
  - Optionally, one key per requested window: `1d_click`, `7d_click`, `28d_click`, `1d_view`, `1d_ev` (engaged view), `dda`, `inline` (on-ad), `incrementality`, `*_first_conversion` and `*_all_conversions` variants, and `*_sequenced`. These appear when `action_attribution_windows` is set.
  - Any requested action breakdown, such as `action_device`, `action_destination` or `action_target_id`.
- **Grouped and hierarchical types.** `omni_*` types are cross-channel deduplicated totals: `omni_purchase`, `omni_add_to_cart`, `omni_app_install`, and so on. `post_engagement` = `link_click` + `comment` + `like` + `post_reaction` + …, and `page_engagement` sits above that. Store each action_type as its own metric. **Never sum the array.** Pick the canonical type per concept, for example purchases = `omni_purchase` (or `offsite_conversion.fb_pixel_purchase` for web only).
- `actions` totals can differ from `total_actions`, which counts only top-level actions.
- Unknown types such as `offsite_conversion.fb_pixel_custom` and custom conversions arrive dynamically, so the metric library must allow open-ended keys.

Source: https://developers.facebook.com/docs/marketing-api/reference/ads-action-stats/ (v27.0), https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/breakdowns

## A4. Levels and breakdowns

**Levels:** `account`, `campaign`, `adset`, `ad`. Use `level=` on the account edge, or call the object's edge directly. Daily rows come from `time_increment=1`; time is a dimension, not a breakdown.

**Breakdowns you asked about**, all valid `breakdowns` enum values in v25+:
- `age`, `gender`, `country`, `region`
- `dma`: **withdrawn on 22 Jun 2026**. Use `comscore_market`, which needs feature `comscore`.
- `publisher_platform`, `platform_position`
- `impression_device`: cannot be used alone; must be paired with `publisher_platform`.
- `device_platform`
- `hourly_stats_aggregated_by_advertiser_time_zone`, `hourly_stats_aggregated_by_audience_time_zone`
- `product_id`

Others include `zip`, `frequency_value`, `user_segment_key`, `place_page_id`, the catalog `product_*_breakdown` fields, the Dynamic Creative asset breakdowns (`body_asset`, `image_asset`, `video_asset`, `title_asset`, `call_to_action_asset`, `link_url_asset`, `description_asset`, `ad_format_asset`), `mmm`, `pa_creator_ig_handle`, and the SKAN fields.

**Action breakdowns** (`action_breakdowns`): `action_type` (default), `action_device`, `action_destination`, `action_target_id`, `action_reaction`, `action_carousel_card_id`, `action_carousel_card_name`, `action_canvas_component_name`, `action_video_sound`, `action_video_type`, `conversion_destination`, `standard_event_content_type`, `signal_source_bucket`, `matched_persona_id`/`_name`, `is_business_ai_assisted`.

**Allowed combinations.** These are the only permutations Meta lists, "due to storage constraints". Those marked * can also be joined with `action_type`, `action_target_id` or `action_destination`.
- `age`* · `gender`* · `age, gender`*
- `country`* · `region`*
- `publisher_platform`* · `publisher_platform, platform_position`* · `publisher_platform, impression_device`* · `publisher_platform, platform_position, impression_device`*
- `action_device`* and its combinations with `impression_device`, `publisher_platform`, `platform_position` (all *)
- `product_id`*
- `hourly_stats_aggregated_by_advertiser_time_zone`* · `hourly_stats_aggregated_by_audience_time_zone`*
- `action_reaction` · `action_type, action_reaction`
- `app_id, skan_conversion_id`
- `action_carousel_card_id/name` alone, or with one of `impression_device`, `country`, `age`, `gender`, or `age, gender`
- `action_converted_product_id` and `action_type, action_converted_product_id` (Collaborative Ads only)

**Not combinable:**
- age/gender × country/region
- country × placement
- placement × age/gender
- hourly × anything except action_type
- `pa_creator_ig_handle` × anything
- `device_platform` and `dma`/`comscore_market` with other breakdowns: they are absent from the permutation table, so treat them as single-breakdown only. That is an inference from the table.

**Metric and breakdown restrictions:**
- Hourly breakdowns do not support `unique_*`, `reach` or `frequency`; they return 0. They also don't support any `video_*` field.
- `frequency_value` only works with `reach`.
- `video_p*_watched_actions` and `video_avg_time_watched_actions` don't work with `region`.
- Dynamic Creative asset breakdowns support only `impressions`, `clicks`, `spend`, `reach`, `actions` and `action_values`.
- Since April 2021, **off-Meta (pixel, app) conversions** are not returned with `region`, `dma` or the hourly breakdowns. With `action_device`, `action_destination`, `action_target_id`, `product_id` and the carousel/canvas breakdowns, web conversions come back without the breakdown value and mobile conversions are not returned.
- Do not request `app_store_clicks`, `newsfeed_*` or `relevance_score` with breakdowns.
- Breakdown values are estimates.
- `dma`/`comscore_market` sample reach.
- **Account enablement required** (since 6 Aug 2026): `impression_device` and any combination containing it, `hourly_stats_aggregated_by_audience_time_zone`, and `frequency_value`. Enable them with `POST /act_<id>/insights/feature-settings`. Data starts about 24 hours later and only going forward, though async jobs can return history.

Source: https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/breakdowns, https://developers.facebook.com/documentation/ads-commerce/marketing-api/out-of-cycle-changes/occ-2026

## A5. Data rules

- **Attribution:**
  - `action_attribution_windows` defaults to `default` = `["7d_click","1d_view"]` per the reference page. One section of the account reference says the opposite (`7d_view` + `1d_click`); treat that as a doc error.
  - Values: `1d_click`, `7d_click`, `28d_click`, `1d_view`, `1d_ev`, `dda`, `incrementality`, the `*_first_conversion` and `*_all_conversions` variants, the SKAN windows, `custom` and `*_sequenced`.
  - **`7d_view` and `28d_view` return no data since 12 Jan 2026.** 28-day click is still available.
  - Each ad set has its own `attribution_setting`, which you can request as a field.
- **Ads Manager parity (since 10 Jun 2025):**
  - The API ignores `use_unified_attribution_setting` and `action_report_time`. Values follow the ad-set-level attribution settings.
  - On-ad (inline) actions are folded into `1d_click`/`1d_view`.
  - Reporting time is "mixed": on-Meta actions are reported by impression time and off-Meta conversions by conversion time.
  - Action metrics are unavailable when aggregating across different attribution settings, unless you pass explicit windows.
- **iOS 14.5:** non-inline conversion metrics cannot be aggregated across iOS 14.5 and non-iOS 14.5 campaigns. Such queries return no data for them.
- **Time zone and currency:** data is reported in the **ad account's time zone**, and money is in the ad account currency (`account_currency`). Hourly data is available in advertiser or audience time zone.
- **History:**
  - `time_range` start cannot be more than **37 months** back (error 3018). `lifetime` was replaced by `maximum` (37 months).
  - **13 months** for: hourly breakdowns; all breakdowns of unique-count fields (from 12 Jan 2026); and `reach` with any breakdown in synchronous calls (from 10 Jun 2025). For the last case, use async jobs, which allow 10 per ad account per day; the header is `x-Fb-Ads-Insights-Reach-Throttle`.
  - **6 months** for `frequency_value`.
- **Unique metrics over ranges:** reach, frequency, cpp and `unique_*` are deduplicated over the queried range and grouping. Daily rows cannot be summed. Meta suggests querying unique metrics in separate calls because they are expensive.
- **Delayed conversions and restatement:** "Insights refresh every 15 minutes and do not change after 28 days of being reported". Metrics "may continue to update for a couple of days after an ad has completed". **Re-pull a rolling 28-day window.**
- **Estimated / in-development:** `spend`, `reach`, `frequency`, `cpp` and the unique metrics are estimated. `video_play_actions` and `cost_per_thruplay` are "in development".
- **Reporting limits:**
  - Data-per-call limits on rows and on summary data points return error 100 / subcode 1487534.
  - Sync timeouts: 100/1504018 and 2/1504038.
  - Async "report too large": -3/1504045.
  - Avoid account-level queries with high-cardinality breakdowns (`product_id`, `action_target_id`) over long ranges.
  - `mmm` breakdown is async-only.

Source: https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/best-practices, https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-account/insights, https://developers.facebook.com/blog/post/2025/10/16/ads-insights-api-metric-availability-updates/, https://developers.facebook.com/blog/post/2024/08/07/ads-insights-api-unique-metric-updates/, https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/error-codes

## A6. Access

- **Permissions:**
  - `ads_read`: "pull Ads report information for Ad accounts you own…"; no dependencies.
  - `ads_management`: read and manage; depends on `pages_read_engagement` and `pages_show_list`.
  - **Advanced Access** to `ads_read` and/or `ads_management` is needed to manage **other people's** ad accounts. Standard Access is enough for your own.
  - **Business Verification is required for all apps requesting Advanced Access.**
  - Request permissions in the OAuth dialog with `scope=ads_read`, or use System User tokens in Business Manager.
- **Marketing API Access Tier.** This is a renamed feature (changelog 4 May 2026): "Standard Access" became **Limited access** and "Advanced Access" became **Full access**.
  - Limited access is the default and is meant for development only. It allows 1 system user.
  - Full access is requested through App Review. It needs **500+ Marketing API calls in the last 15 days and an error rate under 15% over the last 500 calls**; that threshold was lowered from 1,500. The screen-recording requirement was removed. Full access allows 10 system users and full Business Manager APIs.
- **App Review limits:** 3 submissions in progress at once; 15 (developer) or 30 (business portfolio) per rolling 30 days. **Meta does not publish a review turnaround time.** Commonly reported times of a few days to a few weeks are unverified.
- **Rate limits:**
  - Insights load limits per app and per ad account, reported in the header `x-fb-ads-insights-throttle` (`app_id_util_pct`, `acc_id_util_pct`, `ads_api_access_tier`). Errors are code 4 with subcode 1504022 or 1504039.
  - **Business Use Case (BUC) limit `ads_insights`**, per ad account per hour: `(190000 for Full access, or 600 for dev tier) + 400 × active ads − 0.001 × user errors`.
  - `ads_management`: 100000 (Full) or 300 (dev), + 40 × active ads.
  - BUC headers: `X-Business-Use-Case` (`call_count`, `total_cputime`, `total_time`, `estimated_time_to_regain_access`). Error codes 80000/80003/80004/80014.
  - Ad-account score limit: max 60 (dev, 300 s block) or 9000 (Full, 60 s block). Reads cost 1 point and writes 3. Errors are 17/2446079 and 613/1487742.
- **Version lifecycle:** about 2 years per version; calls to an expired version get error 2635.

Source: https://developers.facebook.com/documentation/ads-commerce/marketing-api/get-started/authorization, https://developers.facebook.com/documentation/ads-commerce/marketing-api/overview/rate-limiting, https://developers.facebook.com/docs/permissions/, https://developers.facebook.com/docs/app-review, https://developers.facebook.com/documentation/ads-commerce/marketing-api/marketing-api-changelog

## A7. Pitfalls for an aggregator (Meta)

1. **Non-additive:** `reach`, `frequency`, `cpp`, all `unique_*`, the rankings, the `estimated_ad_recall*` fields and the retention curves. Store them per (object, exact date range, breakdown) query. Never roll daily rows up into weekly, monthly or campaign totals. Store numerators and denominators for every ratio, and recompute ratios.
2. **Action arrays are hierarchical and window-specific.** Fix the window set when you ingest. Since Jan 2026, `7d_view`/`28d_view` are empty; since Jun 2025, `inline` is folded in. Persist `attribution_setting`. Sum `actions` only within the same action_type and window.
3. **Restatement:** numbers change for up to 28 days. Reload a trailing 28-day window every day.
4. **Deprecations to handle:**
   - `7d_view`/`28d_view` windows (12 Jan 2026).
   - Unique action types inside `unique_actions`/`cost_per_unique_action_type` (30 Oct 2024).
   - `dma` changed to `comscore_market` (22 Jun 2026).
   - Breakdown history caps (13 and 6 months).
   - Reach with breakdowns older than 13 months is async-only.
   - `impression_device`, audience-time-zone hourly and `frequency_value` need account opt-in (6 Aug 2026).
   - `mmm` is async-only.
   - Advantage+ shopping/app campaign creation is deprecated (v24/v25; affects writes, not reporting).
   - The `use_unified_attribution_setting`/`action_report_time` parameters are ignored.
   - Doc drift: the reference page omits live fields such as `quality_ranking` and `unique_ctr`. Use the codegen spec as the field registry.
5. **Async for big pulls:**
   - `POST /{object}/insights` returns `report_run_id`; the id expires after 30 days.
   - Poll `async_status` until "Job Completed" and `async_percent_completion` = 100. Since v25, failures carry `error_code`/`error_subcode`.
   - Then `GET /{report_run_id}/insights`.
   - Async jobs can take up to 1 hour.
   - Use batch requests for many small sync calls. Split long ranges and big ad lists. Use `filtering` on `ad.impressions > 0` to skip empty objects.
6. **Breakdown estimates and off-Meta gaps:** region, hourly and product rows will not sum to totals for conversions. Keep the totals row from an unbroken query.
7. Paginate with cursors (`paging.cursors.after`); invalid cursors return error 2642.

---

# PART B: TIKTOK API FOR BUSINESS: REPORTING (v1.3)

## B1. How the API is shaped

- **Sync:** `GET /open_api/v1.3/report/integrated/get/`, with an `Access-Token` header. Parameters per the official SDK OpenAPI spec:
  - `advertiser_id` (or `advertiser_ids`, or `bc_id`)
  - `report_type` (required): `BASIC | AUDIENCE | CATALOG | PLAYABLE_MATERIAL | BC | TT_SHOP`
  - `service_type`: `AUCTION | RESERVATION`
  - `data_level`: `AUCTION_ADVERTISER | AUCTION_CAMPAIGN | AUCTION_ADGROUP | AUCTION_AD` (plus the `RESERVATION_*` equivalents; reservation reports are marked deprecated in the docs)
  - `dimensions` (array), `metrics` (array)
  - `start_date`, `end_date`, `query_lifetime`
  - `filtering`: `[{field_name, filter_type: IN|MATCH|GREATER_EQUAL|GREATER_THAN|LOWER_EQUAL|LOWER_THAN|BETWEEN|RANGE, filter_value}]`
  - `order_field`, `order_type` (`ASC|DESC`)
  - `page` (default 1), `page_size` (default 10, max 1000)
  - `enable_total_metrics`
  - `multi_adv_report_in_utc_time`
  - `query_mode` (`REGULAR|CHUNK`)
- **Async:**
  - `POST /open_api/v1.3/report/task/create/`: same query plus `output_format`, `file_name`, `enable_report_title_translation`.
  - `GET /report/task/check/`.
  - `POST /report/task/cancel/`.
  - Download goes through a link from the task (per [TT-doc]; I couldn't confirm how the link is returned).
- **Other report endpoints:** `/gmv_max/report/get/`, Smart+ material reports, and Video Insights reports.

Source: https://github.com/tiktok/tiktok-business-api-sdk/blob/main/yml_files/report_integrated_get.yml, https://github.com/tiktok/tiktok-business-api-sdk/blob/main/yml_files/report_task_create.yml, https://github.com/tiktok/tiktok-business-api-sdk/blob/main/java_sdk/docs/ReportingApi.md, https://business-api.tiktok.com/portal/docs/basic-reports/v1.3

## B2. Metrics (field name, plain label, unit, how it aggregates)

**Count: 67 table rows covering about 100 distinct metric field names.** Verification tags:
- **[TT-doc]**: the name appeared in an official TikTok docs excerpt.
- **[conn]**: the name is used against the live API by the Airbyte connector. It has not been seen in the TikTok docs by me.

I couldn't read the official "Basic report supported metrics" page. The official page groups metrics into attribute, core, interaction and conversion categories, and conversion splits into TikTok, website (page), app, offline, messaging and shop. **Metrics come back as strings in account currency/units.** "Currency metrics" need an ID dimension in the request [TT-doc].

### Delivery and cost
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `spend` | Total cost | account currency | SUM | TT-doc |
| `cash_spend` | Spend paid with cash | currency | SUM | conn |
| `voucher_spend` | Spend paid with vouchers/credits | currency | SUM | conn |
| `impressions` | Impressions (values under 5 shown as "<5") | count | SUM (treat "<5" as unknown/0) | TT-doc |
| `cpm` | Cost per 1,000 impressions | currency | RECALC | TT-doc |
| `cpc` | Cost per click (destination) | currency | RECALC: spend/clicks | TT-doc |
| `clicks` | Clicks (destination) | count | SUM | TT-doc (implied by CPC/CTR definitions) |
| `ctr` | Click-through rate (destination) | % | RECALC | TT-doc |

### Reach and frequency
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `reach` | Unique users who saw the ad at least once (estimated) | people | **NON-ADD** | TT-doc |
| `frequency` | Average times each user saw the ad | ratio | **NON-ADD** (= impressions/reach for the same scope) | TT-doc |
| `cost_per_1000_reached` | Cost per 1,000 people reached | currency | NON-ADD | TT-doc |

### Engagement and interaction
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `likes` | Paid likes | count | SUM | conn |
| `comments` | Paid comments | count | SUM | conn |
| `shares` | Paid shares | count | SUM | conn |
| `follows` | Paid follows | count | SUM | conn |
| `profile_visits` | Paid profile visits | count | SUM | conn |
| `profile_visits_rate` | Profile visit rate | % | RECALC | conn |
| `clicks_on_music_disc` | Clicks on the music disc | count | SUM | conn |
| `engagements` | Total engagements | count | SUM | conn |
| `cost_per_consideration`, `new_consideration_rate`, `new_consideration_size` (added 24 Apr 2026) | Consideration metrics | currency / % / people | RECALC / NON-ADD / NON-ADD (definitions not read) | TT-doc |

### Video
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `video_play_actions` | Video views (plays) | count | SUM | TT-doc |
| `video_watched_2s` | Plays of at least 2 s (per impression, replays excluded) | count | SUM | TT-doc |
| `video_watched_6s` | Plays of at least 6 s | count | SUM | conn |
| `video_views_p25` / `video_views_p50` / `video_views_p75` / `video_views_p100` | Views at 25/50/75/100% | count | SUM | conn |
| `average_video_play` | Average play time per video view | seconds | Weighted average by `video_play_actions` (my inference) | conn |
| `average_video_play_per_user` | Average play time per user | seconds | NON-ADD (per-user) | conn |
| `engaged_view` | 6-second focused views | count | SUM | conn |
| `engaged_view_15s` | 15-second focused views | count | SUM | conn |
| `paid_engaged_view`, `paid_engaged_view_15s`, `paid_engagement_engaged_view`, `paid_engagement_engaged_view_15s` | Paid focused-view variants | count | SUM | conn |

### Results and conversions (optimisation event)
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `result` | Results (by optimisation goal) | count | SUM only if the goal is the same | conn |
| `cost_per_result` | Cost per result | currency | RECALC | conn |
| `result_rate` | Result rate | % | RECALC | conn |
| `secondary_goal_result`, `cost_per_secondary_goal_result`, `secondary_goal_result_rate` | Secondary-goal results | count / currency / % | SUM / RECALC / RECALC | conn |
| `conversion` | Conversions (optimisation event) | count | SUM | conn |
| `cost_per_conversion` | Cost per conversion | currency | RECALC | TT-doc |
| `conversion_rate` | Conversion rate (click-based; **old logic**) | % | RECALC | conn |
| `conversion_rate_v2` | Conversion rate, impression-based (recommended replacement) | % | RECALC: conversions/impressions | TT-doc |
| `real_time_conversion`, `real_time_cost_per_conversion`, `real_time_conversion_rate` | Conversions counted at conversion time (not ad-time) | count / currency / % | SUM / RECALC / RECALC | conn |
| `real_time_result`, `real_time_cost_per_result`, `real_time_result_rate` | Real-time results | count / currency / % | SUM / RECALC / RECALC | conn |
| `engaged_view_through_conversions` | Engaged-view-through conversions | count | SUM | conn |

### Attribution splits
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `cta_conversion`, `vta_conversion` | Click-through / view-through conversions | count | SUM | conn |
| `cta_purchase`, `vta_purchase` | Click-through / view-through purchases | count | SUM | conn |
| `vta_complete_payment_roas` | View-through payment ROAS (added Oct 2024) | ratio | RECALC | TT-doc |

### Website (page) events
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `complete_payment` | Complete payment events | count | SUM | conn |
| `total_complete_payment_rate` | Payment completion rate | % | RECALC | conn |
| `value_per_complete_payment` | Average payment value | currency | RECALC | conn |
| `complete_payment_roas` | Payment ROAS | ratio | RECALC | TT-doc (named in the Split Test changelog; not seen in the basic metrics list) |
| `total_purchase_value` | Total purchase value | currency | SUM | conn |
| `total_pageview` | Page views | count | SUM | conn |
| `page_content_view_events` | View-content events | count | SUM | conn |
| `total_view_content` | Total view content | count | SUM | conn |
| `web_event_add_to_cart` | Add to cart (web) | count | SUM | conn |
| `on_web_order`, `total_on_web_order_value`, `cost_per_on_web_order`, `value_per_on_web_order`, `on_web_order_rate` | Web place-order events | count / currency / currency / currency / % | SUM / SUM / RECALC / RECALC / RECALC | conn |
| `onsite_on_web_cart`, `onsite_on_web_detail` | Add-to-cart / product-detail views on web via TikTok | count | SUM | conn |

### Lead
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `onsite_form` | Instant-form submissions (TikTok) | count | SUM | TT-doc |
| `cost_per_onsite_form` | Cost per form submission | currency | RECALC | TT-doc |
| `sales_lead`, `sales_lead_rate`, `cost_per_sales_lead` | Leads (app) | count / % / currency | SUM / RECALC / RECALC | conn |
| `cost_per_total_sales_lead`, `total_sales_lead_value` | Cost / value of total leads | currency | RECALC / SUM | conn |

### App
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `app_install` | App installs | count | SUM | conn |
| `cost_per_app_install` | Cost per install | currency | RECALC | conn |
| `real_time_app_install`, `real_time_app_install_cost` | Installs and cost by install time | count / currency | SUM / RECALC | conn |
| `registration`, `registration_rate`, `cost_per_registration` | Registrations | count / % / currency | SUM / RECALC / RECALC | conn |
| `purchase`, `purchase_rate`, `cost_per_purchase`, `total_purchase` | App purchases | count / % / currency / count | SUM / RECALC / RECALC / SUM | conn |
| `total_app_event_add_to_cart`, `cost_per_total_app_event_add_to_cart` | App add-to-cart | count / currency | SUM / RECALC | conn |
| `skan_result`, `skan_conversion_rate_v2`, `skan_click_time_conversion_rate_v2` | SKAdNetwork results / CVR (SKAN Dedicated Campaigns only) | count / % | SUM / RECALC / RECALC | TT-doc |

### Shop (TikTok Shop / onsite)
| Field | Label | Unit | Agg | Tag |
|---|---|---|---|---|
| `onsite_shopping` | Onsite purchases | count | SUM | conn |
| `total_onsite_shopping_value` | Onsite purchase value | currency | SUM | conn |

Note: GMV Max campaigns report through `/gmv_max/report/get/`, which TikTok marks "to-be-deprecated".

### Attribute "metrics" (labels, not numbers; Agg N/A)
`campaign_name`, `adgroup_name`, `ad_name`, `ad_text`, `placement_type`, `promotion_type`, `tt_app_id`, `tt_app_name`, `mobile_app_id`, `dpa_target_audience_type` [conn].

Source: https://business-api.tiktok.com/portal/docs/basic-reports-supported-metrics/v1.3, https://business-api.tiktok.com/portal/docs/basic-reports/v1.3, https://business-api.tiktok.com/portal/docs/whats-new/v1.3, https://business-api.tiktok.com/portal/docs/supported-metrics-in-video-insights-reports/v1.3, https://github.com/airbytehq/airbyte/blob/master/airbyte-integrations/connectors/source-tiktok-marketing/manifest.yaml (secondary)

## B3. Levels and dimensions (TikTok's "breakdowns")

- **Levels** (`data_level`): `AUCTION_ADVERTISER`, `AUCTION_CAMPAIGN`, `AUCTION_ADGROUP` ("ad group" = Meta's ad set), `AUCTION_AD`.
- **ID dimensions:** `advertiser_id`, `campaign_id`, `adgroup_id`, `ad_id` (newer docs also mention `ad_id_v2`).
- **Time dimensions:** `stat_time_day` and `stat_time_hour`.
- **Equivalents of Meta's breakdowns:**
  - age → `age` (audience report)
  - gender → `gender`
  - country → `country_code`
  - region → `province_id`
  - platform/device → `platform`, e.g. iOS/Android
  - placement → `placement` (TikTok, Pangle, etc.)
  - network/connection type → `ac`
  - language → `language`
  - interest → `interest_category`
  - DMA → **no confirmed equivalent**
  - hourly → `stat_time_hour`
  - product_id → CATALOG report dimensions; **field names unverified**
  - Also seen: `behavior_id`, `purchase_intention`; and in basic reports `ad_type`, `post_id`, `room_id`, `search_terms`, `minis_id`.
- **Which report type holds which:**
  - **BASIC:** IDs, time, `country_code` and a few others.
  - **AUDIENCE:** age, gender, province, platform, placement, ac, language and interest. Age and gender were also added as *filters* to sync basic reports in Nov 2023.
- **Combination rules** [TT-doc and inference]:
  - Group by at most one ID dimension (it must match `data_level`) plus at most one time dimension, plus the allowed audience dimension(s).
  - Official examples: `["campaign_id","stat_time_hour"]` and `["stat_time_hour","country_code"]`.
  - `province_id` can be grouped with one ID dimension (optional) and one time dimension (optional).
  - Combinations in production use (Airbyte): `[ID, stat_time_day, "gender","age"]`, `[ID, stat_time_day, "country_code"]`, `[ID, stat_time_day, "platform"]`, `[ad_id, stat_time_day, "province_id"]`, `[ID, stat_time_hour, "country_code"]`. So **age + gender can be combined**.
  - Whether age/gender can be combined with country or platform: **unverified** (I could not read TikTok's grouping table).
  - `query_lifetime=true` forbids `stat_time_day`, `stat_time_hour` and `country_code`.
  - A third-party connector reports TikTok can't return several audience breakdowns at once at campaign level.

Source: https://business-api.tiktok.com/portal/docs/basic-reports-supported-dimensions/v1.3, https://business-api.tiktok.com/portal/docs/audience-reports/v1.3, https://business-api.tiktok.com/portal/docs?id=1738864894606337

## B4. Data rules

- **Attribution** (Ads Manager help centre; set per ad group):
  - Web and offline-event campaigns default to **7-day click + 1-day view**.
  - App campaigns default to 7-day click + 7-day engaged-view + 1-day view (after the SAN transition).
  - Offline default: 28-day click + 1-day view.
  - Options: click 1/7/14/28 days and view off/1/7 days, per the Attribution Manager blog. Newer app (SAN) docs list click 1 or 7, engaged-view 1 or 7, and view off or 1.
  - Engaged view-through = at least 6 s watched (or the full video if shorter) before converting.
  - TikTok API docs say reports use a default **32-day attribution window**, and certain metrics switch to 180 days with the `minis_id` dimension. I couldn't see in full what "32-day" refers to, so verify it.
  - Split-out metrics: `cta_*` (click-through) and `vta_*` (view-through).
- **Time zone and currency:** start/end dates and calculations use the **ad account time zone** [TT-doc, BC reports]. `multi_adv_report_in_utc_time=true` returns multi-advertiser reports in UTC. Money is in the ad account currency, and currency metrics need an ID dimension.
- **Date-range limits:**
  - BASIC, AUDIENCE, playable and DSA reports allow at most **365 days per request without `stat_time_day`, and 30 days with `stat_time_day`**. BC reports allow 365 days either way.
  - Hourly range per request: 1 day for GMV Max. **Unverified for BASIC.**
  - **How far back history goes overall: unverified.** I could not find a retention statement.
- **Latency and restatement:**
  - Most metrics have about 30 minutes of latency.
  - "Offline data" (hour-level types; reach and frequency with any dimension; age, gender, platform, province, language, interest and ac dimensions) has about **16 hours** of latency, changed in 2025.
  - BC tax spend takes 48 hours.
  - Some attribution metrics lag up to 11 hours.
  - Reach is estimated, while other offline data is exact.
  - `real_time_*` metrics count by conversion time; the standard metrics are attributed back to ad time. Late conversions therefore keep restating recent days. Re-pull a trailing window at least as long as your attribution window. **The exact restatement period is unverified.**
- **Unique metrics:** `reach`, `frequency`, `cost_per_1000_reached` and `average_video_play_per_user` are deduplicated for the requested range and grouping. Daily rows can't be summed. Request totals with `enable_total_metrics=true`, use `query_lifetime`, or query at the exact range.
- **Small numbers:** impressions under 5 are shown as "<5" in dimension reports.

Source: https://ads.tiktok.com/help/article/about-the-attribution-window-on-tiktok-ads-manager, https://ads.tiktok.com/resources/help/article/about-engaged-view-through-attribution, https://ads.tiktok.com/business/en-US/blog/flexible-attribution-windows-campaign-measurement, https://business-api.tiktok.com/portal/docs?id=1738864894606337, https://business-api.tiktok.com/portal/docs/basic-reports/v1.3, https://business-api.tiktok.com/portal/docs/run-a-gmv-max-campaign-report/v1.3

## B5. Access

- **Developer account and app:**
  - Register on business-api.tiktok.com and create a developer app. Choose **permission scopes**: first-level scopes include Ad Account Management, Ads Management, **Reporting**, App Management and others. Scopes must match the app description.
  - Review "may take **2 to 3 business days**".
  - After approval, advertisers authorise the app through OAuth. Exchange the `auth_code` for a **long-term access token**. List authorised accounts with `/oauth2/advertiser/get/`.
- **Restricted scopes:**
  - TikTok Accounts scope needs an Accounts API Access Application Form (from 20 Mar 2026).
  - Business Messaging needs a US Data Security review, which takes 7–10 business days.
- **Rate limits:**
  - Four levels per developer app: Basic (default), Advanced, Premium, Ultimate. Each has QPS, QPM and QPD limits.
  - Throttling returns code **40100**.
  - Upgrades go one level at a time, by application.
  - `report/task/create`: 2 QPS / 60 QPM / 4,500 QPD at Basic. I inferred the level label from a garbled table.
  - GMV Max report: 8 QPS / 240 QPM / 80,000 QPD at Basic and 20 QPS at Premium.
  - **The limit for `report/integrated/get` is unverified.**
- **Async reports:** a third-party source says async reporting is allowlist-only. **Unverified** against current TikTok docs.
- **Sandbox accounts** exist for testing.

Source: https://business-api.tiktok.com/portal/docs/create-a-developer-app/v1.3, https://business-api.tiktok.com/portal/docs/permission-scope/v1.3, https://business-api.tiktok.com/portal/docs/get-authorized-ad-accounts/v1.3, https://business-api.tiktok.com/portal/docs/rate-limits/v1.3, https://business-api.tiktok.com/portal/docs/us-data-security-review/v1.3

## B6. Pitfalls for an aggregator (TikTok)

1. **Non-additive:** `reach`, `frequency`, `cost_per_1000_reached`, `average_video_play_per_user` and the consideration-size metrics. Store numerators and denominators. Recompute CPC, CPM, CTR, CVR and ROAS from them.
2. **Two conversion clocks:** standard (ad-time attributed) and `real_time_*` (conversion time) never match. Pick one per metric-library entry and label it.
3. **CVR logic changed in July 2023.** `conversion_rate` is click-based and the `*_v2` metrics are impression-based; TikTok recommends v2. Don't mix the two across history.
4. **Window limits force chunking:** 30 days per request for daily rows and a 1000-row page size. Paginate with `page`/`page_size` and `page_info`.
5. **16-hour latency** for reach, frequency and audience dimensions. Don't finalise "yesterday" audience rows until the next day.
6. **"<5" impression values** in dimension rows will break numeric parsing.
7. **Deprecated or to-be-deprecated:**
   - Reservation reports (deprecated).
   - GMV Max ads reports and legacy Smart+ reports (to be deprecated).
   - Old click-based CVR metrics (replaced by `_v2`).
   - No 2026 removals of basic-report metrics were found.
8. **Audience dimensions require `report_type=AUDIENCE`.** Not all metrics are supported per dimension; TikTok has a "supported metrics for a dimension" table, which I couldn't read.
9. **Async:** use `report/task/create` → `check` → download for large or long pulls, if your app is allowlisted.

---

## Things I could not verify

- **The whole TikTok portal was unreadable (HTTP 403).** Metric names tagged [conn] come from a production connector, not TikTok's docs. Also unverified:
  - the full TikTok dimension-combination matrix (only age+gender is shown working, by the connector);
  - `stat_time_hour` range limits for BASIC;
  - overall historical retention;
  - the `report/integrated/get` QPS;
  - whether async is allowlist-only;
  - CATALOG and product-level dimension names;
  - what the "32-day attribution window" means.
- **Meta:**
  - App Review turnaround time is not published.
  - Fields marked † exist in Meta's live spec but are missing from the v25 reference page; test each with a live call.
  - The account reference page contradicts itself on the `default` window. I used the main reference's `["7d_click","1d_view"]`.
  - It is not stated whether `device_platform` and `comscore_market` can be combined with other breakdowns.
