---
type: decision
date: 2026-11-23
project: hamish
status: active
tags: [design, market-check, competitor-prices, gemini, ai]
---
# Market check: AI competitor price search — design

Status: draft for the user's review. Builds on `2026-11-21-profit-core-design.md` (its invariants still hold).

## 1. Intent and why
Hamish should be worth using for **every** Saudi seller, new or established, whatever platform they sell on
(Amazon.sa, noon, Salla, Zid, Shopify, Instagram, TikTok...). Saudi buyers compare every site and buy the cheapest,
so a seller needs to know **what competitors charge for the same product, and whether they can still make a
profit at that price**. Nobody joins those two things for Saudi sellers today; Hamish already has the true-profit
half.

Constraints from the user: **built and run for free** (no company, no paid API). If it goes live and earns,
paying for more capacity must be a config change. Either way it is a portfolio piece for AI & Automation roles,
so the AI part should be real, explainable and honest.

Feature name: **Market check** (Arabic: add a fixed term to `docs/i18n-glossary.md`).

## 2. What the seller gets
1. **On-demand check**: a "Check market prices" button on a product page.
2. **Weekly check**: every product is re-checked about once a week, automatically.
3. **Match review ("Is this your product?")**: Hamish finds candidate competitor offers; the seller answers
   Yes or No once per offer. Yes = confirmed, followed on every later check. No = blocked for that product, never
   suggested again. Pending candidates are shown as "awaiting your review" and **never count** toward a verdict.
4. **A verdict per listing**, judged against the **cheapest confirmed competitor price on any platform**
   (user's ruling: Saudi buyers hunt the cheapest across sites):

   | Verdict | Condition | Message (gist) |
   |---|---|---|
   | Best price | listing price <= cheapest competitor | "You have the best price." + headroom: "next seller is at 124; you could charge up to 123 and still be cheapest (+8 SAR per sale)" |
   | Cheaper competitor | competitor cheaper; at that price margin >= target | "TechZone sells at 99. At 99 your profit is 14 SAR (21%). Change your price?" |
   | Squeezed | at competitor price: profit > 0 but margin < target | "At 99 your margin is only 6%. You can't win on price here without cutting costs." |
   | Losing | at competitor price: profit <= 0 | "At 99 you lose 4 SAR per sale." |
   | No market data | no confirmed, fresh competitor price | "No confirmed competitor prices yet." |

   Profit at any price comes from the existing engine with **that listing's own channel fees** (a noon listing
   uses noon fees). Target margin = the existing `Account.target_margin_pct`.
5. **"Fix it or not"**: "Yes" updates the price stored in Hamish for that listing in one click, re-runs the
   profit card, and reminds the seller to change the price on the platform themselves. "No" dismisses the alert
   until the cheapest confirmed competitor price drops below the price it was dismissed at.
6. **Notifications**: an in-app bell with a count (matches to review + active price alerts), and an optional
   **weekly email summary** (X best price / Y cheaper competitor / Z squeezed / W losing, N matches waiting).
   Opt-out in settings (default on).

Sketch (product page section):
```
Market check · last checked 23 Nov (Google search)          [Check now]
  Is this your product?
    noon · TechZone · 115 SAR · [open]             [Yes] [No]
  Confirmed competitors
    noon        TechZone      99 SAR  [open]  seen 23 Nov
    Amazon.sa   GadgetHub    124 SAR  [open]  seen 23 Nov
  Your noon listing (129 SAR): ⚠ Cheaper competitor
    At 99 SAR your profit would be 14.10 SAR (21%).   [Set price to 99] [Not now]
```

## 3. Goals, non-goals, anti-goals
**Goals**
- On-demand + weekly market checks for every product, on the free Gemini tier.
- Seller-confirmed matches; verdicts from the real engine and the seller's real fees.
- Clear, honest labelling: every competitor price shows its source link and the date it was seen.
- Works in the demo without a key (fake provider + seeded offers), and tests never touch the network.

**Non-goals**
- No writing prices to any store (still read-only; auto-reprice is a later project).
- No scraping or opening competitor pages ourselves; no Amazon SP-API; no paid scraping services.
- No Instagram/TikTok "price in DM" prices (if Google can't see it, we don't have it; say so).
- No delivery-fee-inclusive comparisons: prices are compared as shown; the page says "delivery not included".
- No price-history charts in this round (history is stored, charting comes later).
- New Instagram/TikTok sales *channels* with their own fees (payment links, COD, couriers) are a separate,
  later item, not part of this feature.

**Anti-goals (failure even if it "works")**
- Suggesting a price that loses money. Hamish only suggests a profitable price; if none exists it says so.
- Showing an unconfirmed or unverifiable price as fact, or a price the AI made up.
- Sending the seller's private data (costs, margins, own prices, sales) to Google.
- Silently blowing through the free quota, or any surprise bill.

