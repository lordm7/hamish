"""Text helpers shared by the product search and the product file import (pure Python).

Arabic is often typed with different letter forms for the same word: أ, إ and آ are
all "alef", ة and ه are often confused, and ى and ي are often confused. `fold_arabic`
maps all of them to one form, so a search for "احمد" also finds "أحمد". Both sides
(the stored name and the search text) go through the same folding, so they match.
"""

import re

# Letter forms that sellers mix up, mapped to one form. The two strings have the same
# length: character i of ARABIC_FROM becomes character i of ARABIC_TO.
ARABIC_FROM = "أإآىة"
ARABIC_TO = "ااايه"
_FOLD_TABLE = str.maketrans(ARABIC_FROM, ARABIC_TO)


def fold_arabic(text):
    """Return `text` in lower case with the Arabic letter forms above made the same.

    Used for matching only. Never store or display the folded text.
    """
    return (text or "").lower().translate(_FOLD_TABLE)


def normalize_header(text):
    """A column header in a canonical form: folded, lower case, single spaces, no '*'.

    "Amazon  ASIN *", "amazon_asin" and "Amazon ASIN" all become "amazon asin".
    """
    cleaned = fold_arabic(text).replace("*", " ").replace("_", " ")
    return re.sub(r"\s+", " ", cleaned).strip()
