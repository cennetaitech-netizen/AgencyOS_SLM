# Competitor research: agency marketing-data, reporting and AI-assistant tools

Researched 2026-12-09 from public product, pricing, docs and help pages. Vendors change pricing and packaging often (Funnel's pricing changed several times in 2026), so treat figures as a snapshot.

**How to read the markers**
- No marker: stated on the vendor's own page or docs (URL in Sources).
- **(3P)**: only found in a third-party source (blog, review site, competitor write-up).
- **(unverified)**: not confirmed on any primary page I could read. Usually the feature isn't mentioned, not proven absent.
- "n/s": not stated on the pages read.

---

## 1. Feature matrix

### 1a. Data layer (connectors, sync, normalisation, warehouse)

| Tool | Connectors (vendor claim) | Ad platforms named | Sync / freshness | Normalisation / cross-channel mapping | Custom / calculated metrics | Currency conversion | Warehouse / destinations |
|---|---|---|---|---|---|---|---|
| **Supermetrics** | "Over 100" in docs. Pricing page shows 100+ with "show more". Some are premium. Connector Builder and Custom Data Import cover the rest | Google Ads, Meta, Microsoft Ads, TikTok, LinkedIn, Snapchat, Amazon Ads, DV360, The Trade Desk, etc. | Depends on plan and source. "Most connectors support at least daily refreshes, and many support hourly." Some sources (Trade Desk, Shopify) are daily or slower | Custom fields, blending templates and "Data Transformations" (full on Enterprise). Docs suggest blending and custom fields may be Enterprise-only; docs conflict | Yes: custom fields with functions | Yes. Built-in EUR/USD/GBP fields on some connectors. Custom-field conversion uses fixer.io daily rates | Looker Studio, Sheets, Excel, Power BI, AI chats (Claude, ChatGPT, Copilot). BigQuery and Snowflake on Enterprise. Own "Supermetrics Storage" |
| **Funnel.io** | 600+ (Business/Agency Advanced). Starter/Agency Standard has 100+ / 117 | All major search, social and programmatic | Ad platforms typically imported "every 3–4 hours". Initial back-fill "typically goes back 2 years". Re-fetches a rolling time window to pick up platform corrections. Business plan "exports every 2 hours" | Strongest documented mapping: rule-based **custom dimensions** that group data across sources (market, channel, media type). Joins tracking data with ad data. "Semantics for business logic" | Formula metrics (ROAS, ROI) and **rule metrics** (agency fee or margin per campaign, subtract VAT per market) | Yes: automatic or manual. There is a help article; I didn't read its body | 47 destinations on Business. BigQuery and S3 on Business; Snowflake on Enterprise. Also Looker Studio, Sheets, Power BI, Tableau |
| **Improvado** | 1,400+ | Google Ads, Meta, LinkedIn, TikTok, DV360, etc. | Daily on MCP-only, Starter and Growth (up to 2×/day on Growth). Enterprise custom | **Marketing Common Data Model (MCDM)**: a mapping dictionary from source fields to unified fields (e.g. cost → spend), updated daily. Naming-convention parsing and QA | Yes: calculated columns, also via AI Agent | "Normalizes spend and revenue into one reporting currency" (marketing page; mechanism n/s) | Snowflake, BigQuery, Databricks, Redshift; Looker Studio, Tableau, Power BI. Can run in your own warehouse |
| **Windsor.ai** | 375+ (one footnote says 350+) | Google Ads, Meta, TikTok, LinkedIn and many more | Daily on Basic. Hourly from Standard. 15-min on Professional. Up to 10 years of history | Schema mapping and blending on every plan (homepage; little detail) | n/s (unverified) | n/s (unverified) | Every destination on every plan: BigQuery, Snowflake, Redshift, Databricks, Fabric, Postgres, MySQL, Power BI, Tableau, Looker Studio ("Data Studio"), Sheets, Excel, AI chats |
| **Adverity** (Connect + Atlas) | 600+ | Paid, social, retail media, TV, OOH, agency fees | Plans limited by rows/month (25M–100M). Fetch schedule n/s | Strongest documented **harmonisation**: Data Mapping maps many source fields to one target field. Default mappings exist for many sources. Only mapped fields load. Atlas adds a "marketing knowledge layer" of definitions, context and guardrails | Yes (transformations, including plain-language ones) | Yes: Currency Conversion enrichment using ECB or Open Exchange Rates at the row's date | 1–4 destinations per Connect plan. Warehouses supported (list n/s on pages read) |
| **Whatagraph** | 60+ native. "Smart sources" let an agent build a connector; vendor claims 1000+ | Google Ads, Meta, DV360, etc. | Standard refresh n/s. Has a beta per-report "scheduled refresh" that pre-caches data | Source groups and blends, custom aggregations. "Metric, blend, and currency rules set once in the data layer" | Yes (custom metrics in data layer) | Yes (on pricing table) | BigQuery is an add-on on Prime; Looker Studio included. Mainly a reporting front-end, not a pipeline |
| **AgencyAnalytics** | 90+ | Google Ads, Meta, Microsoft/Bing, LinkedIn, TikTok, Reddit, Amazon Ads, DV360, StackAdapt | Warehoused on a schedule, in whole UTC days. Today's data usually not available. Initial history varies by integration (e.g. Amazon Ads 60 days, DV360 365 days, HubSpot 730 days) | Light: per-client dashboards rather than a cross-channel model | Yes: custom metrics | n/s (unverified) | Google Sheets add-on. Data warehousing is internal; no customer warehouse export found |
| **DashThis** | "30+" native integrations (schema markup) plus CSV/Sheets | Google Ads, Meta, Microsoft Ads, LinkedIn, TikTok, Pinterest, Reddit, Snapchat, ChatGPT Ads | "No more than daily". Current period refreshed "about once a day". Most ad sources ~1-day latency | None beyond widgets | Yes: custom/calculated metrics | n/s | None (it is a dashboard front-end). MCP connector on all plans |
| **Looker Studio** (now branded "Data Studio") + partner connectors | 23 Google-listed connectors in the docs. Hundreds of partner/community connectors in the gallery (count n/s). **No native Meta connector**: Meta comes from partners (Supermetrics, Windsor, Funnel, Coupler…) **(3P)** | Google Ads native. Everything else through partners | Google Ads and other Google marketing sources refresh every 12 h (fixed). GA 12 h by default (1 or 4 h options). Partner connectors "vary" | Blending in reports. Real normalisation is left to the partner connector or warehouse | Calculated fields | Via connector or calculated fields | It *is* the BI destination. Reads BigQuery etc. |

### 1b. Reporting, client delivery, monitoring, AI, access

| Tool | Dashboards & templates | White-label client reports | Scheduled email / PDF | Alerts & anomaly detection | Pacing / budget tracking | AI assistant / insights | Actions from AI | Per-client access control | SSO | Data retention |
|---|---|---|---|---|---|---|---|---|---|---|
| **Supermetrics** | Supermetrics Studio (Enterprise) builds dashboards from a prompt. Mostly outputs to Looker Studio, Sheets or Power BI templates | Not mentioned (unverified) | Through the destination tool | Not mentioned (unverified) | Campaign Planner forecasts budgets in 3 scenarios | AI chats via Claude, ChatGPT and Copilot; MCP; AI Credits (1k–4k on self-serve) | **Yes, Campaign Management**: create campaigns and ads, pause, change budgets, swap creatives on 7 platforms. Write access is opt-in per ad account. You choose which changes need sign-off. Guardrails cap budget moves. All changes logged in one place. New campaigns start paused (blog) | Workspaces (Enterprise). Dashboard permissions and passcode links in Studio | SSO on Starter and Growth. SAML on Enterprise | Not stated. Docs list per-source historical-range limits |
| **Funnel.io** | Funnel Dashboards and a template gallery | **Portals** (Agency Advanced) | n/s on pages read (unverified) | Not mentioned on homepage (unverified) | "Track spend against budgets and targets" (budget and target context on all plans) | Funnel AI: ask questions in plain language, set up connections, transform data. Funnel MCP for ChatGPT, Claude and Gemini | None stated | Unlimited client workspaces (agency). Advanced roles on Enterprise | SAML, OIDC and SCIM on Enterprise only | "Complete historical data"; duration n/s |
| **Improvado** | Dashboards from prompts; BI destinations | Not stated (unverified) | Scheduled reports set up by the AI Agent | Governance rules (3–100 by plan) enforce campaign rules. Anomaly detection not named | Forecasts spend and ROAS from pacing | **AI Agent**: plain-English Q&A in under 10 s, benchmarks, forecasts. Only metadata is sent to the LLM. Not used for training | Governance and rule enforcement. Budget changes **not** stated | Roles and permissions; restrict data access | Azure and Okta (add-on on Growth, included on Enterprise) | n/s |
| **Windsor.ai** | Pre-built templates, mainly for Looker Studio and Power BI | Not mentioned (unverified) | Through the destination | n/s | n/s | Windsor MCP for Claude, ChatGPT, Copilot, Gemini, etc. | **Yes**: pause campaigns, change budgets and launch ads in 31 platforms "after the user confirms". Every plan. Flow details n/s | n/s | Enterprise only | Up to 10 years of history on all plans |
| **Adverity** | "Client reporting" solution; dashboards not detailed | n/s | n/s | **Yes**: universal monitors (duplicates, row-count change) and custom monitors on every fetch. Atlas watches for broken tracking, undelivered media and overspend | Atlas flags overspend pacing | **Atlas agents** with a knowledge layer, traceable answers and audit trail. Bring your own LLM, no markup. PII redacted before it reaches a model | **Yes**: agents can "rebalance budgets, adjust bids, draft media claims" with "sign-off you choose". Approval workflows and audit trail on Standard and up | Up to 10 workspaces (Atlas Standard). Guardrails set what the AI sees and changes | SAML2 SSO on every plan, plus WebAuthn and MFA | n/s |
| **Whatagraph** | Template-based reports; multi-location roll-ups; agents bulk-edit reports across all clients with a change log | Yes. Custom domain is an add-on on Prime | Yes: automated emails with PDF | **Yes**: PPC-monitoring agents check every account on a schedule and post to Slack or email | **Yes**: budget-pacing agent reads a budget sheet or upload, flags off-pace spend with projected month-end and the daily spend needed to recover. **Detect-only by design** | Whatagraph IQ / IQ+: agents for commentary, report building, custom agents. Works inside Claude and ChatGPT | Not on ad platforms. The pacing agent is told not to change budgets | Share links for people outside the team (detail n/s) | Google login on Max. SAML is an add-on on Prime | n/s |
| **AgencyAnalytics** | Dashboard and report templates "for every channel" (~9 pages of templates) | **Yes**: logo, colours, custom domain, custom sender email; branded client portal | Yes: scheduled automated reports | **Yes**: real-time metric alerts and "automatic anomaly detection" | Goals / Goal & Budget Tracking with on/off-track status. PPC spend markup per client | **AgencyAI ("Ask AI")** answers grounded in live client data, citing the report. AI Summary. Client Knowledge. MCP server | None stated | **Yes**: staff see only the clients assigned to them. Client users get their own logins. Client-user permissions on Agency and Premier plans | Not mentioned (unverified) | History loaded per integration (60–730 days at connect) |
| **DashThis** | Many preset templates (PPC, SEM, Google Ads, Facebook Ads, TikTok, Paid Social, YouTube, Digital Marketing, Executive, KPI…) plus custom | Yes on all plans: logo, theme, custom domain, sender email | Yes: automated email and PDF on all plans | AI "Issues" preset (drops, cost spikes); no rule-based alerts found | n/s | AI Insights (4 free presets: Summary, Opportunities, Wins, Issues). Pro add-on ($19/mo) adds chat with the dashboard. Each insight links to the widgets it used | None | Sharing by link (detail n/s) | Not mentioned | n/s |
| **Looker Studio / Pro** | Free report builder and gallery; partner template galleries | Yes, by styling (no native branding removal needed; it is a blank canvas) | Free: scheduled email delivery. **Pro**: hourly schedules, up to 20 schedules per report, delivery to Google Chat and Slack | Pro: alerts (with scheduling) | n/s | **Conversational Analytics** (Gemini; release notes say GA as of 2026, one help page still says preview) | None | Google sharing; Pro team workspaces with Manager, Content Manager and Contributor roles | Google identity | Depends on the source |

---

## 2. What agencies use most

### 2a. Default report templates (the ones every vendor ships)
Looking across the AgencyAnalytics and DashThis template libraries and the Whatagraph agent pages, the recurring set is:

1. **PPC / paid search** report (Google Ads plus Microsoft Ads), sometimes split into SEM and Google Ads-only versions.
2. **Paid social** report: Meta (Facebook and Instagram) first, then LinkedIn, TikTok, Pinterest, Snapchat and Reddit. One multi-platform version plus per-platform versions.
3. **Multi-channel / "Digital marketing" / Campaign performance** report: the cross-channel roll-up.
4. **Executive / KPI** one-pager for client leadership.
5. **Client report** with a fixed narrative structure (AgencyAnalytics): cover page, monthly summary, data definitions, spend vs budget, channel sections, demographics, summary and next steps.
6. Channel extras: YouTube (mostly organic in DashThis), Amazon Ads, call tracking, lead-gen, ecommerce (Shopify), and industry versions (automotive, real estate, healthcare, hotel).
7. **Budget pacing** and **goal tracking** views, built into the reports (AgencyAnalytics "Goal & Budget Tracking" section) or as a separate agent (Whatagraph).

**Programmatic** is underserved by templates. DashThis lists none, and AgencyAnalytics offers a DV360 integration but no dedicated programmatic template on the first template page. Video is handled as YouTube, mainly organic.

### 2b. KPIs by channel (from vendor template and integration pages)

| Channel | KPIs shown in vendor templates | Source |
|---|---|---|
| **Paid search** | Clicks, impressions, CTR, CPC, cost, conversions, conversion rate, cost per conversion / CPA, conversion value, assisted conversions, revenue, ROAS, ROI, quality score, avg. position (now mostly impression share), impression share | DashThis PPC template; AgencyAnalytics PPC template; DashThis Google Ads page |
| **Paid social** | Spend, impressions, reach, clicks, CTR, CPC, CPM, engagement / engagement rate, conversions, conversion rate, CPA, ROAS, video views (TikTok). Breakdowns by age, gender, location, device. Best-performing creatives, formats and copy | AgencyAnalytics Facebook Ads and PPC templates; DashThis Paid Social template |
| **Programmatic (DV360-type)** | Impressions, clicks, CTR, cost, eCPM, eCPC, eCPA, conversions (post-click vs post-impression), Active View % viewable, interactive impressions, revenue (advertiser/partner), avg. display time | AgencyAnalytics DV360 integration (40 fields) |
| **Video** | Video starts, quartiles (25/50/75%), completes, **video completion rate (VCR)**, TrueView views and view rate (YouTube), plus CPV / CPCV **(3P / industry practice)**. Audio: starts, completes, completion rate | AgencyAnalytics DV360 integration; Improvado programmatic playbook **(3P)** for funnel-stage framing |

### 2c. Standard cross-channel metric set
The fields every tool lines up across channels (Funnel and Adverity map these explicitly, and Improvado's MCDM maps e.g. cost → spend):

- **Delivery:** spend/cost, impressions, reach and frequency (where available), clicks, CTR, CPM, CPC
- **Outcome:** conversions, conversion rate, CPA / cost per conversion, conversion value / revenue, ROAS (and ROI where margin is known)
- **Video and quality** (as available): video views, VCR, viewability %
- **Context dimensions:** date, channel / platform, account, campaign, ad group / ad set, ad / creative, market / country, device, currency
- **Plan context:** budget, target, pacing (% of budget spent vs % of flight elapsed, projected end spend). Funnel ("budget and target context") and Whatagraph (budget sheet input) both treat the media plan as its own data source.

A common improvement is to break the funnel into awareness (reach, impressions, viewability, CPM), consideration (clicks, CTR, VCR, CPC) and conversion (conversions, CPA, ROAS) **(3P, Improvado playbook)**.

---

## 3. Pricing models

| Tool | Pricing basis | Public price points (USD unless noted) |
|---|---|---|
| **Supermetrics** | Data sources × accounts per source × destinations × users, plus metered AI Credits. "Fixed price, not by data volume" | Starter $59/mo (annual $44): 2 sources, 1 user, 2 accounts per source. Growth $222/mo (annual $177): 7 sources, 2 users, 7 accounts per source. Enterprise custom. Add-ons per source, account, user and destination |
| **Funnel.io** | Plan tier (connectors and destinations), unlimited users. Third-party write-ups say usage is metered in "flexpoints" **(3P)** | Brands: Starter from $300/mo, Business from $600/mo, Enterprise custom (billed annually). Agency: Standard from $300/mo, Advanced from $600/mo. Third-party estimates put average contracts at ~$27k–$100k+/yr **(3P, competitor-sourced)** |
| **Improvado** | Usage-based: data volume (rows/yr) and MCP actions. Explicitly not a share of ad spend. All connectors included | MCP Only $100/mo. Starter from $20,000/yr. Growth from $41,700/yr. Enterprise custom |
| **Windsor.ai** | Data sources × accounts (total across sources). Unlimited users. All destinations included | Free tier. Basic $23/mo ($19 annual). Standard $118 ($99). Plus $299 ($249). Professional $598 ($499). Enterprise custom |
| **Adverity** | Connect: sources, row volume and destinations. Atlas: workspaces and agents/users. LLM use not marked up | No prices published. Atlas has a free "Discovery" tier |
| **Whatagraph** | **Credits = connected data accounts** (1 ad account = 1 credit). Unlimited users and reports. AI agent usage tiers (Base, Mid, Heavy) | Max from €699/mo billed annually (from 50 credits). Prime custom |
| **AgencyAnalytics** | **Per client** per month; unlimited staff and client users | Core $20 per client per month billed annually. Volume pricing above 25 clients. Add-ons: AI Tracker, Rank Tracker |
| **DashThis** | **Per dashboard** (plus source caps); no per-client or per-integration fee | Individual $44/mo (3 dashboards). Professional $139 (10). Business $279 (25). Standard $429 (50+) (annual billing). AI Insights Pro +$15–19/mo |
| **Looker Studio** | Free. Pro is per user per project. Partner connectors are paid separately (per source or account) | Pro ~$9 per user per project per month **(3P; Google says price varies by term)**. Partner connectors ~$20–$500+/mo **(3P)** |

**Patterns:**
- Pipeline tools (Supermetrics, Windsor, Adverity Connect, Funnel) charge by **sources, accounts or volume**.
- Agency reporting front-ends charge by **client** (AgencyAnalytics), **dashboard** (DashThis) or **connected account** (Whatagraph).
- "Unlimited users" is now standard. AI usage is starting to be metered separately (Supermetrics AI Credits, Improvado MCP actions, Whatagraph agent tiers, DashThis AI Pro).

---

## 4. Gaps and opportunities for an AI-chat-first, data-grounded tool with confirmed actions

### What the market already does (so it can't be the pitch on its own)
- **"Ask your data" chat is everywhere**: Funnel AI, Improvado AI Agent, AgencyAI, DashThis AI Insights Pro, Whatagraph IQ, Looker Studio Conversational Analytics. Plus every pipeline vendor now ships an MCP server so Claude or ChatGPT can query it.
- **AI that changes budgets with confirmation already exists**: Supermetrics Campaign Management (opt-in write access per account, sign-off rules, guardrails that cap budget moves, single change log); Windsor (changes "after the user confirms", 31 platforms); Adverity Atlas (budget rebalancing and bid changes with chosen sign-off, approval workflows, audit trail). Whatagraph deliberately stays detect-only.

### Where the gaps are
1. **Plan vs actual from the agency's own media plan.** Most tools treat budget as a single number or a side sheet (Whatagraph, Funnel). Agencies plan by flight, channel, market and buy type. An assistant that reads the uploaded media plan and answers "are we pacing to plan, and what should move?" is weakly covered. Planner/buyer workflows (flighting, IO/PO, reconciliation against delivery) are almost absent from these tools. Adverity's "draft media claims" is the closest.
2. **Channels without connectors.** CSV/Excel import is a weakness against 600+ connectors, but it is also the only route for TV, OOH, audio, publisher-direct, DSP exports and retail media reports. Adverity mentions TV, OOH and agency fees; the reporting front-ends barely do. Keeping *every column* and finer levels (ad group, keyword, device) from those files is a real advantage over dashboard tools that cap fields per widget.
3. **Client-scoped AI.** Vendors stress governance (Adverity guardrails and PII redaction, Improvado metadata-only), but none of the pages read describe an AI assistant that a **client user** can use safely, limited to their own data and hiding agency-internal fields (margins, fees, markup). AgencyAnalytics has strong per-client access, but nothing says AgencyAI respects client-user scoping or is offered to clients (**unverified either way**).
4. **Two-party approvals.** Existing action flows ask the operator to confirm. Agencies often need the **client** to approve spend changes. A built-in "buyer proposes → client approves → change applied → logged" flow is not described by any vendor read.
5. **Verifiable answers.** DashThis links insights to their widgets and AgencyAI cites the report, but row-level traceability (which rows and filters produced this number) is rare. Adverity claims "traceable answers". Grounded answers with drill-through are a trust feature that matters for client-facing numbers.
6. **Programmatic and video templates.** These are thin across the reporting tools (no DashThis programmatic template; YouTube templates are mostly organic). A ready report for viewability, VCR, quartiles, eCPM and post-impression conversions is an easy gap to fill.
7. **Price predictability.** AI metering (credits or actions) and connector-based pricing frustrate agencies (third-party pricing write-ups are full of "hidden cost" complaints **(3P)**). Per-client pricing with AI included is a clear position.

### Risks to note
- Without direct API connectors, freshness will look worse than Funnel's 3–4 h or Windsor's hourly. CSV-only is a reasonable wedge but not a finished product. Expect agencies to ask for at least Google Ads, Meta, Microsoft Ads, LinkedIn, TikTok and DV360 / The Trade Desk.
- Budget-change actions require write access to ad platforms, so they depend on API connectors and platform approval (Meta and Google developer access). With CSV-only data the "action" can only be a recommendation or a change request.

---

## Sources

**Supermetrics**
- https://supermetrics.com/pricing
- https://supermetrics.com/
- https://supermetrics.com/platform/campaign-management
- https://docs.supermetrics.com/docs/how-to-manage-ad-campaigns-with-ai-tools (search result; not opened)
- https://supermetrics.com/blog/ai-campaign-management-claude (search summary: campaigns created paused; not opened)
- https://docs.supermetrics.com/docs/about-data-source-refresh-frequency
- https://docs.supermetrics.com/docs/about-data-source-connector-types ("over 100", via search snippet)
- https://docs.supermetrics.com/docs/how-to-convert-currencies-in-supermetrics (via search snippet)

**Funnel**
- https://funnel.io/pricing
- https://funnel.io/pricing-agencies
- https://funnel.io/
- https://help.funnel.io/en/articles/1553473-3-organize-your-data
- https://help.funnel.io/en/articles/1216665-how-often-does-funnel-import-data (via search snippet)
- https://blog.coupler.io/funnel-io-pricing/ **(3P)**
- https://www.dataslayer.ai/blog/funnel-io-alternative-2026-why-marketing-teams-are-switching-to-fixed-price-solutions **(3P, competitor)**

**Improvado**
- https://improvado.io/pricing
- https://www.improvado.io/products/ai-agent
- https://improvado.io/docs-section-topic/improvado-mcdm and https://improvado.io/products/marketing-common-data-model (via search snippet)
- https://hs.improvado.io/hubfs/AI_Generated_Media/PDF/Programmatic_Campaign_Reporting_Playbook_v1.pdf (via search snippet; vendor playbook)

**Windsor.ai**
- https://windsor.ai/pricing/
- https://windsor.ai/

**Adverity**
- https://www.adverity.com/pricing
- https://www.adverity.com/
- https://docs.adverity.com/guides/harmonizing-data/harmonizing-data.htm (via search snippet)
- https://docs.adverity.com/guides/enriching-data/currency-conversion.htm (via search snippet)
- https://docs.adverity.com/guides/data-quality/universal-monitors.html (via search snippet)

**Whatagraph**
- https://whatagraph.com/pricing
- https://whatagraph.com/
- https://whatagraph.com/ai-agents-for-marketing/budget-pacing
- https://help.whatagraph.com/en/articles/14635478-how-to-set-up-scheduled-refresh-for-faster-report-loading-beta (via search snippet)

**AgencyAnalytics**
- https://agencyanalytics.com/pricing
- https://agencyanalytics.com/features
- https://agencyanalytics.com/features/ask-ai
- https://agencyanalytics.com/report-templates
- https://agencyanalytics.com/templates/reports/ppc
- https://agencyanalytics.com/templates/reports/facebook-ads
- https://agencyanalytics.com/integrations/google-display-and-video-360
- https://help.agencyanalytics.com/en/articles/4141469-staff-and-client-users-overview and https://help.agencyanalytics.com/en/articles/1899115-assign-permissions-for-client-users (via search snippet)
- https://help.agencyanalytics.com/en/articles/9868444-data-warehousing (via search snippet)
- https://agencyanalytics.com/features/goal-budget-tracking (via search snippet)

**DashThis**
- https://dashthis.com/pricing/
- https://dashthis.com/ai-insights/
- https://help.dashthis.com/how-often-data-is-updated-in-my-dashboards
- https://dashthis.com/report-templates/
- https://dashthis.com/ppc-report-template
- https://website-prod.dashthis.com/paid-social-report-template/
- https://website-prod.dashthis.com/youtube-report-template/

**Looker Studio / Data Studio**
- https://docs.cloud.google.com/looker/docs/studio/available-connectors
- https://docs.cloud.google.com/looker/docs/studio/manage-data-freshness
- https://support.google.com/looker-studio/answer/13715508 (Pro features; via search snippet)
- https://cloud.google.com/looker/docs/studio/conversational-analytics-looker-studio (via search snippet)
- https://docs.cloud.google.com/data-studio/release-notes (rebrand to Data Studio; Conversational Analytics GA; via search snippet)
- https://blog.coupler.io/looker-studio-vs-looker-studio-pro/ **(3P, Pro pricing)**
