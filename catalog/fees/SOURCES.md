# Fee data sources

Every number in `catalog/fees/*.json` comes from an official page listed here. Nothing is
estimated, averaged or taken from blogs or third-party calculators. Where a page gives a
price-tiered rate or no number, the value is `null` (referral) or the schedule is
`complete=false` with the reason in `notes`. Load with
`python -m uv run python manage.py load_fees` (idempotent). All amounts are ex-VAT SAR;
percentages are fractions (0.15 = 15%).

## Declared gaps (`gaps`)
Each row lists in `gaps` the fees that are unknown AND that a seller can supply as their
own rate (Settings → "Your own fee rates"): any of `"referral"`, `"payment"`, `"fixed"`.
Hamish never guesses this from null values. A gap counts as unknown on every profit card
(even when the stored number is 0, as for zid's fixed fee, whose column cannot be null).
An incomplete row becomes complete for a seller only when their override (or their real
fees) covers every gap. Rows:
- other `["referral", "payment", "fixed"]` (no fee table at all; see the table below).
- salla `["payment"]`; shopify `["referral", "payment"]`; zid `["referral", "payment", "fixed"]`
  (the "+ 1 SAR" per transaction).
- amazon_sa and noon rows with a price- or brand-tiered referral: `["referral"]`.
- noon furniture, phones_tablets and large_appliances are tiered AND marked "Some
  exceptions apply": also `["referral"]` only, because the exceptions concern the referral
  rate, which the seller then supplies for their own products.
- The other noon "Some exceptions apply" rows (apparel_footwear, televisions,
  laptops_desktops fbn/fbp, headphones, ar_vr, vg_consoles, stationery_office) have a
  rate but unreviewed exceptions: `gaps` is empty on purpose, so they stay incomplete
  whatever the seller enters. `tests/catalog/test_fee_data.py` keeps this list.

| Channel | What was found | URL | Checked | Gaps |
|---|---|---|---|---|
| amazon_sa | Referral: 29 flat categories + "All other categories" 10% (min 1 SAR). Fees stated as excluding VAT. | https://sell.amazon.sa/pricing (and /en/pricing) | 2026-11-21 | 10 categories price-tiered or contradictory: referral left null (baby, beauty, electronics_accessories, furniture, grocery, health_personal_care, jewelry, personal_care_appliances, watches, wireless; Arabic vs English page disagree for wireless). **FBA fees not loaded**: the table (effective 1 Aug 2025, from 5.5 SAR) has two prices per size band depending on selling price below/above 25 SAR, which our band table (weight + size only) cannot hold. The Easy Ship section says "5% VAT", conflicting with Saudi 15%: likely copy carried over from the UAE page; the fee overview says fees exclude VAT; it affects no loaded number (noted once, on the default row). No referral effective date is stated. Subscription amount not stated. |
| noon | Referral: 43 flat categories + default 14% (min 1 SAR), effective 1 Sep 2025, "All fees are exclusive of VAT". Where FBN and FBP differ, separate `fbn` / `fbp` rows. | https://supportagent.noon.partners/portal/en/kb/articles/fulfilled-by-noon-fbn-fees-in-ksa and https://supportagent.noon.partners/portal/en/kb/articles/fulfilled-by-partner-fbp-fees-in-ksa | 2026-11-21 | 17 categories price- or brand-tiered: referral null. 10 rows the pages mark "Some exceptions apply" (apparel/footwear, furniture, televisions, phones/tablets, laptops/desktops, headphones, AR/VR, large appliances, VG consoles, stationery) are `complete=false`; the exceptions sheet was not reviewed. **FBN outbound fees not loaded** (two prices per size band by ASP below/above 25 SAR). **FBP direct-ship fees not loaded** (per shipment, pickup vs drop-off, not per weight band of one unit). Storage, return admin (lesser of 15 SAR or 20% of referral), order cancellation not modelled. Brand/PST exceptions sheet not reviewed. |
| salla | Basic plan: "no commissions" (referral 0). Plans page: Plus SAR 990/yr, Pro SAR 2,990/yr. | https://help.salla.sa/en/article/store-plans-choose-the-right-plan-for-your-business-1/glmfvz0wf6rvd9wiczinecb1 ; https://salla.com/en/plans | 2026-11-21 | Payment gateway rates (mada, Visa...) not published on any page we could read. `payment_pct` null (unknown); schedule incomplete. |
| zid | Growth plan transaction fees 1% + 1 SAR, 2.3% + 1 SAR, "based on the card used", 3.3% + 1 SAR (ex-VAT, no setup/monthly charge); Zid Pay terms: mada fee capped at SAR 200. | https://zid.sa/en/solutions/payments ; https://zid.sa/en/legal/zidpay-terms-conditions-sa | 2026-11-21 | Page does not label which rate is mada or credit card, so nothing is mapped; other plans not shown. `referral_pct` and `payment_pct` null (unknown), incomplete. |
| shopify | Third-party provider fees per plan: Basic 2%, Grow 1%, Advanced 0.6%, Plus 0.2%; Shopify Payments 3.9% (international context) + 1.5% currency conversion. | https://www.shopify.com/sa/pricing ; https://www.shopify.com/sa/international/pricing | 2026-11-21 | Plans in USD only; rate depends on plan and provider, so nothing is mapped. `referral_pct` and `payment_pct` null (unknown), incomplete. |
| physical | No platform fees; seller enters own costs. Its zero fees resolve as "none" ("Not charged"), not as a fee-table value; a card-terminal rate can be entered as the seller's own payment rate. | none (by design) | 2026-11-21 | none |
| other | No fee table: Hamish does not know which marketplace this is. The zeros are placeholders; `complete=false`, gaps `["referral", "payment", "fixed"]`, so the fees show as unknown until the seller enters an "All categories" rate in Settings. | none (by design) | 2026-11-21 | `["referral", "payment", "fixed"]` |

## Fulfilment bands and the price split (Task 4)
The mechanism is built: a band in the JSON may carry `min_price` (exclusive) and
`max_price` (inclusive), VAT-inclusive SAR, e.g. `"max_price": "25"` for "up to 25 SAR"
and `"min_price": "25"` for "above 25 SAR". The engine picks the cheapest band that fits
weight, longest side AND the listing price; the target-price solver re-picks per candidate
price. `load_fees` reads both fields (absent = open-ended).

**No fulfilment values were loaded in this task.** The official tables are not verified in
our data, so nothing is invented:
| Table | Status | Needs |
|---|---|---|
| Amazon.sa FBA fulfilment (2 prices per size band, split at 25 SAR) | NOT loaded: stays "unknown" | Official Seller Central / sell.amazon.sa fee table, read in full: size tiers (weight + longest side), both prices, source_url, verified date |
| noon FBN outbound (2 prices per size band by ASP, split at 25 SAR) | NOT loaded: stays "unknown" | The official FBN fees page: every size tier with both prices |
| noon FBP direct-ship | NOT loaded: stays "unknown" (FBP is a selectable fulfilment choice) | Official FBP fee page; fees are per shipment (pickup vs drop-off), so they may not fit a per-unit weight band |

To add one: put the bands (with `min_price` / `max_price`) on the channel's `fba` / `fbn` /
`fbp` row in the JSON together with `source_url` and `verified_on`, then run `load_fees`.
`tests/catalog/test_fee_data.py` checks that every band row has a source and date. Any
band numbers in tests are marked EXAMPLE values and are not fee data.

Pages we tried that timed out or needed JavaScript/login: support.noon.partners and
help.noon.partners (mirror at supportagent.noon.partners worked), zid.sa/en/pricing2,
Seller Central (login-gated, not attempted).
