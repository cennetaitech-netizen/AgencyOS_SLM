# Reporting inventory: DV360, CM360, LinkedIn Ad Analytics, Amazon Ads (sponsored ads + DSP)

Researched 2026-12-09. Official docs only, read as raw Markdown where the site offers it, so field names are copied, not paraphrased.

## Versions used

| Platform | Reporting surface | Version documented here | Status (from the docs) |
|---|---|---|---|
| DV360 reporting | Bid Manager API (`doubleclickbidmanager.googleapis.com`) | **v2** (the only version; v1/v1.1 are sunset) | Current. Reference lists **280 filters** and **555 metrics**. |
| DV360 entities | Display & Video 360 API (`displayvideo.googleapis.com`) | **v4** (latest GA); **v5** in public beta since 2026-10-22 | No reporting metrics; use it for entity names and settings only. |
| CM360 | Campaign Manager 360 API (`dfareporting`) | **v5** | The deprecation table lists only v5 with no sunset date. |
| LinkedIn | Marketing API `/rest/adAnalytics` | `LinkedIn-Version` **202611** (latest); docs monikers li-lms-2026-01…11 | Monthly versions, each supported at least 1 year. 202601 sunsets 2027-01-15. |
| Amazon sponsored ads | Reporting **v3** (`POST /reporting/reports`) | v3 | **To be shut off after 2027-06-30.** The replacement is "Reporting API v1" (Ads API v1) plus Amazon Marketing Stream v2. |
| Amazon DSP | DSP reporting "v2" (`POST /accounts/{accountId}/dsp/reports`, `Accept: application/vnd.dspcreatereports.v3+json`) **and** the v3 `dspCampaign` etc. report types | both | Both are deprecated on 2027-06-30. Migrate to Reporting API v1. |

**Combining rules used in all tables**

- **sum**: additive across days, entities and any dimension.
- **ratio → recompute**: never average this. Store the numerator and denominator and recompute (formula given).
- **non-additive**: unique or deduplicated counts (reach) or averages of a distribution. Fetch them at the exact grain and date range you display.
- **currency**: additive only within one currency.

Formulas marked *(std)* are the standard industry definition, not a formula the API doc states.

---

# 1. Display & Video 360 (Bid Manager API v2 reports)

## 1.1 Metrics

Units: count, currency (advertiser, partner or USD variant), % or ratio, seconds. Most cost metrics exist in three currency variants with the same stem: `_ADVERTISER`, `_PARTNER`, `_USD`. Only the advertiser variant is listed below unless noted.

### Delivery & cost

| API name | Label (Report Builder name) | Unit | Combine |
|---|---|---|---|
| `METRIC_IMPRESSIONS` | Impressions | count | sum |
| `METRIC_BILLABLE_IMPRESSIONS` | Billable Impressions | count | sum |
| `METRIC_CLICKS` | Clicks | count | sum |
| `METRIC_CTR` | Click Rate (CTR) | % | ratio → clicks / impressions *(std)* |
| `METRIC_MEDIA_COST_ADVERTISER` (`_PARTNER`, `_USD`) | Media Cost (Advertiser Currency) | currency | sum |
| `METRIC_TOTAL_MEDIA_COST_ADVERTISER` (`_PARTNER`, `_USD`) | Total Media Cost (Advertiser Currency) | currency | sum |
| `METRIC_REVENUE_ADVERTISER` (`_PARTNER`, `_USD`) | Revenue (Advertiser Currency) | currency | sum |
| `METRIC_BILLABLE_COST_ADVERTISER` (`_PARTNER`, `_USD`) | Billable Cost (Advertiser Currency) | currency | sum |
| `METRIC_CLIENT_COST_ADVERTISER_CURRENCY` | Client Cost (Advertiser Currency) | currency | sum |
| `METRIC_DATA_COST_ADVERTISER` | Data Fees (Advertiser Currency) | currency | sum |
| `METRIC_PLATFORM_FEE_ADVERTISER` | Platform Fee (Advertiser Currency) | currency | sum |
| `METRIC_PLATFORM_FEE_RATE` | Platform Fee Rate | % | ratio, so recompute from fee and cost (exact base not stated) |
| `METRIC_PROFIT_ADVERTISER` | Profit (Advertiser Currency) | currency | sum |
| `METRIC_PROFIT_MARGIN` | Profit Margin | % | ratio → profit / revenue *(std)* |
| `METRIC_FEE2_ADVERTISER` | Third-Party Ad Server Fee (Advertiser Currency) | currency | sum |
| `METRIC_CPM_FEE1_ADVERTISER` | CPM Fee 1 (Advertiser Currency) | currency | sum |
| `METRIC_MEDIA_COST_ECPM_ADVERTISER` | Media Cost eCPM (Advertiser Currency) | currency per 1,000 imps | ratio → media cost / impressions × 1000 |
| `METRIC_MEDIA_COST_ECPC_ADVERTISER` | Media Cost eCPC (Advertiser Currency) | currency | ratio → media cost / clicks |
| `METRIC_REVENUE_ECPM_ADVERTISER` | Revenue eCPM (Advertiser Currency) | currency | ratio → revenue / impressions × 1000 |
| `METRIC_TOTAL_MEDIA_COST_ECPM_ADVERTISER` | Total Media Cost eCPM (Advertiser Currency) | currency | ratio |
| `METRIC_MEDIA_COST_VIEWABLE_ECPM_ADVERTISER` | Media Cost Viewable eCPM (Advertiser Currency) | currency | ratio → media cost / viewable imps × 1000 |

### Viewability & verification (Active View, invalid traffic)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `METRIC_ACTIVE_VIEW_ELIGIBLE_IMPRESSIONS` | Active View: Eligible Impressions | count | sum |
| `METRIC_ACTIVE_VIEW_MEASURABLE_IMPRESSIONS` | Active View: Measurable Impressions | count | sum |
| `METRIC_ACTIVE_VIEW_VIEWABLE_IMPRESSIONS` | Active View: Viewable Impressions | count | sum |
| `METRIC_ACTIVE_VIEW_PCT_MEASURABLE_IMPRESSIONS` | Active View: % Measurable Impressions | % | ratio → measurable / eligible *(std)* |
| `METRIC_ACTIVE_VIEW_PCT_VIEWABLE_IMPRESSIONS` | Active View: % Viewable Impressions | % | ratio → viewable / measurable *(std)* |
| `METRIC_ACTIVE_VIEW_VIEWABLE_FOR_TIME_THRESHOLD` | Active View: Impressions Visible 10 Seconds | count | sum |
| `METRIC_ACTIVE_VIEW_AUDIBLE_VISIBLE_ON_COMPLETE_IMPRESSIONS` | Active View: Impressions Audible and Visible at Completion | count | sum |
| `METRIC_ACTIVE_VIEW_PERCENT_AUDIBLE_VISIBLE_ON_COMPLETE` | Active View: % Audible and Visible at Completion | % | ratio (denominator not stated) |
| `METRIC_BEGIN_TO_RENDER_IMPRESSIONS` | Begin to Render Impressions | count | sum |
| `METRIC_TRACKED_ADS` | Tracked Ads | count | sum |
| `METRIC_INVALID_IMPRESSIONS` | Invalid Impressions | count | sum |
| `METRIC_INVALID_CLICKS` | Invalid Clicks | count | sum |
| `METRIC_GENERAL_INVALID_TRAFFIC_GIVT_IMPRESSIONS` | General Invalid Traffic (GIVT) Impressions | count | sum |
| `METRIC_GIVT_CLICKS` | General Invalid Traffic (GIVT) Clicks | count | sum |

### Video & audio (incl. YouTube "TrueView")

| API name | Label | Unit | Combine |
|---|---|---|---|
| `METRIC_RICH_MEDIA_VIDEO_PLAYS` | Starts (Video) | count | sum |
| `METRIC_RICH_MEDIA_VIDEO_FIRST_QUARTILE_COMPLETES` | First-Quartile Views (Video) | count | sum |
| `METRIC_RICH_MEDIA_VIDEO_MIDPOINTS` | Midpoint Views (Video) | count | sum |
| `METRIC_RICH_MEDIA_VIDEO_THIRD_QUARTILE_COMPLETES` | Third-Quartile Views (Video) | count | sum |
| `METRIC_RICH_MEDIA_VIDEO_COMPLETIONS` | Complete Views (Video) | count | sum |
| `METRIC_VIDEO_COMPLETION_RATE` | Completion Rate (Video) | % | ratio → completions / starts *(std)* |
| `METRIC_RICH_MEDIA_VIDEO_SKIPS` | Skips (Video) | count | sum |
| `METRIC_RICH_MEDIA_VIDEO_MUTES` | Audio Mutes (Video) | count | sum |
| `METRIC_MEDIA_COST_ECPCV_ADVERTISER` | Video Media Cost eCPCV (Advertiser Currency) | currency | ratio → media cost / completions |
| `METRIC_TRUEVIEW_VIEWS` | TrueView: Views | count | sum (YOUTUBE report type) |
| `METRIC_TRUEVIEW_VIEW_RATE` | TrueView: View Rate | % | ratio (views / impressions *(std)*) |
| `METRIC_TRUEVIEW_CPV_ADVERTISER` | Revenue eCPV (Advertiser Currency) | currency | ratio → revenue / views |
| `METRIC_STARTS_AUDIO` | Starts (Audio) | count | sum |
| `METRIC_COMPLETE_LISTENS_AUDIO` | Complete Listens (Audio) | count | sum |

