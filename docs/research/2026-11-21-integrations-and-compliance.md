---
type: note
date: 2026-11-21
project: hamish
status: active
tags: [research, salla, sp-api, noon, pdpl, competition, vat]
---

# Research: integrations, regulation, sources (checked 2026-11-21)

Confidence labels: **Confirmed** (read on an official page), **Highly likely** (official source seen only
partially, e.g. a search snippet, or confirmed via secondary copies), **Plausible** (third-party source),
**Unverified** (not found on an official source).

## 1. Salla (Salla Partners / docs.salla.dev)
| Topic | Finding | Source | Confidence |
|---|---|---|---|
| Registration | Partners account + ID verification; apps are public (App Store) or private (not searchable). Private apps are submitted for Salla review; each merchant approves access. | https://docs.salla.dev/439059m0 · https://help.salla.sa/en/article/create-and-publish-private-apps/ddivmwvwi575q35dx8o8a2wx | Confirmed |
| CR / company required | Not mentioned on official pages | https://partners.salla.com/en | Unverified |
| Cost / revenue share | Not stated | n/a | Unverified |
| Demo store | "Create Demo Store" from the app's App Testing section | https://docs.salla.dev/439059m0 | Confirmed (free + sample data: Unverified) |
| OAuth | Easy Mode (tokens delivered via `app.store.authorize` webhook; only mode for published apps) and Custom Mode (standard auth-code flow, `https://accounts.salla.sa/oauth2/token`). Access token 14 days; refresh token 1 month, **single use** (reuse or a parallel refresh revokes everything); `offline_access` needed. | https://docs.salla.dev/authorization.md | Confirmed |
| Read scopes | `products.read`, `orders.read`, `transactions.read` documented per endpoint (sample token response shows read_write, so the docs are inconsistent) | https://docs.salla.dev/product/product-details.md · https://docs.salla.dev/orders/details.md · https://docs.salla.dev/transactions/details.md | Confirmed (with inconsistency) |
| Rate limits | 120 / 360 / 720 req/min (Plus / Pro / Special), then 1 req/s until the minute resets; headers `X-RateLimit-*`, `Retry-After`; HTTP status not documented | https://docs.salla.dev/rate-limiting.md | Confirmed (status code: Unverified) |
| Product data | `cost_price`, `sku`, `gtin`, `mpn`, `price`, `sale_price`, `quantity`, `weight`; barcode on variants | https://docs.salla.dev/product/product-details.md | Confirmed |
| Order data | sub_total, shipping_cost (charged to the customer), COD fee, tax, discounts, total, payment method; items have sku, qty, price ex-tax, discount, tax | https://docs.salla.dev/orders/details.md · https://docs.salla.dev/order-items/list.md | Confirmed |
| Fee / settlement data | **None found**: transactions have no fee fields; settlements API is dropshipping-only, no fees; no payout or gateway-fee endpoint | https://docs.salla.dev/transactions/details.md · https://docs.salla.dev/settlements/list.md | Confirmed (absence on read pages) |
| Webhooks | order.created/updated/cancelled/refunded…, product.* ; HMAC-SHA256 `X-Salla-Signature`; 3 retries ~5 min | https://docs.salla.dev/webhooks.md | Confirmed |
| PII in orders | customer full_name, mobile, email, city, location…; no scope excludes it | https://docs.salla.dev/orders/details.md | Confirmed (no PII-free scope: Unverified) |
| Data-use terms | No public developer agreement found; publishing requires privacy documentation | https://docs.salla.dev/playbook/launch-grow/publish-app.md | Unverified |

## 2. Amazon SP-API (developer-docs.amazon)
| Topic | Finding | Source | Confidence |
|---|---|---|---|
| Private developer | For your own company only; AUP + Data Protection Policy + security controls | https://developer-docs.amazon/sp-api/docs/register-as-a-private-developer | Confirmed |
| Public developer (multi-seller) | Live public website required; restricted roles add business verification and an architecture review | https://developer-docs.amazon/sp-api/docs/register-as-a-public-developer | Confirmed |
| Solution Provider Portal account | Gov ID, bank/card statement, **company registration number**, address, phone PIN, **video call** | https://developer-docs.amazon/sp-api/docs/onboarding-step-2-create-an-spp-account | Confirmed |
| Individual with no company | Not stated; forms assume a business | n/a | Unverified (risky) |
| Fees | Announced $1,400/yr + usage fees, then cancelled "at this time" | https://developer.amazonservices.com/cancellation-of-sp-api-fees | Confirmed (may return) |
| Sandbox | Static = fixed mocks; Finances static only; Orders/Reports no dynamic sandbox | https://developer-docs.amazon/sp-api/docs/the-selling-partner-api-sandbox | Confirmed |
| Auth | LWA tokens (1 h); IAM/SigV4 removed 2023-10-02; website authorization workflow; production needs an Appstore listing | https://developer-docs.amazon/sp-api/docs/website-authorization-workflow · https://developer-docs.amazon/sp-api/changelog/sp-api-will-no-longer-require-aws-iam-or-aws-signature-version-4 | Confirmed |
| Actual fees | Finances API (listFinancialEvents / listTransactions): per-item fees, ≤48 h lag, 180-day window; settlement report via getReports (scheduled) | https://developer-docs.amazon/sp-api/reference/listtransactions.md · https://developer-docs.amazon/sp-api/docs/report-type-values-settlement | Confirmed (fee type names: Unverified) |
| Amazon.sa | Marketplace ID A17E79C6D8DWNP, EU endpoint | https://developer-docs.amazon/sp-api/docs/marketplace-ids | Confirmed (per-API SA coverage: Highly likely) |
| Competitor pricing | getItemOffers (≤20 offers incl. SellerId, 0.5 rps), getCompetitivePricing (≤20 ASINs) | https://developer-docs.amazon/sp-api/reference/getitemoffers.md | Confirmed (for ASINs the seller doesn't sell: Unverified) |
| PII avoidance | Orders v2026-01-01 returns no buyer PII unless BUYER/RECIPIENT data is requested with restricted roles | https://developer-docs.amazon/sp-api/docs/orders-api-migration-guide | Confirmed |
| Orders v0 | Deprecated; migrate by 2027-03-27 | https://developer-docs.amazon/sp-api/changelog/new-introducing-the-orders-api-v2026-01-01 | Confirmed |

