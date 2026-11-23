---
type: note
date: 2026-11-22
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
| Account email, name, password hash | Yes | Sign in, account notices | While the account is active; deleted on account deletion | Hosting provider (database), email provider (notices) | Possible: depends on the providers chosen at deploy time |
| Security logs (IP, user agent) | Yes | Protect accounts | 90 days | Hosting provider | Possible, as above |
| Store tokens (Salla) | No (credentials), stored encrypted | Read-only sync of products and orders | Deleted on disconnect or account deletion | Hosting provider; sent only to Salla | Possible, as above |
| Products, costs, listings, fee rates, sales aggregates | No (business data) | Core service: profit calculation | While the account is active; deleted on account deletion | Hosting provider | Possible, as above |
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
Hosting and email providers are chosen at deploy time and may be outside Saudi Arabia. Before real
users join: check the SDAIA Transfer Regulation (adequacy or safeguards such as SDAIA standard
contractual clauses), transfer only the minimum, and run a risk assessment if large scale.
The demo uses demo data only.

## Open items for a lawyer
Lawful-basis wording, privacy policy text, National Register of Controllers registration, transfer
safeguards for the chosen providers, whether the proposed PDPL amendments were adopted, and the DPO exemption.