### Conversions (Floodlight; post-click / post-view)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `METRIC_TOTAL_CONVERSIONS` | Total Conversions | count | sum (= post-click + post-view per DV360 Help) |
| `METRIC_LAST_CLICKS` | Post-Click Conversions | count | sum |
| `METRIC_LAST_IMPRESSIONS` | Post-View Conversions | count | sum |
| `METRIC_CM360_POST_CLICK_REVENUE` | CM360 Post-Click Revenue | currency | sum |
| `METRIC_CM360_POST_VIEW_REVENUE` | CM360 Post-View Revenue | currency | sum |
| `METRIC_CONVERSIONS_PER_MILLE` | Conversions per 1000 Impressions | ratio | ratio → conversions / impressions × 1000 |
| `METRIC_CLICK_TO_POST_CLICK_CONVERSION_RATE` | % Clicks Leading to Conversions | % | ratio → post-click conv / clicks *(std)* |
| `METRIC_IMPRESSIONS_TO_CONVERSION_RATE` | % Impressions Leading to Conversions | % | ratio |
| `METRIC_MEDIA_COST_ECPA_ADVERTISER` | Media Cost eCPA (Advertiser Currency) | currency | ratio → media cost / total conversions |
| `METRIC_MEDIA_COST_ECPAPC_ADVERTISER` | Media Cost eCPA (PC) (Advertiser Currency) | currency | ratio → cost / post-click conv |
| `METRIC_FLOODLIGHT_IMPRESSIONS` | Floodlight Impressions | count | sum |
| `METRIC_TRUEVIEW_CONVERSION_MANY_PER_VIEW` | Conversions (YouTube report) | count | sum |
| `METRIC_TRUEVIEW_TOTAL_CONVERSION_VALUES_ADVERTISER` | Total Conversion Value (Advertiser Currency) | currency | sum |
| `METRIC_TRUEVIEW_VIEW_THROUGH_CONVERSION` | View through Conversion | count | sum |

### Reach & frequency (REACH / UNIQUE_REACH_AUDIENCE report types)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `METRIC_UNIQUE_REACH_IMPRESSION_REACH` | Unique Reach: Impression Reach | people | **non-additive** |
| `METRIC_UNIQUE_REACH_CLICK_REACH` | Unique Reach: Click Reach | people | non-additive |
| `METRIC_UNIQUE_REACH_TOTAL_REACH` | Unique Reach: Total Reach | people | non-additive |
| `METRIC_UNIQUE_REACH_VIEWABLE_IMPRESSION_REACH` | Unique Reach: Viewable Impression Reach | people | non-additive |
| `METRIC_UNIQUE_REACH_AVERAGE_IMPRESSION_FREQUENCY` | Unique Reach: Average Impression Frequency | imps per person | non-additive (impressions / reach at the same grain) |
| `METRIC_UNIQUE_REACH_INCREMENTAL_IMPRESSION_REACH` | Unique Reach: Incremental Impression Reach | people | non-additive |
| `METRIC_AVERAGE_IMPRESSION_FREQUENCY_PER_USER` | Average Impression Frequency per User | ratio | non-additive |
| `METRIC_COOKIE_REACH_IMPRESSION_REACH` | Cookie Reach: Impression Reach | cookies | non-additive |

### Engagement

| API name | Label | Unit | Combine |
|---|---|---|---|
| `METRIC_ENGAGEMENTS` | Engagements | count | sum |
| `METRIC_ENGAGEMENT_RATE` | Engagement Rate | % | ratio (denominator not stated) |
| `METRIC_INTERACTIVE_IMPRESSIONS` | Interactive Impressions | count | sum |
| `METRIC_AVERAGE_INTERACTION_TIME` | Average Interaction Time | seconds | weighted average. The weight isn't documented; prefer `METRIC_TOTAL_INTERACTION_TIME` (sum). |
| `METRIC_TRUEVIEW_ENGAGEMENTS` | Engagements (YouTube) | count | sum |
| `METRIC_TRUEVIEW_EARNED_VIEWS` | Earned Views | count | sum |

That is 77 DV360 metrics. Full list: 555 `METRIC_*` values.

Source: https://developers.google.com/bid-manager/reference/rest/v2/filters-metrics ; DV360 Help metrics table https://support.google.com/displayvideo/table/3187025

## 1.2 Levels, dimensions and filters

Bid Manager uses `FILTER_*` values both as `groupBys` (dimensions) and as `filters`. The query body is `params: { type, groupBys[], filters[{type,value}], metrics[], options }`.

| Level / dimension | Filter value(s) |
|---|---|
| Partner | `FILTER_PARTNER` (ID), `FILTER_PARTNER_NAME`, `FILTER_PARTNER_CURRENCY` |
| Advertiser | `FILTER_ADVERTISER` (ID), `FILTER_ADVERTISER_NAME`, `FILTER_ADVERTISER_CURRENCY`, `FILTER_ADVERTISER_TIMEZONE` |
| Campaign | `FILTER_MEDIA_PLAN` (= "Campaign ID"), `FILTER_MEDIA_PLAN_NAME` (= "Campaign"). The API name says "media plan" but this is the campaign. |
| Insertion order | `FILTER_INSERTION_ORDER` (ID), `FILTER_INSERTION_ORDER_NAME`, `FILTER_INSERTION_ORDER_STATUS`, `FILTER_INSERTION_ORDER_GOAL_TYPE` |
| Line item | `FILTER_LINE_ITEM` (ID), `FILTER_LINE_ITEM_NAME`, `FILTER_LINE_ITEM_TYPE`, `FILTER_LINE_ITEM_STATUS`, `FILTER_LINE_ITEM_BUDGET` |
| YouTube ad group / ad | `FILTER_TRUEVIEW_AD_GROUP_ID`, `FILTER_TRUEVIEW_AD_GROUP`, `FILTER_TRUEVIEW_AD_GROUP_AD_ID`, `FILTER_TRUEVIEW_AD` |
| Creative | `FILTER_CREATIVE_ID`, `FILTER_CREATIVE`, `FILTER_CREATIVE_SIZE`, `FILTER_CREATIVE_TYPE`, `FILTER_CREATIVE_SOURCE` |
| Site / app / domain | `FILTER_APP_URL`, `FILTER_SITE_ID` ("App/URL ID"), `FILTER_DOMAIN`, `FILTER_SUBDOMAIN` |
| Exchange / inventory | `FILTER_EXCHANGE_ID`, `FILTER_EXCHANGE`, `FILTER_INVENTORY_SOURCE_ID`, `FILTER_INVENTORY_SOURCE_NAME`, `FILTER_INVENTORY_SOURCE_TYPE`, `FILTER_INVENTORY_FORMAT`, `FILTER_PUBLIC_INVENTORY` |
| Device / tech | `FILTER_DEVICE_TYPE`, `FILTER_DEVICE_MAKE`, `FILTER_DEVICE_MODEL`, `FILTER_OS`, `FILTER_BROWSER`, `FILTER_CARRIER_NAME`, `FILTER_PLATFORM` |
| Geo | `FILTER_COUNTRY`, `FILTER_REGION`/`_NAME`, `FILTER_CITY`/`_NAME`, `FILTER_DMA`/`_NAME`, `FILTER_ZIP_POSTAL_CODE` |
| Audience / demo | `FILTER_AUDIENCE_LIST`, `FILTER_AUDIENCE_LIST_TYPE`, `FILTER_AGE`, `FILTER_GENDER`. YouTube variants: `FILTER_TRUEVIEW_AGE`, `FILTER_TRUEVIEW_GENDER`, `FILTER_TRUEVIEW_AUDIENCE_SEGMENT` |
| Time | `FILTER_DATE`, `FILTER_WEEK`, `FILTER_MONTH`, `FILTER_YEAR`, `FILTER_TIME_OF_DAY` |
| Conversion | `FILTER_FLOODLIGHT_ACTIVITY_ID`, `FILTER_FLOODLIGHT_ACTIVITY`, `FILTER_ATTRIBUTION_MODEL`, `FILTER_CONVERSION_DELAY` |
| Cross-product | `FILTER_CM360_PLACEMENT_ID` |

**Combination rules**

- `params.type` (a `ReportType`) decides which filters and metrics are allowed. Values: `STANDARD`, `INVENTORY_AVAILABILITY`, `FLOODLIGHT`, `YOUTUBE`, `GRP`, `YOUTUBE_PROGRAMMATIC_GUARANTEED`, `REACH`, `UNIQUE_REACH_AUDIENCE`. `AUDIENCE_COMPOSITION`, `FULL_PATH` and `PATH_ATTRIBUTION` are deprecated.
- `FILTER_TRUEVIEW_*` and `METRIC_TRUEVIEW_*` belong to `YOUTUBE`, `METRIC_UNIQUE_REACH_*` to `REACH` / `UNIQUE_REACH_AUDIENCE`, and `METRIC_GRP*` to `GRP`.
- Incompatible combinations return HTTP 400. Google's advice is to build the report in the DV360 UI first, then `queries.get` it to copy the JSON.
- `options.includeOnlyTargetedUserLists` needs `FILTER_INSERTION_ORDER` or `FILTER_LINE_ITEM`.
- `FILTER_UNIQUE_REACH_SAMPLE_SIZE_ID`: since 2025-02-04, lower-confidence reach data is included by default (value `0`). Set `1` for high-confidence only.
- Recent deprecations: `FILTER_DFP_ORDER_ID`, `FILTER_YOUTUBE_PROGRAMMATIC_GUARANTEED_INSERTION_ORDER` and `..._PARTNER` (2025-09-22). Many `FILTER_TRUEVIEW_IAR_*` filters and `METRIC_POTENTIAL_VIEWS` (2025-03-01).

