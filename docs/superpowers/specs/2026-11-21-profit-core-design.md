---
type: decision
date: 2026-11-21
project: hamish
status: active
tags: [design, e-commerce, pricing, saudi, django, salla, pdpl]
version: 2 (revised after external review, 2026-11-21)
---

# Hamish (هامش): Seller Pricing Platform. Design v2

> Sources and confidence for every third-party / regulatory claim: `docs/research/2026-11-21-integrations-and-compliance.md`.
> v1 decisions not listed in the change log still stand.

## 0. Change log (v1 → v2)
| # | Change | Sections | Why |
|---|---|---|---|
| 1 | Read-only **Salla** connection added to Project 1 (products, orders); takes the integration slot | 2, 4, 5, 9, 12 | Manual entry kills retention; Salla is the fastest official path to a working demo |
| 2 | Ads cost per unit + return rate × cost per return added to the engine, examples and tests | 6 | Honest profit; these are the costs that silently flip products to a loss |
| 3 | Fee source hierarchy: actual (from store) → fee table → seller-entered, shown on every result | 6, 7 | Actuals beat tables; tables remain the fallback; never invent fees |
| 4 | Three architecture invariants (isolation, no pooling, official sources), each enforced by tests | 8 | Data safety; competition-law risk; terms-of-service risk |
| 5 | Roadmap trimmed to 4 projects; physical-shop photos and supplier side parked; positioning stated | 1, 3 | Focus; parked items are costly, unproven and two-sided |
| 6 | PDPL readiness: data inventory, transfers, privacy page, export, deletion, breach procedure, minimal collection | 10 | Required before real users; cheap to design in now |
| 7 | "Before charging anyone" gate (documentation only) | 11 | Keeps goal 2 open without building commercial features |
| 8 | Seller interview script run in parallel | 13, `docs/validation/` | Validates the product while the portfolio piece is built |
| 9 | Excel import and AI invoice reading become stretch goals | 4, 12 | Salla sync replaces most manual entry; protects the timeline |

## 1. Goals of the whole project
1. **Primary (next 12 weeks):** a polished, production-standard portfolio piece for AI & Automation roles.
2. **Secondary:** keep the door open to a real product, without building commercial features now.
When they conflict, the primary goal wins, unless the change is cheap and also helps goal 2.

**Positioning:** Hamish does not compete with global Amazon repricers. It is **Arabic-first, Saudi-VAT-correct,
multi-channel true profit** across Noon, Amazon.sa and Salla/Zid stores.

## 2. Context / intent
Saudi sellers don't know their true profit per product and channel, and they won't type and maintain costs for
dozens of products by hand. Hamish connects read-only to the seller's store, pulls products (including cost price
where the seller keeps it) and orders, and combines them with actual or table-based fees, ads and returns to show
true profit, a target price and, later, market context.