## 4. Constraints
- Invariant 8c (official sources only): the only new outbound host is the Gemini API
  (`generativelanguage.googleapis.com`), called through the existing allowlisted httpx client
  (`integrations/http.py`, its allowlist test updated). Google does the searching; Hamish never fetches
  competitor pages.
- Invariant 8b (no pooling): competitor offers are stored per account. Even if two sellers sell the same
  product, one seller's confirmations/rejections are never used for another. (Public prices only; no
  cross-account aggregates.)
- Invariant 8a (isolation): all new models are `AccountOwned` with `for_account(...)` managers.
- What is sent to Google: only public product identifiers (name ar/en, brand, model number, barcode). Never
  costs, the seller's price, margins or sales. The free tier may use prompts for training; that is acceptable
  only because nothing private is sent. Add this to `docs/privacy/record-of-processing.md`.
- Free-tier limits are small and unclear (secondary sources: ~500 grounded requests/day on Gemini 2.5 Flash,
  possibly far less for new keys; newer models have no free grounding). Everything runs under a **daily search
  budget** read from settings.
- Shelf prices (competitors' and the seller's listing price) are VAT-inclusive, so they compare like with like.
- Only SAR offers are kept; anything else is dropped.
- Honest-figures rule: if the listing's profit is "at most" (fees unknown / cost missing), the verdict says so
  (muted, "Fees unknown"/"Cost missing" badge), never a green "Best price" claim about profit.
- Plain, well-commented code the user can explain in interviews.

## 5. Approaches considered
- **A. Gemini with Google Search grounding, one call (CHOSEN by the user).** One request per product with the
  Google Search tool on; Gemini returns a list of offers (store, platform, title, price, link) and Google returns
  the grounding sources it actually used. Guard: keep only offers whose link matches a grounding source;
  the seller's Yes/No is the second guard. Pros: one vendor/key, least code, a real "AI agent" story. Cons:
  uses the scarce free search allowance; prices can be days old.