Sources: https://developers.google.com/bid-manager/reference/rest/v2/Parameters ; https://developers.google.com/bid-manager/guides/general/best-practices ; https://developers.google.com/bid-manager/release-notes

## 1.3 Data rules

- **Time zone.** `dataRange` "will be defined by the time zone as used by the advertiser." Schedules default to `nextRunTimezoneCode = America/New_York`. The Help Center says DV360 instant and offline reports can be switched to UTC; the Inventory Availability report is always UTC.
- **Currency.** Every money metric comes in advertiser-currency, partner-currency and USD variants. Pick one deliberately; advertiser currency matches the client invoice.
- **History.** Most data is kept 24 months, YouTube & partners line items included.
  - Reach / Unique Reach: 24 months kept, but at most 93 days of cumulative data per report.
  - Audience performance (standard template): 98 days.
  - Keyword data: 60 days.
  - Inventory Availability: 30 days.
  - With the hour dimension: 31 days only.
  - Preset ranges go up to `LAST_365_DAYS` and `ALL_TIME`; `CUSTOM_DATES` takes `customStartDate`/`customEndDate`.
- **Freshness.**
  - Impressions and clicks update every 3–4 hours.
  - Conversions update roughly every 6 hours; cross-environment conversions every 24 hours.
  - Entity renames take 24 hours to show.
  - **DV360 can restate data for up to 31 days**, re-evaluating clicks, impressions and conversions for validity.
- **Attribution.**
  - Floodlight post-click and post-view windows are set per Floodlight activity and can be overridden per line item.
  - Global lookback windows live in CM360. When CM360 is used, the shorter of the CM360 and DV360 windows applies.
  - "Total Conversions" is the sum of post-click and post-view conversions.
  - Window counting: 0 = 24 h, 1 = 48 h, and so on.
- **Latency.** Reports are asynchronous: `queries.run` returns a report, then poll `queries.reports.get` until `metadata.status.state` is `DONE` or `FAILED`. Other states are `QUEUED` and `RUNNING`.
  - Google: run time is unpredictable, "from seconds to hours". Poll with backoff starting at 5 s and doubling (5, 10, 20, 40, 80 s…).
  - Output is a CSV at the pre-authorised `metadata.googleCloudStoragePath`. Format enum includes CSV; XLSX was not verified.
  - Scheduled reports "are guaranteed not to execute until the previous day's data has completed processing". Ad hoc runs may hit incomplete data.

Sources: https://developers.google.com/bid-manager/reference/rest/v2/queries ; https://developers.google.com/bid-manager/reference/rest/v2/queries.reports ; https://support.google.com/displayvideo/answer/6110224 ; https://support.google.com/campaignmanager/answer/6172804 ; https://support.google.com/displayvideo/answer/2997485 ; https://support.google.com/displayvideo/answer/6023705

## 1.4 Access

- **Enablement.** Enable "DoubleClick Bid Manager API" in a Google Cloud project, using OAuth 2.0 only.
  - **Scope:** `https://www.googleapis.com/auth/doubleclickbidmanager` (read/write; no read-only scope).
  - The app **must pass Google OAuth verification** to use this scope ("unverified app" warning until it does). Google publishes no SLA for review time.
- **DV360 API (entities).** Scope `https://www.googleapis.com/auth/display-video`; `.../display-video-user-management` covers service-account user management.
- **Seat / partner requirements.**
  - The authenticating Google account must be a **DV360 user with access to the relevant partner or advertiser**: Read only, Standard or Admin role.
  - An organisation needs a DV360 contract.
  - Service accounts are supported. The preferred pattern is to create a DV360 user for the service-account email; domain-wide delegation also works.
- **Ownership.** Queries and their reports are accessible through the API **only by the user who created them**. UI sharing does not grant API access, so use one service identity per client.
- **Bid Manager quotas.**
  - 2,000 requests per project per day; can be raised via a form.
  - 4 QPS per project (240 queries per minute per user). Daily quota resets at midnight PST.
  - Product-wide per-user quotas also apply to ad hoc report runs per day, active scheduled reports and concurrent reports. No numbers are published.
- **DV360 API quotas.**
  - 1,500 requests per minute per project; 700 writes per minute.
  - 300 requests per minute per advertiser per project; 150 writes.
  - These **cannot be increased**.

Sources: https://developers.google.com/bid-manager/how-tos/authorizing ; https://developers.google.com/bid-manager/quotas ; https://developers.google.com/display-video/api/guides/how-tos/authorizing ; https://developers.google.com/display-video/api/limits ; https://developers.google.com/display-video/api/guides/how-tos/service-account ; https://developers.google.com/display-video/api/release-notes

## 1.5 Pitfalls for an aggregator

1. **Query ownership.** A report built by a human in the UI cannot be fetched by your service account. Create queries with the connector's own identity.
2. **Restatement.** Data changes for 31 days. Re-pull a trailing window of at least 31 days daily, or at least weekly. Previous-month numbers should be treated as final only after the restatement window passes.
3. **Currency trap.** Store `currency_code` with every money column, and choose advertiser currency explicitly. Mixing `_PARTNER` and `_ADVERTISER` across clients corrupts totals.
4. **Reach is not additive.** Never sum `METRIC_UNIQUE_REACH_*` across days, line items or IOs. Reach reports also cap at 93 days of cumulative data.
5. **"Campaign" naming.** The campaign is `FILTER_MEDIA_PLAN`, while `FILTER_CAMPAIGN_DAILY_FREQUENCY` refers to *insertion order* frequency. Map these carefully.
6. **Report-type silos.** YouTube metrics need `type = YOUTUBE`, and reach metrics need `REACH`. One "everything" query isn't possible, so plan several queries per advertiser.
7. **Placeholder values.** Expect them in dimension columns, and expect summary/total rows at the bottom of the CSV that must be skipped. Totals rows were not verified in docs; check the first real file.
8. **Quota.** Combine advertisers into one query: filter on several `FILTER_ADVERTISER` values, group by advertiser, then split rows. Google recommends this explicitly.
9. **Hourly data** is kept only 31 days. Store it yourself if you need it longer.

---

# 2. Campaign Manager 360 (CM360 API v5, `reports` resource)

## 2.1 Metrics

API names are camelCase strings in `criteria.metricNames`. Type is as printed in the v5 reference. **The reference prints `impressions`, `clicks` and all `uniqueReach*` metrics as `string`.** Parse them as numbers.

### Delivery & cost

| API name | Label | Unit | Combine |
|---|---|---|---|
| `impressions` | Impressions | count | sum |
| `clicks` | Clicks | count | sum |
| `clickRate` | Click Rate | % | ratio → clicks / impressions |
| `mediaCost` | Media Cost | currency (account) | sum |
| `plannedMediaCost` | Planned Media Cost | currency | sum (planned, not actual) |
| `effectiveCpm` | Effective CPM | currency | ratio → mediaCost / impressions × 1000 |
| `costPerClick` | Cost Per Click | currency | ratio → mediaCost / clicks |
| `dv360Cost` | DV360 Cost (Account Currency) | currency | sum |
| `dv360CostUsd` | DV360 Cost USD | USD | sum |
| `bookedImpressions` | Booked Impressions | count | sum (planned) |
| `cm360TechFeeTotalFee` | CM360 Tech Fee: Total Fee | currency | sum |
| `billableEventsCm3` | CM360 Billable Events | count | sum |
| `paidSocialImpressions` / `paidSocialClicks` / `paidSocialCost` | Paid Social … | count / currency | sum |

### Viewability & verification

| API name | Label | Unit | Combine |
|---|---|---|---|
| `activeViewEligibleImpressions` | Active View: Eligible Impressions | count | sum |
| `activeViewMeasurableImpressions` | Active View: Measurable Impressions | count | sum |
| `activeViewViewableImpressions` | Active View: Viewable Impressions | count | sum |
| `activeViewNotViewableImpressions` | Active View: Not Viewable Impressions | count | sum |
| `activeViewPercentageMeasurableImpressions` | Active View: % Measurable Impressions | % | ratio → measurable / eligible *(std)* |
| `activeViewPercentageViewableImpressions` | Active View: % Viewable Impressions | % | ratio → viewable / measurable *(std)* |
| `activeViewImpressionsVisible10Seconds` | Active View: Impressions Visible 10 Seconds | count | sum |
| `activeViewAverageViewableTimeSecond` | Active View: Average Viewable Time (Seconds) | seconds | weighted avg (weight not stated; viewable imps likely) |
| `beginToRenderImpressions` | Begin to Render Impressions | count | sum |
| `invalidImpressions` | Invalid Impressions | count | sum |
| `invalidClicks` | Invalid Clicks | count | sum |
| `generalInvalidTrafficImpressions` | General Invalid Traffic (GIVT) Impressions | count | sum |
| `percentInvalidImpressions` | % Invalid Impressions | % | ratio |
| `verificationBlockedImpressions` | Blocked Impressions | count | sum |
| `verificationClassifiedImpressions` | Classified Impressions | count | sum |

