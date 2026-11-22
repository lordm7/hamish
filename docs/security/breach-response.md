---
type: note
date: 2026-11-22
project: hamish
status: active
tags: [security, privacy, pdpl]
---

# Personal data breach response procedure

Draft, pending legal review. Applies to any event where personal data held by Hamish
(seller emails, names, password hashes, security logs) or store tokens may have been
accessed, changed, lost or disclosed without authorisation.

| Role | Person | Contact |
|---|---|---|
| Incident owner | `<NAME, to be filled in>` | `<EMAIL / PHONE>` |
| Backup | `<NAME, to be filled in>` | `<EMAIL / PHONE>` |
| Legal adviser | `<NAME, to be filled in>` | `<EMAIL / PHONE>` |

## 1. Detect
- Sources: host and database alerts, error monitoring, unusual sign-ins in the security
  logs, a report from a seller, Salla or a researcher.
- Anyone who suspects a breach tells the incident owner immediately. Record the time
  it was first noticed.

## 2. Contain (immediately)
- Revoke what may be exposed: rotate `SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, database
  credentials and the Salla client secret / webhook secret as relevant.
- If store tokens may be exposed, disconnect the affected stores (tokens cleared) and tell
  Salla; sellers reconnect afterwards.
- Take the affected component offline if needed; keep logs and a database snapshot as
  evidence (do not delete anything).

## 3. Assess (within 24 hours)
Write down: what happened, when, which systems, which data types, how many accounts, whether
the data was encrypted or hashed, whether it is still exposed, and whether harm to
people is likely (identity misuse, financial loss, account takeover).
Hamish stores no shop-customer personal data, which usually limits the impact.

## 4. Notify the regulator (within 72 hours, if harm is likely)
- Notify SDAIA (the Saudi Data and AI Authority) within 72 hours of becoming aware, when
  the breach is likely to harm the data subjects or their rights. Confirm the current
  channel and form with the legal adviser.
- Include: nature of the breach, categories and approximate number of people affected,
  likely consequences, measures taken, and the contact person above.
- If notification is not required, record the reasoning in the incident log.

## 5. Notify affected users
- When harm is likely, email each affected seller without undue delay in Arabic and English: what
  happened, what data, what we did, what they should do (change password, reconnect the store),
  and the contact above.

## 6. Post-mortem (within 14 days)
- Timeline, root cause, what worked, what did not, and fixes with owners and dates.
- Update this procedure, the record of processing (`docs/privacy/record-of-processing.md`)
  and the deploy checklist when needed.
- Keep the incident log for at least 2 years.