- **B. Separate search API for links/snippets + Gemini (no search) to extract.** Easier to verify (price must
  appear in a snippet), bigger free allowance for plain Gemini. Rejected for now: two vendors/keys, more code,
  free search APIs are shrinking (Google's own JSON search API is closed to new users), snippets often lack the
  price. The provider interface keeps B possible later.
- **Ruled out:** reading competitor pages ourselves (scraping; breaks Amazon/noon terms and invariant 8c);
  Google Shopping data (no public API for other sellers' offers).

## 6. Decided design (the "how" as agreed)
**Swappable provider (`ai/` app, planned in CLAUDE.md).** An interface like
`OfferSearchProvider.search(query) -> SearchResult(offers, sources, raw_queries)` with:
- `GeminiSearchProvider` (plain REST over the allowlisted httpx client, not the Google SDK, so the host
  allowlist and tests stay in our hands);
- `FakeOfferProvider` (deterministic, for tests and the demo).
Chosen via settings/env (`MARKET_PROVIDER=gemini|fake`, `GEMINI_API_KEY`, `GEMINI_MODEL`). No key in
development → fake provider, with a visible "demo data" label.

**Query.** Built from the product's public identifiers: `name_ar`, `name_en`, `brand`, `model_number`,
`barcode`. The prompt asks for offers **in Saudi Arabia, in SAR, for exactly this product** (not bundles,
used, or other variants), returned as JSON.

**Validation (in our code, not trusted to the model).** Each returned offer must have: an http(s) link whose
site matches one of the grounding sources returned with that response; price > 0; currency SAR. Offers that
fail are dropped and counted (shown in the admin/check log, not to the seller). Duplicates (same normalised
link) merge. Platform is derived from the link's domain (amazon.sa, noon.com, salla stores, zid, shopify,
instagram, tiktok, other web).

**Data (all `AccountOwned`):**
- `CompetitorOffer`: product, normalised URL, domain, platform, store name, title, status
  (pending / confirmed / rejected), first seen, last seen, latest price. Unique per (account, product, URL).
  Rejected rows are kept so the offer is never suggested again.
- `OfferPrice`: offer, price (SAR), seen at. One row per check that saw it (history for later charts).
- `MarketCheck`: product, trigger (manual / weekly), status (done / failed / skipped-budget), timestamps,
  counts (found / kept / dropped), provider + model, error code. No raw model output stored.
- A way to remember a dismissed price alert per listing (the cheapest price at dismissal).
- A global daily search counter (not account data) for the budget.

**Freshness.** A confirmed offer counts toward the verdict only if seen within the last 14 days; older ones
show as "not seen recently" and are ignored.

**Verdict logic** is pure Python (no Django), next to `pricing/status.py`, so it is unit-testable and shared by
the product page, dashboard and email. Headroom ("charge up to next-cheapest - 1 SAR") is shown only when the
seller is already cheapest and fees are known.

**Budget and scheduling.**
- `MARKET_SEARCH_DAILY_LIMIT` (default 20, conservative until the real key's limit is known) and
  `MARKET_MANUAL_PER_ACCOUNT_DAILY` (default 3).
- On-demand: runs inline in the request with a loading indicator (no worker on free hosts; same choice as
  inline webhooks), timeout ~30 s. If the budget is spent: "Daily search limit reached. Next check tomorrow."
- Weekly: `manage.py run_market_checks` runs **daily** from a GitHub Actions workflow (like `sync-stores.yml`).
  Each run picks products whose last check is older than 7 days, oldest first, rotating across accounts for
  fairness, and stops at the remaining daily budget. With a small budget the "weekly" cycle stretches; the
  product page shows the real last-checked date.
- Manual checks are taken from the same daily budget first-come; the weekly job uses what is left.

**UI.**
- Product page: "Market check" section (sketch above), HTMX like the other sections.
- Dashboard: a market-verdict column + filter, using the same badge style (colour + icon + word).
- Navigation: bell with count, linking to a "Market" page listing matches to review and active alerts.
- Settings: weekly email on/off.
- Every string translated; RTL; amounts through `partials/amount.html`.

**Email.** Weekly summary via the existing email backend (`EMAIL_URL`; Resend in production, console in dev).

**Demo.** `seed_demo` gives demo sellers ready-made competitor offers (a mix of confirmed and pending, and every
verdict), using the fake provider; it never calls Gemini.

**Testing.** No network in tests. Recorded sample Gemini responses (fixtures) test parsing + validation;
fake provider tests the flow; pure tests for the verdict table; isolation tests for every new URL; allowlist
test updated; budget tests (limit reached, per-account manual limit, fairness order).

## 6b. Calls made after the builder check (Claude's calls, for the user to check)
- **Demo accounts never call Gemini**, even on a deployed site with a real key: products of demo accounts
  always use the fake provider (provider chosen per account, like `StoreConnection.is_demo` for Salla), so
  portfolio visitors can't spend the real budget and junk results never sit under a "Google search" label.
- **Weekly job selection**: skips products with no listings (no verdict possible) and accounts with no
  verified email or no login in the last 60 days. Products with only a name are still checked, after those with
  brand / model number / barcode. Accounts rotate for fairness.
- **Alerts**: Cheaper competitor, Squeezed and Losing all count in the bell and all can be dismissed with the
  same rule (comes back only if the cheapest confirmed price drops below the price at dismissal). Only Cheaper
  competitor has a "Set price" button.
- **"At most" profit (fees unknown / cost missing)**: Losing and Squeezed stay valid (the real profit can only be
  lower). Best price shows the price fact only, no profit/headroom claim. Cheaper competitor is shown muted with
  "Can't confirm your profit at this price: add the missing fees/cost", and **no Set-price button**.
- **Threshold**: Squeezed uses `target_margin_pct` (as agreed in the conversation), not `thin_margin_pct`. The
  copy names it: "below your target margin (20%)".
- **Salla-synced listings**: the Set-price reminder says the nightly Salla sync will overwrite the Hamish price
  unless the seller also changes it on Salla.

## 6c. If free Gemini search doesn't work (user's ruling, 2026-11-23)
The user has no Gemini key yet. Build the whole feature first on the fake provider (labelled "demo data").
The Task 0 spike runs once the user has a key. If it shows free grounded search is unavailable, near zero, or
too unreliable to parse: **keep the fake provider for the demo and leave the Gemini provider behind config**,
to be switched on later with a key or budget that allows it. Do not build approach B. So the spike is no longer
a blocker: the plan starts with the provider interface + fake provider, and the real Gemini provider is a late,
self-contained task.

## 7. Left to the builder
- **Gemini spike with the user's real key (when the key exists; not a blocker, see 6c):** confirm the model name and the project's
  real free limits (AI Studio shows them); the response shape (grounding chunks often carry a Google redirect
  link plus the site's domain as the title, so link-to-source matching may have to be by domain); whether
  JSON-in-text is reliable on the free model (structured output + search together may only be supported on
  Gemini 3, which may not be free), and the prompt wording. Adjust the validation rule to what the API really
  returns, keeping its intent: no offer without a matching grounding source.
- Exact model fields, URL names, template layout, prompt text.
- How the "Market" page and the bell are laid out, within the existing design system.
- Plan size and task order (suggested order: provider interface + fake provider → models + budget → manual
  check + review UI → verdict + fix-it → weekly job + email → dashboard → demo + docs → Gemini provider +
  validation, using the spike once the key exists).
