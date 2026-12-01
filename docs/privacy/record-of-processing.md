---
type: note
date: 2026-12-01
project: hamish
status: active
tags: [privacy, pdpl]
---

# Record of processing

Draft, pending legal review. Source: design spec section 10
(`docs/superpowers/specs/2026-11-21-profit-core-design.md`). Controller: `<LEGAL ENTITY, to be
filled in>`. Contact: `<EMAIL>`.

| Data | Personal? | Purpose | Retention | Recipients | Transfer outside KSA |
|---|---|---|---|---|---|
| Account email, name, password hash | Yes | Sign in, account notices | While the account is active; deleted on account deletion | Render (app), Neon (database), Google Gmail (notices) | Yes: Germany (Frankfurt); Render, Neon and Google are US companies |
| Security logs (IP, user agent) | Yes | Protect accounts | 90 days | Hosting provider | Yes, as above |
| Store tokens (Salla) | No (credentials), stored encrypted | Read-only sync of products and orders | Deleted on disconnect or account deletion | Hosting provider; sent only to Salla | Yes, as above |
| Products, costs, listings, fee rates, sales aggregates | No (business data) | Core service: profit calculation | While the account is active; deleted on account deletion | Hosting provider | Yes, as above |
| Salla order data | Contains customer PII at source | Only to compute order lines (product, quantity, price) | Customer data is never persisted: dropped in memory before saving; raw payloads are not logged | None | No storage, so none |
| Uploaded invoices (planned, not built) | May contain PII | Cost extraction | Deleted once applied or discarded, at most 30 days | AI provider (to be chosen) | Possible: needs a no-training paid provider before real invoices |
| Market check search query | No (public product identity only) | Find competitor offers for the seller's products | Not stored by Hamish; offers found are kept per account until the product or account is deleted | Google (Gemini API with Google Search grounding) | Yes: Google processes it outside KSA |
| Anonymous deletion log | No (counts only) | Show that deletions work | Kept | None | n/a |

## Market check (what is sent to Google)
Only the product's public identity: Arabic name, English name, brand, model number and barcode.
Never costs, prices, margins, sales, SKU, store data or anything about customers or the seller.
That is public catalogue information, not personal or private business data. Limits: free tier
of the Gemini API; Google may use free-tier content to improve its products, which is acceptable
only because nothing sent is private. Moving to the paid tier (no-training terms) is a config
change. Demo accounts never call Google. The API key travels in a request header, never in a URL
or a log.

## Rights handling
- Access and portability: "Download my data" in Settings (ZIP of JSON files).
- Erasure: "Delete my account" in Settings (hard delete, anonymous log only).

## Transfers
Production (live since 2026-11-30, https://hamish.onrender.com). Listed on the public privacy page.

| Provider | Role | Data location | Receives |
|---|---|---|---|
| Render (Render Services, Inc., US) | Runs the web app (Docker) | Frankfurt, Germany | Everything in transit while serving requests; request logs (IP, user agent) |
| Neon (Neon, Inc., US) on AWS eu-central-1 | PostgreSQL database | Frankfurt, Germany | All stored data in the table above |
| Google (Gmail SMTP) | Sends account emails | Google infrastructure (outside KSA) | Recipient email address and message text |
| Google (Gemini API) | Market check, only when `MARKET_PROVIDER=gemini` (production uses `fake`, so off today) | Outside KSA | Public product identity only (see above) |

GitHub holds the source code only, no user data. Safeguards: relying on each provider's standard
data protection terms (DPAs) for now. Before public launch: check the SDAIA Transfer Regulation
(adequacy or safeguards such as SDAIA standard contractual clauses), transfer only the minimum,
and run a risk assessment if large scale. The demo accounts hold demo data only.

## Open items for a lawyer
Lawful-basis wording, privacy policy text, National Register of Controllers registration, transfer
safeguards for the chosen providers, whether the proposed PDPL amendments were adopted, and the DPO exemption.