### Video (rich media / VAST tracking)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `richMediaVideoPlays` | Video Plays | count | sum |
| `richMediaVideoViews` | Video Views | count | sum |
| `richMediaVideoFirstQuartileCompletes` | Video First Quartile Completions | count | sum |
| `richMediaVideoMidpoints` | Video Midpoints | count | sum |
| `richMediaVideoThirdQuartileCompletes` | Video Third Quartile Completions | count | sum |
| `richMediaVideoCompletions` | Video Completions | count | sum |
| `richMediaVideoViewRate` | Video View Rate | % | ratio |
| `richMediaVideoSkips` | Video Skips | count | sum |
| `richMediaVideoMutes` | Video Mutes | count | sum |
| `richMediaVideoFullScreens` | Video Full-Screen | count | sum |
| `richMediaAverageVideoViewTime` | Video Average View Time | seconds | weighted avg (weight not stated) |

### Conversions (Floodlight; click-through / view-through)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `totalConversions` | Total Conversions | count (double) | sum |
| `totalConversionsRevenue` | Total Revenue | currency | sum |
| `activityClickThroughConversions` | Click-through Conversions | count | sum |
| `activityViewThroughConversions` | View-through Conversions | count | sum |
| `activityClickThroughRevenue` | Click-through Revenue | currency | sum |
| `activityViewThroughRevenue` | View-through Revenue | currency | sum |
| `costPerActivity` | Cost Per Activity | currency | ratio → mediaCost / conversions |
| `costPerRevenue` | Cost Per Revenue | ratio | ratio → mediaCost / revenue |
| `activityPerClick` | Activity Per Click | ratio | ratio |
| `activityPerThousandImpressions` | Activity Per Thousand Impressions | ratio | ratio |
| `revenuePerClick` | Revenue Per Click | currency | ratio |
| `revenuePerThousandImpressions` | Revenue Per Thousand Impressions | currency | ratio |
| `cartDataUnitsSold` | Units Sold | count | sum |
| `cartDataUnitsSoldRevenue` | Cart Revenue | currency | sum |
| `floodlightImpressions` | Floodlight Impressions | count | sum (FLOODLIGHT report) |
| `floodlightVariableMetric1`…`48` | Custom Floodlight Variable N | number | sum (meaning set by advertiser) |

Conversions are `double` because attribution can split credit fractionally.

### Reach & frequency (REACH report type)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `uniqueReachImpressionReach` | Unique Reach: Impression Reach | people | **non-additive** |
| `uniqueReachClickReach` | Unique Reach: Click Reach | people | non-additive |
| `uniqueReachTotalReach` | Unique Reach: Total Reach | people | non-additive |
| `uniqueReachViewableImpressionReach` | Unique Reach: Viewable Impression Reach | people | non-additive |
| `uniqueReachAverageImpressionFrequency` | Unique Reach: Average Impression Frequency | ratio | non-additive |
| `uniqueReachIncrementalImpressionReach` | Unique Reach: Incremental Impression Reach | people | non-additive |
| `uniqueReachExclusiveImpressionReach` | Unique Reach: Exclusive Impression Reach | people | non-additive |
| `uniqueReachDuplicateImpressionReach` | Unique Reach: Duplicate Impression Reach | people | non-additive |

### Engagement (rich media)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `richMediaImpressions` | Rich Media Impressions | count | sum |
| `richMediaInteractions` | Total Interactions | count | sum |
| `richMediaInteractionRate` | Interaction Rate | % | ratio |
| `richMediaEngagements` | Rich Media Engagements | count | sum |
| `richMediaAverageInteractionTime` | Average Interaction Time | seconds | weighted avg; prefer `richMediaInteractionTime` (sum) |
| `richMediaAverageDisplayTime` | Average Display Time | seconds | weighted avg |

That is about 80 CM360 metrics. The v5 reference has roughly 255 standard-report metrics, 235 reach-report metrics and separate Floodlight, path-to-conversion and cross-media sections.

Source: https://developers.google.com/doubleclick-advertisers/v5/dimensions

## 2.2 Levels and dimensions

CM360 hierarchy: Account → Subaccount → Advertiser → Campaign → Placement (on a Site) → Ad → Creative.

| Level | Dimension API names |
|---|---|
| Advertiser | `advertiser`, `advertiserId`, `advertiserGroup` |
| Campaign | `campaign`, `campaignId`, `campaignStartDate`, `campaignEndDate` |
| Site (publisher) | `site`, `siteId`, `siteDirectory`, `siteKeyname` |
| Placement | `placement`, `placementId`, `placementSize`, `placementCostStructure`, `placementRate`, `placementStrategy`, `packageRoadblock`, `packageRoadblockId` |
| Ad | `ad`, `adId`, `adType`, `adStatus` |
| Creative | `creative`, `creativeId`, `creativeType`, `creativeSize`, `creativeGroup1` |
| DV360 linkage | `dv360Partner(Id)`, `dv360Advertiser(Id)`, `dv360Campaign(Id)`, `dv360InsertionOrder(Id)`, `dv360LineItem(Id)`, `dv360Creative(Id)`, `dv360Site(Id)` |
| App / domain | `app`, `appId`, `domain` |
| Device / tech | `platformType`, `browserPlatform`, `operatingSystem`, `mobileCarrier`, `connectionType`, `environment` |
| Geo | `country`, `state`, `city`, `dmaRegion`, `zipCode` |
| Audience | `audienceTargeted` |
| Time | `date`, `week`, `month`, `hour` |
| Conversion | `activity`, `activityId`, `activityGroup`, `floodlightConfigId` |
| Paid search (SA360 linkage) | `paidSearchCampaign`, `paidSearchAdGroup`, `paidSearchKeyword`, … |

**Combination rules**

- Each report `type` has its own criteria object and allowed field set: `STANDARD` (`criteria`), `REACH` (`reachCriteria`), `PATH_TO_CONVERSION`, `FLOODLIGHT`, `CROSS_MEDIA_REACH`.
- `reports.compatibleFields.query` returns the fields that are still compatible given those already selected. Use it before creating a report.
- The Help Center notes some dimensions are incompatible with some date ranges; for example, the hour dimension is limited to 31 days.
- v5 removed `reports.patch`, `crossDimensionReachCriteria` and `enableAllDimensionCombinations`.

Sources: https://developers.google.com/doubleclick-advertisers/v5/dimensions ; https://developers.google.com/doubleclick-advertisers/rest/v5/reports ; https://developers.google.com/doubleclick-advertisers/rest/v5/reports.compatibleFields/query ; https://developers.google.com/doubleclick-advertisers/rel_notes

## 2.3 Data rules

- **Time zone.**
  - The report time zone is **set at the account level** and applies to reporting and Data Transfer. It defines what a "day" is, is set by the rep at account creation, and is separate from the trafficking time zone.
  - The UTC toggle in reports applies only to DV360, not CM360.
  - `schedule.timezone` controls only when a scheduled report runs.
- **Currency.** Account currency (for example the field label "DV360 Cost (Account Currency)"). The source of currency per account was not verified in the API docs.
- **History.**
  - Most data, Reach/Unique Reach included, is kept **24 months**; the relative range `LAST_24_MONTHS` exists.
  - Floodlight, Path to Conversion and Attribution Modeling Tool: **60 days**.
  - Keyword data: 31 days.
  - Reach reports: at most 93 days of cumulative data.
  - Hour dimension: 31 days.
- **Freshness.** Impressions and clicks update every 3–4 hours; conversions about every 6 hours; cross-environment conversions every 24 hours. **CM360 keeps adding data for 30 days.** The older methodology page says data is "finalized after 8 days"; the two pages conflict, so assume 30.
- **Attribution.**
  - Floodlight conversion windows are configured separately for clicks and impressions. The **default is 30 days and the maximum is 90 days.**
  - Campaign and placement overrides cannot exceed the advertiser value.
  - Conversions are labelled click-through, view-through or unattributed (`activityClickThroughConversions` / `activityViewThroughConversions`).
- **Latency.** Asynchronous.
  - `reports.run` returns a `File`. Poll it until `status` is `REPORT_AVAILABLE`; other values are `PROCESSING`, `QUEUED`, `FAILED` and `CANCELLED`.
  - Download from `urls.apiUrl`. Default format is CSV, with automatic fallback to CSV if the file is too big for the chosen format.
  - No run-time SLA is documented.

Sources: https://support.google.com/campaignmanager/answer/6110224 ; https://support.google.com/campaignmanager/answer/2835264 ; https://support.google.com/campaignmanager/answer/6172804 ; https://support.google.com/campaignmanager/answer/2823351 ; https://support.google.com/campaignmanager/answer/6343606 ; https://developers.google.com/doubleclick-advertisers/rest/v5/DateRange ; https://developers.google.com/doubleclick-advertisers/rest/v5/files

## 2.4 Access