## 3. Roadmap (trimmed)
| # | Project | Status |
|---|---|---|
| 1 | **Profit core + read-only Salla connection** | This design |
| 2 | Competitor tracking via **official APIs only** (Amazon SP-API Product Pricing; noon only what its official API allows) | Planned; needs a legal entity for SP-API (see 12) |
| 3 | Price recommendations from **public market prices + the seller's own data only** (invariant 8b) | Planned |
| 4 | Auto-reprice: approval mode first, hard floors, full logging | Planned |
| — | Physical-shop price photos (old #4) | **Parked, not planned**: high cost, unproven value |
| — | Supplier / wholesaler side (old #5) | **Parked, not planned**: two-sided marketplace, cold-start problem, unproven value |

## 4. Project 1 goals
- Seller accounts, each seeing only their own data.
- **Read-only Salla connection:** OAuth (Custom Mode in development; Easy Mode required if published), sync products
  (name, sku, gtin/mpn, price, sale price, weight, **cost_price**) and orders (aggregated, see 10). Webhooks keep it
  fresh. **Never writes to the store.**
- Products with full landed cost (purchase, inbound shipping, customs, packaging, other), in any currency with a frozen rate;
  Salla `cost_price` pre-fills purchase cost and the seller confirms it.
- Per-channel listings (Amazon.sa, Noon, Salla, Zid, Shopify, physical, other) with price, fulfilment method and fee category.
- **Optional per-product ad cost per unit sold and return rate + cost per return**; actual return rate from Salla
  refunds where available.
- True profit breakdown with **fee source** label; dashboard; target-price calculator; public beginner calculator.
- Arabic + English, full RTL.
- PDPL features: privacy page, data export, account deletion (section 10).
- **Stretch (only if on schedule):** CSV/Excel import; AI invoice reading.

## 5. Non-goals (Project 1)
- No writing prices or anything else back to any store.
- No Amazon SP-API or noon API integration (Project 2).
- No competitor prices, no market aggregates, no recommendations.
- No payments, subscriptions or plans.
- No monthly overheads (subscriptions, rent). Ads and returns are included **per unit**, not per month.
- No storing of end-customer personal data from orders.

## 6. Profit engine (changed)
Pure Python, `Decimal`, halala rounding (ROUND_HALF_UP) per line.

**Inputs added:** `ad_cost_per_unit` (SAR, as paid; my assumption: treated as a final cost with no VAT adjustment,
reversible), `return_rate_pct` (0–100) and `cost_per_return` (SAR: lost fees + return shipping + unsellable share,
entered by the seller or derived later from actuals).

**Formula:**
`profit = net_revenue − referral − fixed − payment − fulfilment − fee_VAT_cost − landed_cost − own_shipping − ad_cost − q(return_rate/100 × cost_per_return)`
VAT rules are unchanged from v1 (registered: output VAT removed, input VAT recoverable; not registered: no output VAT,
VAT on fees is a cost). Margin % is of net revenue; ROI % is of landed cost.

**Breakdown shows ads and returns as separate lines**, so the seller sees exactly what flips a product to a loss.

**Fee source** (every result states one):
1. `actual`: "actual (from store)", derived from the seller's own order/settlement data for that channel.
2. `table`: "fee table (verified on YYYY-MM-DD)", from the researched fee tables.
3. `seller`: "entered by seller", from a seller override or manual fee.
Resolution per fee component: actual → seller override → table. If a component has none, it is **unknown**: the
result shows "fees incomplete" and asks the seller to enter it. Never 0 without a warning. Fee tables never contain invented
values; unknown official values are left empty.
In the target-price search only, an actual referral or payment amount per unit becomes a rate (actual ÷ listing price) so it
grows with each candidate price, still labelled `actual`. If the listing price is 0, that actual is ignored and the next source applies.

**Salla note (Confirmed absence):** Salla's API exposes no payment-gateway fee, commission or payout data, so Salla
fees come from the table or the seller. Salla orders do give actual realised prices, discounts, COD fees and refunds,
which are used as actuals.

**Worked example (example fees, not real):** price 99 SAR VAT-incl., referral 15%, fulfilment 12, costs 40/5/3/2, VAT-registered.
| Case | Profit | Margin | Target price for 20% |
|---|---|---|---|
| No ads, no returns (v1) | **9.24** | 10.73% | **113.62** |
| Ads 5.00/unit, returns 8% × 25.00 (= 2.00/unit) | **2.24** | 2.60% | **126.45** |
| Same, not VAT-registered | 11.12 | 11.23% | n/a |
Zero ads and returns must reproduce 9.24 and 113.62 exactly (tested). Numbers verified with a script on 2026-11-21.

**Target price:** ads and returns are price-independent per-unit amounts; the bisection solver is unchanged
(smallest halala price whose rounded margin or profit meets the target; `None` if unreachable).

## 7. Data model changes
- `Product`: `+ ad_cost_per_unit`, `+ return_rate_pct`, `+ cost_per_return` (all optional, default 0);
  `+ source` ("manual" | "salla") and `external_id`.
- `StoreConnection` (account-owned): provider "salla", store id/name, encrypted access + refresh tokens, expiry,
  scopes, status, last_sync_at. Refresh runs under a DB row lock (Salla refresh tokens are single-use).
- `SalesAggregate` (account-owned): product × channel × month: units, gross revenue ex-VAT, discounts, COD fees,
  refunds count, orders count. **No customer fields.**
- `ActualFeeSummary` (account-owned): product × channel × period, per-component actual amounts per unit + sample size;
  feeds the `actual` source. (Populated by Salla COD fees in Project 1; SP-API Finances in Project 2.)
- `FeeSchedule`: unchanged (source_url, verified_on, complete).

## 8. Architecture invariants (enforced by tests)
**a. Tenant isolation.** Account-owned models use a manager whose default queryset **raises** if evaluated without
`.for_account(account)`; admin and management commands use an explicit `.unscoped()`. Tests: every URL with another
account's id → 404; a test fails if any view module calls `.unscoped()`.

**b. No pooling of non-public seller data.** One seller's costs, floors, margins, private prices, sales or actual
fees are never used in any calculation, recommendation or aggregate shown to another seller. Project 3 may only use
public market prices + the seller's own data. Enforcement: services that compute for a seller take `account` and only
receive scoped querysets; a test asserts no cross-account aggregate functions exist (any `aggregate()`/`annotate()`
over account-owned models must sit behind `for_account`), plus a code-review checklist item.
*Reason:* Competition Law Art. 5 and GAC guidance on information exchange between competitors (Highly likely; see research §5).

**c. Official data sources only.** Integrations call only official APIs and permitted sources; no scraping that breaches
terms. The HTTP client for integrations has a host allowlist (`api.salla.dev`, `accounts.salla.sa` in Project 1); a test
fails on any other host. noon's official API appears to cover the seller's own catalogue/offers/orders only (Highly likely);
competitor offers are not offered (Unverified, likely not), so **Project 2 noon competitor tracking may be limited to the
seller's own offers** and is designed around that result once confirmed in the noon partner help center.

## 9. Integration choice: Salla (read-only)
Chosen over Amazon SP-API for Project 1. Full comparison in the integration recommendation. In short:
- Salla has a demo store, no documented company requirement, read scopes, `cost_price`, and 2–4 days to a working
  pull once the partner account is verified.
- SP-API has the best actual-fee data, but needs a company registration number, a video verification, a real Amazon.sa
  seller account (the sandbox is static mocks), and a public website and listing for multi-seller use.
  That's 3–8 weeks, mostly waiting, and it conflicts with goal 1.
- SP-API moves to Project 2, gated on the legal entity in section 11.

## 10. PDPL readiness (design now, light build)
**Data inventory**
| Data | Personal? | Why | Retention |
|---|---|---|---|
| Account email, name, password hash | Yes | Login, notices | While account active; deleted on account deletion |
| Login / audit logs (IP, user agent) | Yes | Security | 90 days |
| Store tokens | No (credentials) | Read-only sync | Deleted on disconnect or account deletion |
| Products, costs, listings, aggregates | No (business data) | Core service | While account active |
| Salla order payloads | **Contain customer PII** | Only to compute aggregates | **Never persisted**: customer object dropped in memory before saving; raw payloads not logged |
| Uploaded invoices (stretch) | May contain PII | Cost extraction | Deleted after extraction is applied or discarded, max 30 days |

**Cross-border transfer.** Hosting and AI providers chosen at deploy time are likely outside KSA. The Transfer Regulation
v2.0 (Aug 2024) applies once real users exist: adequacy list or safeguards (SDAIA SCCs), minimum necessary data, and a
risk assessment if large-scale. **The demo uses demo data only.**

**Build in Project 1:** privacy policy page (AR/EN); "Download my data" (JSON/ZIP of everything for the account);
"Delete my account" (confirmation, revokes store tokens, hard-deletes account data, keeps nothing but an anonymous
deletion log); `docs/security/breach-response.md` (detect → contain → assess within 24 h → notify SDAIA within 72 h if
harm is likely → notify affected users → post-mortem); record of processing in `docs/privacy/record-of-processing.md`;
minimal collection (aggregates only, no customer data).

**Needs a lawyer's confirmation before real launch:** lawful basis wording, privacy policy text, whether registration
in the National Register of Controllers applies, transfer safeguards for the chosen hosting/AI providers, whether
proposed PDPL amendments were adopted, and the DPO exemption.

## 11. Before charging anyone (gate, documentation only)
- [ ] Legal operating entity and any licensing resolved (owner: the user).
- [ ] PDPL compliance confirmed by a lawyer (section 10 list), including transfer safeguards.
- [ ] Salla partner terms, and later Amazon/noon API terms, reviewed for commercial use and data use.
- [ ] Terms of service with "estimates, not financial advice" and liability limitation wording.
- [ ] Fee tables re-verified within the last 30 days.
- [ ] Security review (tokens encrypted, backups, incident procedure tested).
No payments or subscriptions in Project 1.

## 12. Stack (unchanged unless noted)
Django 5.2 LTS + HTMX + Tailwind + PostgreSQL, Docker Compose, django-allauth, pytest, ruff, GitHub Actions.
Added: `httpx` for the Salla client (host allowlist), `cryptography` (Fernet) for token encryption, webhook HMAC
verification. Background sync: a simple management command plus a cron or scheduled job at deploy time (no Celery in P1).

## 13. Market validation (parallel)
Interview 10–15 sellers (Noon, Amazon.sa, Salla) with `docs/validation/seller-interview-script.md`; record answers in
`docs/validation/interview-log.csv`. Findings feed Project 2 scope and the commercial decision.

## 14. Anti-goals (v1, plus additions)
- Profit shown as exact: every result shows its fee source and is labelled an estimate.
- Cross-seller data visibility or pooling (invariants a, b).
- Invented fee numbers.
- Scraping or unofficial APIs (invariant c).
- Persisting end-customer personal data.
- Code the user can't explain in an interview.

## 15. Verification
Previous items plus: zero-ads/returns regression (9.24 / 113.62); ads/returns example (2.24 / 126.45); fee-source label
on every breakdown; unscoped-query guard test; host-allowlist test; Salla client tests against recorded fixtures
(no network in CI); "no PII persisted" test (an order fixture with customer data → no customer field stored anywhere);
export contains all account data; deletion leaves no account rows; manual end-to-end with a real Salla demo store.