## 3. noon
| Finding | Source | Confidence |
|---|---|---|
| Official "noon API Platform" exists for sellers (catalog, orders, fulfilment, notifications) | https://support.noon.partners/portal/en/kb/articles/noon-api-platform | Highly likely (page timed out; snippet only) |
| Own offers / prices / stock via API | third-party integrator docs | Plausible |
| Fees / statements via API | n/a | Unverified |
| Competitor offers / other sellers' prices | nothing official found; "noon offers" APIs found are third-party scrapers | Unverified, likely **not offered** |
| Access limited to onboarded sellers / certified integrators | third-party index | Unverified |
**Manual follow-up needed:** log in to the noon partner help center to confirm scope.

## 4. PDPL (SDAIA)
| Finding | Source | Confidence |
|---|---|---|
| In force 14 Sep 2023; full compliance from 14 Sep 2024; regulator SDAIA (National Data Governance Platform) | https://dgp.sdaia.gov.sa/wps/wcm/connect/f579bc32-fda8-47bd-bc6f-66b8cb77985c/ENG-Guide+to+the+saudi+PDP+law+for+controllersprocessors.pdf?MOD=AJPERES | Confirmed |
| Rights: informed, access, copy (readable format), correction, destruction, withdraw consent | same | Confirmed |
| Respond within 30 days (+30 with notice); verify identity; log requests | https://sdaia.gov.sa/en/SDAIA/about/Documents/ImplementingRegulation.pdf | Confirmed |
| Breach: notify SDAIA within **72 hours** if harm is likely (Art. 24) | same | Confirmed |
| DPO only for public entities / large-scale monitoring / sensitive data core (Art. 32) | same | Confirmed (our exemption: our reading) |
| Record of processing kept for the processing period + 5 years (Art. 33) | same | Confirmed |
| National Register of Controllers: registration triggers | https://sdaia.gov.sa/Documents/TheRulesGoverningTheNationalRegisterOfControllersWithinTheKingdomPublicEN.pdf | Highly likely |
| Proposed amendments (no harm threshold for breach notification; localisation) | n/a | Unverified whether adopted |
| Transfers outside KSA: Regulation v2.0 (Aug 2024); adequacy list or safeguards (SCCs, BCRs, certification); minimum necessary; risk assessment for continuous/large-scale sensitive transfers | https://sdaia.gov.sa/Documents/RegulationonPersonalDataEN.pdf · https://dgp.sdaia.gov.sa/wps/portal/pdp/knowledgecenter/details/StandardContractualClauses/ | Confirmed |
| Non-Saudi cloud / AI hosting allowed if conditions met | same (no clause names cloud) | Highly likely |

## 5. Competition (GAC)
| Finding | Source | Confidence |
|---|---|---|
| Competition Law Art. 5 bans agreements / concerted practices that harm competition, including price fixing | https://gac.gov.sa/index_en.aspx (laws.boe.gov.sa unreachable) | Highly likely |
| GAC guideline on information exchange between competitors exists | https://gac.gov.sa/Publications_en.aspx | Highly likely (content unverified) |
| GAC paper to the OECD (2026) flags information sharing between competitors through shared platform infrastructure | https://one.oecd.org/document/DAF/COMP/WD(2026)46/en/pdf | Highly likely |
| Specific hub-and-spoke rule | none found | Unverified |

## 6. VAT (ZATCA)
| Finding | Source | Confidence |
|---|---|---|
| Standard rate 15% since 1 Jul 2020 | https://zatca.gov.sa/en/RulesRegulations/VAT/Pages/About-Vat.aspx | Confirmed |
| Mandatory registration > SAR 375,000; voluntary SAR 187,500–375,000 | https://zatca.gov.sa/en/eServices/Pages/eservices-002.aspx | Confirmed |