- **Enablement.** Enable "Campaign Manager 360 API" in a Google Cloud project, using OAuth 2.0.
  - Scopes: `https://www.googleapis.com/auth/dfareporting` (reporting), `.../dfatrafficking` (entities) and `.../ddmconversions` (offline conversions).
- **Account requirements.**
  - You need a CM360 account **enabled for API access**. Most accounts are enabled by default; otherwise ask the rep or support.
  - You also need a **user profile** with access to that account. All calls are scoped to `/userprofiles/{profileId}`, and the profile's UI permissions control what the API can do.
  - Service accounts are supported: add the service-account email as a CM360 user profile.
- **Quotas.**
  - 50,000 requests per project per day (can be raised).
  - 1 QPS per project by default, which the console shows as 60 per minute per user. It can be raised to at most 600 per minute (10 QPS).
  - Report Builder has additional **per-account and per-profile** limits: reports per day and active scheduled reports. The numbers vary by account and are not published; errors come back as `403 quotaExceeded`.
- **Versioning.** Usually three supported versions exist at once, each deprecated about 7 months before sunset. A sunset version returns 403, then 404.

Sources: https://developers.google.com/doubleclick-advertisers/getting_started ; https://developers.google.com/doubleclick-advertisers/authorizing ; https://developers.google.com/doubleclick-advertisers/quotas ; https://developers.google.com/doubleclick-advertisers/deprecation ; https://developers.google.com/doubleclick-advertisers/service_accounts

## 2.5 Pitfalls for an aggregator

1. **CM360 vs DV360 double counting.** CM360 is the ad server; DV360 (and other DSPs) buy the media. Impressions and clicks for the same ad appear in both. Pick one source of truth per metric family (usually CM360 for delivery and conversions, the DSP for cost), and use `dv360LineItemId` or the placement mapping to join.
2. **30-day restatement**, and 60-day retention for Floodlight/P2C. Pull Floodlight data at least monthly or you lose it.
3. **String-typed numerics** (`impressions`, `clicks`, `uniqueReach*`) and placeholder values like "(not set)" / "(unknown)" in numeric dimensions. Coerce defensively.
4. **Fractional conversions** (double). Don't store them as integers.
5. **Account-level time zone.** Different CM360 accounts can sit in different time zones. Store the TZ with each row before mixing them with UTC-based platforms such as LinkedIn.
6. **Per-profile report quotas.** Spread report creation across profiles or consolidate reports; scheduled reports are cheaper than ad hoc ones.
7. `mediaCost` is only what was entered or trafficked in CM360 (placement rate). It is not necessarily actual billed cost.

---

# 3. LinkedIn Marketing API — Ad Analytics (`/rest/adAnalytics`), version 202611

## 3.1 Metrics

Request at most **20 metrics** via `fields=`; without it you get only `impressions` and `clicks`. Types are from the schema page.

### Delivery & cost

| API name | Label | Unit | Combine |
|---|---|---|---|
| `impressions` | Impressions | count | sum |
| `clicks` | Clicks (chargeable clicks, by objective) | count | sum |
| `landingPageClicks` | Landing page clicks | count | sum |
| `companyPageClicks` | Company page clicks | count | sum |
| `costInLocalCurrency` | Spend (account currency) | currency (BigDecimal, returned as string) | sum |
| `costInUsd` | Spend (USD) | USD | sum |
| `headlineImpressions` | Conversation ad headline impressions | count | sum |
| `headlineClicks` | Conversation ad headline clicks | count | sum |
| `sends` | Sponsored Messaging sends | count | sum |
| `opens` | Sponsored Messaging opens | count | sum |
| `cardImpressions` | Carousel card impressions | count | sum (non-demographic pivots only) |
| `cardClicks` | Carousel card clicks | count | sum (non-demographic pivots only) |
| `averageDwellTime` | Average dwell time | seconds | weighted average; weight not documented, so treat as non-additive |
| CTR / CPC / CPM | *(not API fields)* | | compute: clicks / impressions; cost / clicks; cost / impressions × 1000 |

### Viewability / verification

The schema documents no viewability or IVT metrics. `averageDwellTime` measures the time more than 50% of the pixels are in view, which is the closest equivalent.

### Video & events

| API name | Label | Unit | Combine |
|---|---|---|---|
| `videoStarts` | Video starts | count | sum |
| `videoViews` | Video views (≥2 s continuous, 50% in view, or CTA click) | count | sum |
| `videoFirstQuartileCompletions` | Video 25% | count | sum |
| `videoMidpointCompletions` | Video 50% | count | sum |
| `videoThirdQuartileCompletions` | Video 75% | count | sum |
| `videoCompletions` | Video completions (97–100%) | count | sum |
| `videoWatchTime` | Total watch time | milliseconds | sum (up to 48 h delay) |
| `averageVideoWatchTime` | Average watch time | milliseconds | non-additive; recompute (denominator not documented) |
| `fullScreenPlays` | Full-screen plays | count | sum |
| `eventViews` | Live event views | count | sum |
| `eventWatchTime` | Live event watch time | ms | sum |
| `costPerEventView` | Cost per event view | currency | ratio |
| `documentCompletions` | Document ad completions | count | sum |

### Conversions & leads (post-click / post-view)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `externalWebsiteConversions` | Conversions (click + view) | count | sum |
| `externalWebsitePostClickConversions` | Post-click conversions | count | sum |
| `externalWebsitePostViewConversions` | Post-view conversions | count | sum |
| `conversionValueInLocalCurrency` | Conversion value | currency | sum (non-demographic pivots only) |
| `oneClickLeads` | Lead Gen Form leads | count | sum |
| `oneClickLeadFormOpens` | Lead form opens | count | sum |
| `qualifiedLeads` | Qualified leads (advertiser-shared) | count | sum |
| `costPerQualifiedLead` | Cost per qualified lead | currency | ratio → costInLocalCurrency / qualifiedLeads |
| `validWorkEmailLeads` | Leads with a valid work email | count | sum |
| `leadGenerationMailContactInfoShares` | Sponsored Messaging contact shares | count | sum |
| `jobApplications` / `postClickJobApplications` / `postViewJobApplications` | Job applications | count (BigDecimal) | sum |
| `registrations` / `postClickRegistrations` / `postViewRegistrations` | Event registrations | count (BigDecimal) | sum |
| `appointmentsScheduled` | Appointments booked (202605+) | count | sum |
| `talentLeads` | Talent leads | count | sum |
| `revenueAttributionMetrics.revenueWonInUsd` | CRM revenue won | USD | sum (business-level attribution; `attributedRevenueMetrics` finder only) |
| `revenueAttributionMetrics.returnOnAdSpend` | CRM ROAS | ratio | ratio → revenueWonInUsd / costInUsd |
| `revenueAttributionMetrics.closedWonOpportunities` | Closed-won opps | count | sum |

### Reach & frequency

| API name | Label | Unit | Combine |
|---|---|---|---|
| `approximateMemberReach` | Reach (approx. unique members) | members | **non-additive**; only for ranges of 92 days or less; non-demographic pivots only |
| `audiencePenetration` | Audience penetration | ratio | non-additive; null if range is over 92 days; needs an ACCOUNT, CAMPAIGN_GROUP or CAMPAIGN pivot |
| Frequency | *(not an API field)* | | impressions / approximateMemberReach at the same grain |

### Engagement (social)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `totalEngagements` | Total engagements | count | sum |
| `reactions` | Reactions | count | sum |
| `likes` | Likes | count | sum |
| `comments` | Comments | count | sum |
| `shares` | Shares | count | sum |
| `follows` | Follows | count | sum |
| `otherEngagements` | Other engagements | count | sum |
| `actionClicks` | Sponsored Messaging CTA clicks | count | sum |
| `adUnitClicks` | Sponsored Messaging side ad clicks | count | sum |
| `textUrlClicks` | Sponsored Messaging in-body link clicks | count | sum |
| `subscriptionClicks` | Newsletter subscribe clicks | count | sum |
| `downloadClicks` | Download clicks | count | sum |
| `memberFollows`, `memberProfileClicks` | Thought Leader Ad follows / profile clicks (202610+) | count | sum |
| `viralImpressions`, `viralClicks`, `viralTotalEngagements`, `viralExternalWebsiteConversions`, `viralVideoViews`, … | "Viral" (organic re-share) counterparts | count | sum. **Not included in the paid metrics**: viral impressions are counted separately. |

That is about 75 LinkedIn metrics listed. The schema documents about 110 metric fields plus the 8 revenue-attribution sub-fields.

Source: https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/ads-reporting-schema?view=li-lms-2026-11

## 3.2 Pivots (levels and dimensions)

**Finders**

| Finder | Pivots allowed | Notes |
|---|---|---|
| `q=analytics` | one `pivot` | |
| `q=statistics` | up to three `pivots` | |
| `q=attributedRevenueMetrics` | up to 3 | ACCOUNT, CAMPAIGN_GROUP and CAMPAIGN only |

**Pivot values**

