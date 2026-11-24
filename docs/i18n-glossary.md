# Arabic Translation Glossary

Fixed term list for Hamish UI translations. Formal Modern Standard Arabic,
short UI wording. The seller is addressed in the singular masculine/neutral
imperative (the standard in Saudi apps).

| English                  | Arabic                             |
| ------------------------ | ---------------------------------- |
| Profit                   | الربح                              |
| Margin                   | هامش الربح                         |
| Return on cost           | العائد على التكلفة                 |
| Referral fee             | عمولة البيع                        |
| Fulfilment fee           | رسوم التوصيل والتخزين              |
| Payment fee              | رسوم الدفع                         |
| Landed cost              | التكلفة الواصلة                    |
| Estimate                 | تقديري                             |
| at most                  | بحد أقصى                           |
| Fees unknown             | رسوم غير معروفة                    |
| Cost missing             | التكلفة ناقصة                      |
| Thin margin              | هامش ضعيف                          |
| Loss                     | خسارة                              |
| Profitable               | مربح                               |
| VAT-registered           | مسجّل في ضريبة القيمة المضافة      |
| Listing                  | عرض البيع                          |
| Channel                  | قناة البيع                         |
| Target price             | السعر المستهدف                     |
| Market check             | فحص السوق                          |
| Competitor               | المنافس                            |

## Conventions

- Product names, brand names (Amazon.sa, noon, Salla, Zid, Shopify) and
  technical terms (SKU, ASIN, FBA, FBN, FBP, VAT, SAR) stay in English/Latin.
- Numbers and currency amounts render left-to-right inside `.money` or `<bdi>`.
- Arabic-Indic digits are accepted in form inputs (MoneyField handles this).
- Market verdict "Losing" (no profit at the cheapest competitor's price) = **تخسر بسعر المنافس**, never خسارة: خسارة is the "Loss" status badge, and both badges sit side by side on the dashboard.