- **Structure:** `ACCOUNT`, `CAMPAIGN_GROUP`, `CAMPAIGN`, `CREATIVE`, `SHARE`, `COMPANY` (the advertiser's company), `CONVERSION`, `SERVING_LOCATION`, `PLACEMENT_NAME`, `IMPRESSION_DEVICE_TYPE`, `CARD_INDEX`, `CONVERSATION_NODE`, `CONVERSATION_NODE_OPTION_INDEX`, `EVENT_STAGE`, `OBJECTIVE_TYPE` (statistics finder only).
- **Professional demographics** (`analytics` finder; one pivot): `MEMBER_COMPANY`, `MEMBER_COMPANY_SIZE`, `MEMBER_INDUSTRY`, `MEMBER_SENIORITY`, `MEMBER_JOB_TITLE`, `MEMBER_JOB_FUNCTION`, `MEMBER_COUNTRY_V2`, `MEMBER_REGION_V2`, `MEMBER_COUNTY`, `MEMBER_DESIGNATED_MARKET_AREA` (202609+; requires the Nielsen "DMA®" notice).
- **Time:** `timeGranularity` is `ALL`, `DAILY`, `MONTHLY` or `YEARLY`.
- **Facets (filters):** `accounts`, `campaignGroups`, `campaigns`, `shares`, `companies`, plus `campaignType`. At least one facet is required.

**What can't be combined**

- `MEMBER_*` pivots don't support `conversionValueInLocalCurrency`, `cardImpressions`, `cardClicks`, `viralCardImpressions`, `viralCardClicks` or `approximateMemberReach`.
- `MEMBER_*` pivots also return only the top 100 values per creative per day, drop values with fewer than 3 events, and don't support carousel metrics.
- The statistics finder's pivot list does **not** include `MEMBER_*` values, so demographic breakdowns are one pivot at a time.
- `IMPRESSION_DEVICE_TYPE` has no reach or conversion metrics.
- `approximateMemberReach` and `audiencePenetration` require a range of 92 days or less.
- Revenue attribution needs `dateRange` between 30 and 366 days and data from the last year only. `opportunityAmountInUsd` and `openOpportunities` appear only when `dateRange.end` is today (UTC).
- `MEMBER_COMPANY` can return companies that weren't targeted (job changes, audience expansion and similar).

Sources: https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/ads-reporting?view=li-lms-2026-11 ; https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/ads-reporting-schema?view=li-lms-2026-11

## 3.3 Data rules

- **Time zone.** `dateRange` is **UTC**, with inclusive start and end dates. It is not the account's time zone.
- **Currency.** `costInLocalCurrency` is in the ad account's currency; `costInUsd` is also available. Demographic-pivot cost is not adjusted for over-delivery.
- **History.**
  - Performance pivots: **10 years**. Professional-demographic pivots: **2 years**.
  - Daily granularity is kept about 6 months. With `timeGranularity=ALL`, dates older than that are rounded to month boundaries.
  - Older dates return `DATE_TOO_EARLY`.
- **Freshness.** Performance metrics are near real-time. Demographic pivots lag 24–48 hours, and `videoWatchTime`/`averageVideoWatchTime` up to 48 hours. CRM revenue data appears up to 72 hours after the CRM is connected.
- **Approximation.** Demographic metrics are privacy-approximated, so daily rows may not sum to the period total and campaign rows may not sum to the account. LinkedIn advises querying the full period at the highest level instead of summing.
- **Attribution.**
  - Conversion rules have `postClickAttributionWindowSize` (default **30**) and `viewThroughAttributionWindowSize` (default **7**); allowed values are 1, 7 or 30 days.
  - `attributionType` defaults to `LAST_TOUCH_BY_CAMPAIGN` (counted once per campaign), as opposed to `LAST_TOUCH_BY_CONVERSION`.
- **Latency.** Synchronous GET, with **no pagination** and at most **15,000 elements** per response. Long URLs return 414, so use query tunnelling.

Sources: https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/ads-reporting?view=li-lms-2026-11 ; https://learn.microsoft.com/en-us/linkedin/marketing/integrations/ads-reporting/conversion-tracking?view=li-lms-2026-11

## 3.4 Access

- **Application.**
  - Create a LinkedIn Page and a developer app, then apply for the **Advertising API** product under the app's Products tab.
  - The old name "Marketing Developer Platform" is not used in the current docs; the product is now "Advertising API".
  - Access to Matched Audiences, Audience Insights and Media Planning requires Advertising API access first.
- **Tiers.**
  - **Development** (everyone starts here): unlimited **read** for ad accounts the member administers, edits on up to 5 ad accounts, and 1 test account.
  - **Standard**: unlimited edits. Request it through a Developer Support ticket with a demo video.
  - For a reporting-only aggregator, Development tier read access may be enough. That is an inference from the tier table; confirm with LinkedIn.
- **Scopes** (3-legged OAuth): `r_ads_reporting` (reporting), `r_ads` (read ad accounts), `rw_ads`, `r_organization_admin`.
  - The member must hold an ad account role. `VIEWER` is enough to read.
- **Approval time.** Restricted APIs have "no fixed timeline". The docs give no figure for Advertising API approval.
- **Rate limits.**
  - Application and per-member daily limits reset at **midnight UTC**. Standard limits are **not published**; see them in the Developer Portal → Analytics after one call.
  - Ad Analytics has its own data cap: **45 million metric values per 5 minutes**, calculated as metrics × rows. Exceeding it returns 429.
- **Versioning.** The `LinkedIn-Version: YYYYMM` header is mandatory (a missing or sunset version is an error), and `X-Restli-Protocol-Version: 2.0.0` is required. Upgrade at least yearly.

Sources: https://learn.microsoft.com/en-us/linkedin/marketing/increasing-access ; https://learn.microsoft.com/en-us/linkedin/marketing/quick-start ; https://learn.microsoft.com/en-us/linkedin/shared/api-guide/concepts/rate-limits ; https://learn.microsoft.com/en-us/linkedin/marketing/versioning

## 3.5 Pitfalls for an aggregator

1. **UTC days.** LinkedIn days won't line up with DV360, CM360 or Amazon days, which are advertiser or account time zone. Label the TZ per source; don't silently mix.
2. **Approximate demographics.** Never build "campaign total" by summing `MEMBER_*` rows. Store demographic breakdowns as a separate fact with an "approximate" flag.
3. **The 20-metric cap and the 45M-values-per-5-min throttle.** Split field sets into several calls per grain and join on `pivotValues` + `dateRange`. Request only what you need.
4. **No pagination, 15k element cap.** Chunk by date range or campaign list.
5. **URNs, not names.** `pivotValues` hold URNs such as `urn:li:sponsoredCampaign:…`. Resolve them through the entity APIs and cache the names.
6. **Reach.** `approximateMemberReach` only exists for ranges of 92 days or less and for non-demographic pivots. It is non-additive.
7. **Paid vs viral.** "Viral" metrics are organic amplification and are not included in paid `impressions`. Decide whether your library exposes them.
8. **Cost comes as strings** (BigDecimal serialised as `"19.91833"`). Parse with decimal precision.
9. **Monthly versions.** Pin a version and budget an upgrade at least every 12 months.

---

# 4. Amazon Ads API — sponsored ads (Reporting v3) and Amazon DSP

**Important timeline.**

- Reporting **v3**, DSP reporting (`/accounts/{id}/dsp/reports`), sponsored-ads v2 reporting and Marketing Stream v1 are all marked "**to be shut off after June 30, 2027**".
- New builds should target **Reporting API v1** (Ads API v1; `metric.*`/`dimension.value` naming, cross-product and cross-account) or **Amazon Marketing Stream v2** (S3/Parquet push, every 15 min).
- The field names below are the **v3 / DSP** names verified in docs. The v1 names differ.

## 4.1 Metrics

### Delivery & cost (sponsored ads v3)

| API name | Label | Unit | Combine | Ad products |
|---|---|---|---|---|
| `impressions` | Impressions | count | sum | SP, SB, SD, ST, DSP |
| `clicks` | Clicks | count | sum | all |
| `cost` | Cost ("Total cost of ad clicks") | currency | sum | SP, SB, SD, ST |
| `spend` | Spend (same definition as `cost`) | currency | sum. Don't load both. | SP |
| `costPerClick` | CPC | currency | ratio → cost / clicks | SP |
| `clickThroughRate` | CTR | ratio | ratio → clicks / impressions | SP, ST, DSP |
| `costPerThousandImpressions` | CPM | currency | ratio | ST |
| `topOfSearchImpressionShare` | Top-of-search impression share | % | **non-additive** | SP, SB |
| `campaignBudgetAmount` | Campaign budget | currency | attribute, not a metric | all SA |
| `campaignBudgetCurrencyCode` | Currency | code | attribute | all SA |

### Viewability / IVT

| API name | Label | Unit | Combine | Products |
|---|---|---|---|---|
| `viewableImpressions` | Viewable impressions (MRC) | count | sum | SB, DSP |
| `impressionsViews` | Viewable impressions (MRC) | count | sum | SD |
| `measurableImpressions` | Measurable impressions | count | sum | DSP |
| `measurableRate` | Measurable / total impressions | % | ratio | DSP |
| `viewabilityRate` | Viewability rate | % | ratio, but **definitions conflict** (see pitfalls) | SB, SD, DSP |
| `viewClickThroughRate` | Clicks / views | % | ratio | SB, SD |
| `grossImpressions` | Gross impressions (incl. invalid) | count | sum | SP/SB/SD GrossandInvalids reports, DSP |
| `invalidImpressions` | Invalid impressions | count | sum | same |
| `invalidImpressionRate` | Invalid impression rate | % | ratio | DSP |

### Video

| API name | Label | Unit | Combine | Products |
|---|---|---|---|---|
| `video5SecondViews` | 5-second views | count | sum | SB, SP video |
| `video5SecondViewRate` | 5-second view rate | % | ratio | SB |
| `videoFirstQuartileViews` / `videoMidpointViews` / `videoThirdQuartileViews` / `videoCompleteViews` | Video 25/50/75/100% | count | sum | SB, SD, ST |
| `videoUnmutes` | Unmutes | count | sum | SB, SD |
| `videoAdStart` / `videoAdComplete` / `videoAdCompletionRate` | DSP video start / complete / rate | count / % | sum / ratio | DSP (v3) |
| `videoStart` / `videoComplete` / `videoCompletionRate` | DSP video (DSP v2 reporting names) | count / % | sum / ratio | DSP v2 |

### Conversions & retail (the attribution window is in the name for SP)

| API name | Label | Unit | Combine | Products |
|---|---|---|---|---|
| `purchases1d` / `purchases7d` / `purchases14d` / `purchases30d` | Orders within N days of click | count | sum (within one window) | SP |
| `purchasesSameSku1d`…`30d` | Orders of the advertised SKU | count | sum | SP |
| `sales1d` / `sales7d` / `sales14d` / `sales30d` | Sales within N days of click | currency | sum | SP |
| `attributedSalesSameSku1d`…`30d` | Same-SKU sales | currency | sum | SP |
| `salesOtherSku7d` | Other-SKU (halo) sales | currency | sum | SP |
| `unitsSoldClicks1d`…`30d` | Units within N days of click | count | sum | SP |
| `unitsSoldSameSku1d`…`30d` | Same-SKU units | count | sum | SP |
| `acosClicks7d` / `acosClicks14d` | ACOS | ratio | ratio → cost / sales (same window) | SP (targeting, search-term, advertised-product) |
| `roasClicks7d` / `roasClicks14d` | ROAS | ratio | ratio → sales / cost | same |
| `kindleEditionNormalizedPagesRead14d` | KENP read | count | sum | SP, SB |
| `purchases`, `purchasesClicks`, `purchasesViews` | Orders (14 d click+view / click / view) | count | sum | SB, SD, ST, DSP |
| `sales`, `salesClicks`, `salesViews` | Sales (14 d) | currency | sum | SB, SD, ST, DSP |
| `unitsSold`, `unitsSoldClicks` | Units (14 d) | count | sum | SB, SD, ST, DSP |
| `newToBrandPurchases`, `newToBrandSales`, `newToBrandUnitsSold` | New-to-brand orders / sales / units (1-year NTB lookback, 14-d attribution) | count / currency | sum | SB, SD, ST, DSP |
| `newToBrandPurchasesPercentage` | % orders new-to-brand | % | ratio | SB, DSP |
| `detailPageViews`, `detailPageViewsClicks` | Detail page views (14 d) | count | sum | SB, SD, ST, DSP |
| `addToCart`, `addToCartRate`, `eCPAddToCart` | Add to cart / rate / cost per | count / % / currency | sum / ratio / ratio | SB, SD, DSP |
| `brandedSearches` | Branded searches (14 d) | count | sum | SB, SD, ST |
| `brandStorePageView` | Brand Store page views | count | sum | SB |
| `roas` | ROAS | ratio | ratio → sales / cost | ST, DSP |
| `longTermSales` | Long-term sales | currency | definition not in the columns page | SB, SD, ST, DSP |

### Amazon DSP specifics (v3 `dspCampaign` names; DSP v2 names in brackets)

| API name | Label | Unit | Combine |
|---|---|---|---|
| `totalCost` | Total cost, excluding 3P fees paid by the agency | currency | sum |
| `supplyCost` | Media supply cost | currency | sum |
| `totalFee`, `agencyFee`, `amazonDSPAudienceFee`, `amazonDSPConsoleFee`, `3PFees` | Fees | currency | sum |
| `eCPM`, `eCPC` | eCPM / eCPC | currency | ratio → totalCost / imps × 1000; totalCost / clicks |
| `clicks` [`clickThroughs`], `clickThroughRate` [`CTR`] | Clicks / CTR | count / % | sum / ratio |
| `totalPurchases` [`totalPurchases14d`] | All brand purchases (promoted + halo) | count | sum |
| `totalSales` [`totalSales14d`] | All brand sales | currency | sum |
| `totalROAS` [`totalROAS14d`] | Total sales / total cost | ratio | ratio |
| `purchases` [`purchases14d`], `sales` [`sales14d`] | Promoted-product purchases / sales | count / currency | sum |
| `newToBrandROAS` [`newToBrandROAS14d`] | NTB ROAS | ratio | ratio |
| `detailPageViews` [`dpv14d`] | Detail page views | count | sum |
| `offAmazonPurchases` [`offAmazonPurchases14d`], `combinedPurchases` | Off-Amazon purchases / on+off | count | sum |
| `reach` | Unique users ("daily or over the last 6 months", depending on DAILY or SUMMARY) | users | **non-additive** |
| `householdReach` | Unique households | households | non-additive |
| `frequencyAverage`, `impressionFrequencyAverage` | Average frequency | ratio | non-additive |

That is over 100 Amazon metric names listed, counting the window variants. The v3 columns page documents **740** column entries, and the DSP v2 metrics page **548**.

Sources: https://advertising.amazon.com/API/docs/en-us/guides/reporting/v3/columns ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/v3/report-types/campaign ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/dsp/metrics. These are JS-rendered; the same content was read as Markdown from the docs CDN that the portal's llms.txt points to (`d3a0d0y2hgofx6.cloudfront.net/en-us/...`).

## 4.2 Levels and dimensions

**Sponsored ads v3.** Pick a `reportTypeId` + `groupBy` + `columns`, filtered at the groupBy level.

| Report type | `reportTypeId` | `groupBy` options | Notes |
|---|---|---|---|
| Campaign | `spCampaigns` / `sbCampaigns` / `sdCampaigns` / `stCampaigns` / `dspCampaign` | SP: `campaign`, `adGroup`, `campaignPlacement`; SB: `campaign`; SD: `campaign`, `matchedTarget`; ST: `campaign`, `adGroup`; DSP: `campaign`, `ad`, `creative`, `flight` | Filters such as `campaignStatus` work only with a single groupBy. |
| Ad group, Ad | `sbAdGroups`, `sdAdGroups`, `sbAds` | | |
| Targeting / keyword | `spTargeting`, `sbTargeting`, `sdTargeting`, `stTargeting` | | `keyword`, `keywordId`, `matchType`, `targeting` |
| Search term | `spSearchTerm`, `sbSearchTerm` | | API includes only terms with at least 1 click (the console shows all) |
| Advertised product | `spAdvertisedProduct`, `sdAdvertisedProduct` | | `advertisedAsin`, `advertisedSku` |
| Purchased product | `spPurchasedProduct`, `sbPurchasedProduct`, `sdPurchasedProduct` | | `purchasedAsin` (halo) |
| Placement | `sbPlacement` (SP via `campaignPlacement`) | | `placementClassification` |
| Gross & invalid traffic | `spGrossandInvalids`, `sbGrossandInvalids`, `sdGrossandInvalids` | | |
| DSP-only v3 types | `dspInventory`, `dspAudience`, `dspGeo`, `dspTech`, `dspProduct`, `dspReachFrequency`, `dspAudioAndVideo`, `dspBidAdjustment`, brand suitability | | |

**Amazon DSP v2 reporting.** Choose `type` + `dimensions`; `ORDER` is the default dimension.

| Report type | Dimensions |
|---|---|
| Campaign | `ORDER`, `LINE_ITEM`, `CREATIVE` |
| Inventory | `SITE`, `SUPPLY`, `DEAL` |
| Geography | `COUNTRY`, `STATE_COUNTRY_REGION`, `CITY`, `DMA`, `POSTAL_CODE` |
| Technology | `OPERATING_SYSTEM`, `BROWSER_TYPE`, `BROWSER_VERSION`, `DEVICE_TYPE`, `ENVIRONMENT` |
| Audience, Products, Conversion source | — |

DSP hierarchy: entity (seat) → advertiser → order (= campaign) → line item (= ad group in v1) → creative.

**Can't combine**

- In v3, a filter must be supported by every `groupBy` in the request.
- DSP reach/frequency metrics are not available with the `creative` groupBy.
- In DSP v2, each dimension auto-adds its default metrics; requesting them explicitly is an error (`REQUEST_BODY_FIELD_INVALID_METRICS`).
- `DAILY` is not supported for the DSP `AUDIENCE` report.
- Report types silo dimensions: geo × tech is impossible in v3. Reporting v1 removes that restriction.

Sources: https://advertising.amazon.com/API/docs/en-us/guides/reporting/v3/report-types/overview ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/v3/get-started ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/dsp/dimensions ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/dsp/get-started

## 4.3 Data rules

- **Time zone.**
  - Sponsored ads: profiles carry a `timezone` (and `currencyCode`) per marketplace; `GET /v2/profiles` shows `America/Los_Angeles` for NA examples. That v3 SA dates are profile-TZ is the generally understood behaviour, but no v3 page states it outright: **unverified**.
  - DSP v3 exposes `advertiserTimezone` ("time zone the advertiser uses for reporting and ad serving").
  - DSP v2 FAQ: JSON dates are **UNIX epoch**, and CSV dates are in UTC.
  - Reporting v1 aggregates per **campaign time zone** (`timeZone.value`), with UTC normalisation "in a future release".
- **Currency.** Marketplace or profile currency (`campaignBudgetCurrencyCode`); DSP uses `orderCurrency`. One profile per marketplace, so multi-country advertisers have several currencies.
- **History and range (v3).**
  - Maximum **31 days per request**.
  - Retention: SP **95 days**, SB **60**, SD **65**, ST **95**, DSP **95**.
  - DSP v2: `endDate` no more than **90 days** back, 31-day maximum range.
  - Reporting v1 extends retention: daily data **24 months** (120-day maximum range per report), monthly **6 years**, hourly 14 days.
- **Freshness.**
  - Sponsored ads: initial impressions and clicks are available **within 12 hours**. Traffic validation can change clicks and impressions for up to 3 days, and the IVT system looks back up to 30 days ("wait at least 5 days" for accurate clicks).
  - SA conversions appear within 24 hours and are **restated at 1, 7 and 28 days**, reported on the click date. With a 14-day window, a day can change up to 42 days later. The overview also says conversions are "subject to change for up to 60 days".
  - DSP: IVT detection up to 72 hours; data updated "several times a day".
- **Attribution.**
  - SP metrics carry explicit windows (1d/7d/14d/30d, **click-only**). `sales14d` includes view-attributed sales for vCPM campaigns.
  - SB, SD and ST base metrics are **14-day** (click + view, with `…Clicks` and `…Views` splits).
  - DSP v2 metrics are `…14d`. In Reporting v1, SP defaults to **7-day for sellers and 14-day for vendors**; DSP uses advertiser-chosen flexible windows.
  - New-to-brand uses a 1-year lookback.
  - Reporting v1 reports DSP conversions on the **traffic date**; DSP previously used the conversion date. Totals shift between versions.
- **Latency.**
  - v3: `POST /reporting/reports` → poll `GET /reporting/reports/{reportId}` until `status` is `COMPLETED` (from `PENDING`/`PROCESSING`), then download the gzip JSON from `url` (S3).
  - DSP v2: status `SUCCESS` with a `location` link; the sample URL has `X-Amz-Expires=3600`, i.e. 1 hour.
  - Generation can take **up to 3 hours**.
  - A duplicate identical request returns **425**.
  - Amazon recommends 1–2 report requests per advertiser per report type per day.

Sources: https://advertising.amazon.com/API/docs/en-us/guides/reporting/overview ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/v3/faq ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/dsp/faq ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/ads-v1/overview ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/ads-v1/dates ; https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/profiles

## 4.4 Access

- **Registration.**
  1. Create a Login with Amazon (LwA) app (free, no approval).
  2. Apply for Ads API access: **Partners** apply through the Amazon Ads Partner Network → API Applications; **direct advertisers** use their own form. Review takes "**up to 1 business day**".
  3. Assign API access to the LwA client from the approval email. Log out of other Amazon accounts first; the association **cannot be changed later**.
- **Scope.** `advertising::campaign_management` (plus `advertising::test:create_account`).
- **Headers.**
  - Always: `Authorization: Bearer`, `Amazon-Advertising-API-ClientId`, `Amazon-Advertising-API-Scope` (profile ID).
  - v3 adds `Content-Type: application/vnd.createasyncreportrequest.v3+json`; newer docs also reference an `Amazon-Ads-AccountId` header.
  - Use a regional host: NA `advertising-api.amazon.com`, EU `advertising-api-eu.amazon.com`, FE `advertising-api-fe.amazon.com`.
- **DSP access.**
  - Self-service: the authorising user needs **entity-level** DSP access; the entity ID (`accountInfo.id`, type `agency`, upper case) is used as `{accountId}`.
  - Managed: the advertiser is linked to a Manager Account; manager accounts are **read-only** for DSP.
  - A request covers at most 100 advertisers, and at most 250,000 rows.
- **Rate limits.**
  - Dynamic and load-based: 429 with `Retry-After`. Report limits are per region and depend on queue size; no fixed numbers.
  - Reporting v1: **one concurrent report per client ID** (not per advertiser), as low as 1 request per second, about 100 reports a day. Amazon steers scale users to Marketing Stream.

Sources: https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview ; https://advertising.amazon.com/API/docs/en-us/guides/onboarding/apply-for-access ; https://advertising.amazon.com/API/docs/en-us/guides/onboarding/assign-api-access ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/dsp/reporting-by-account-type ; https://advertising.amazon.com/API/docs/en-us/reference/concepts/rate-limiting ; https://advertising.amazon.com/API/docs/en-us/guides/reporting/ads-v1/limits

## 4.5 Pitfalls for an aggregator

1. **Platform sunset.** Everything in this section (v3 and DSP reporting) shuts off after 2027-06-30. Design the metric library around Reporting v1 / Stream v2 names now, and treat v3 as a bridge.
2. **Short retention.** v3 SB keeps only 60 days and SD 65. You must pull daily and store, or you lose history; backfill is limited unless you move to v1 (24 months).
3. **Restatement.** Conversions change for up to 42–60 days. Re-pull a trailing 60-day window regularly, for example weekly.
4. **Window mixing.** SP `sales14d` is click-only, while SB/SD `sales` is 14-day click+view, and v1 SP defaults to 7-day (sellers) or 14-day (vendors). Never put them in one "Sales" column without an `attribution_window` attribute.
5. **DSP "total" vs promoted.** DSP `totalPurchases` and `totalSales` include halo; `purchases` and `sales` are promoted only. In Reporting v1, `metric.purchases` means **all**, so the same word changes meaning across versions.
6. **Conflicting `viewabilityRate`.** The v3 columns page says "View-through rate (vtr). Views divided by impressions"; the DSP v2 page says "Viewable impressions / measurable impressions". Recompute from `viewableImpressions` and `measurableImpressions` instead of trusting the field.
7. **Duplicate cost fields.** `cost` and `spend` are both "Total cost of ad clicks" in SP; load one.
8. **Casing drift.** The dspCampaign base-metric list includes `ROAS`, while the columns page documents `roas`. DSP v2 uses `CTR`/`clickThroughs` against v3 `clickThroughRate`/`clicks`. Validate each column name against a live call.
9. **Multi-marketplace.** One profile per country, each with its own currency and TZ, and profile IDs only work on their regional host.
10. **Search-term reports are click-filtered** in the API (terms with at least one click). Totals won't match the console.
11. **Concurrency.** v1 allows one running report per client ID across all your clients. Queue and serialise; don't fan out.

---

# Cross-platform summary for the metric library

| Concept | DV360 | CM360 | LinkedIn | Amazon v3 |
|---|---|---|---|---|
| Day boundary | advertiser TZ (UTC optional) | CM360 account TZ | **UTC** | profile/advertiser TZ (v1: campaign TZ) |
| Restatement window | 31 d | 30 d | demographics +24–48 h; conversions not stated | clicks 3 d (IVT 30 d); conversions 28 d after the window (≤60 d) |
| Max history | 24 mo (hour 31 d) | 24 mo (Floodlight 60 d) | 10 y perf / 2 y demo / ~6 mo daily | 60–95 d (v1: 24 mo daily) |
| Post-click / post-view | Floodlight windows (CM360 governs; shorter wins) | default 30 d / max 90 d | default 30 d click / 7 d view (1, 7 or 30) | SP click-only 1/7/14/30 in name; others 14 d click+view |
| Reach | non-additive, REACH report, ≤93 d | non-additive, REACH report, ≤93 d | `approximateMemberReach`, ≤92 d | `reach`/`householdReach`, DSP/ST |
| Async? | yes (CSV in GCS) | yes (CSV file) | no (sync JSON, 15k rows) | yes (gzip JSON / CSV on S3, ≤3 h) |

# Could not verify (open items)

- DV360/CM360 numeric per-user report quotas (ad hoc runs per day, active scheduled reports, concurrent reports): Google says they "vary" and publishes no numbers.
- Google OAuth verification turnaround for the `doubleclickbidmanager` scope, and LinkedIn Advertising API approval time: no official figures.
- Exact denominators for some DV360/CM360 rates (`METRIC_PLATFORM_FEE_RATE`, `METRIC_ENGAGEMENT_RATE`, `METRIC_ACTIVE_VIEW_PERCENT_AUDIBLE_VISIBLE_ON_COMPLETE`, average-time metrics) and for LinkedIn `averageVideoWatchTime` / `averageDwellTime`.
- Whether Bid Manager output includes summary/total rows (true historically; not re-verified) and its full `Format` enum.
- CM360 account currency source field; whether `mediaCost` equals billed cost (it reflects trafficked placement cost).
- Amazon v3 sponsored-ads report date time zone (assumed profile TZ; not stated on the v3 pages). Definition of `longTermSales`; the `cumulativeReach` column appears in the SD campaign report page but has no entry in the columns page.
- LinkedIn access/refresh token lifetimes (not checked in this pass).
- Default DV360 line-item post-click / post-view windows (inherited from CM360 Floodlight config; no single default stated in the DV360 Help pages found).
