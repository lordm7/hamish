"""Compile a .po translation file into a .mo file without GNU gettext.

Usage (from the repo root):
    python scripts/compile_po.py locale/ar/LC_MESSAGES/django.po locale/ar/LC_MESSAGES/django.mo

Why: gettext is not installed on the Windows dev PC. This does what msgfmt does for our
files: it reads msgid / msgid_plural / msgstr / msgstr[n] entries (multi-line strings
too), skips fuzzy and untranslated entries, and writes the binary .mo format, including
the hash table, so the output matches GNU msgfmt byte for byte.
Like msgfmt, it leaves the POT-Creation-Date line out of the header.
"""

import ast
import struct
import sys

NUL = "\x00"


def parse(path):
    """Read a .po file into {key: translation} (both as bytes, in .mo form)."""
    entries = {}
    state = None  # the keyword whose (multi-line) string we are reading
    cur = {}
    fuzzy = False

    def flush():
        nonlocal cur, fuzzy
        if "msgid" in cur and not fuzzy:
            msgid = cur["msgid"]
            if "msgctxt" in cur:
                msgid = cur["msgctxt"] + "\x04" + msgid
            if "msgid_plural" in cur:
                # .mo form of a plural entry: "singular NUL plural" -> "form0 NUL form1 ..."
                key = msgid + NUL + cur["msgid_plural"]
                forms = sorted(k for k in cur if k.startswith("msgstr["))
                val = NUL.join(cur[k] for k in forms)
            else:
                key = msgid
                val = cur.get("msgstr", "")
            if key == "":  # the header: msgfmt drops the POT-Creation-Date line
                val = "".join(
                    line + "\n" for line in val.splitlines()
                    if not line.startswith("POT-Creation-Date")
                )
            if val.replace(NUL, "") or key == "":  # untranslated entries are left out
                entries[key.encode("utf-8")] = val.encode("utf-8")
        cur = {}
        fuzzy = False

    with open(path, encoding="utf-8") as po:
        for raw in po:
            line = raw.strip()
            if not line:
                flush()
                state = None
            elif line.startswith("#"):
                if line.startswith("#,") and "fuzzy" in line:
                    fuzzy = True
            elif line.startswith('"'):  # continuation of the previous string
                cur[state] += ast.literal_eval(line)
            else:
                word, _, rest = line.partition(" ")
                if word == "msgid" and "msgid" in cur:
                    flush()
                state = word
                cur[state] = ast.literal_eval(rest)
    flush()
    return entries


def hashpjw(key):
    """The string hash GNU msgfmt uses for the .mo hash table (up to the first NUL)."""
    value = 0
    for byte in key.split(b"\x00")[0]:
        value = ((value << 4) + byte) & 0xFFFFFFFF
        high = value & 0xF0000000
        if high:
            value ^= high >> 24
            value ^= high
    return value


def next_prime(number):
    """Smallest odd prime >= number (the hash table size, as msgfmt chooses it)."""
    number |= 1
    while any(number % d == 0 for d in range(3, int(number ** 0.5) + 1, 2)):
        number += 2
    return number


def write(entries, out):
    """Write the binary .mo file: header, two offset tables, hash table, then the strings."""
    keys = sorted(entries)
    n = len(keys)
    ids = b""
    strs = b""
    offsets = []
    for k in keys:
        offsets.append((len(ids), len(k), len(strs), len(entries[k])))
        ids += k + b"\x00"
        strs += entries[k] + b"\x00"

    # Hash table (open addressing); a slot holds entry index + 1, 0 means empty.
    size = next_prime(n * 4 // 3)
    table = [0] * size
    for index, k in enumerate(keys):
        value = hashpjw(k)
        slot = value % size
        step = 1 + value % (size - 2)
        while table[slot]:
            slot = (slot + step) % size
        table[slot] = index + 1

    orig_table = 7 * 4
    trans_table = orig_table + n * 8
    hash_table = trans_table + n * 8
    keystart = hash_table + size * 4
    valuestart = keystart + len(ids)
    koffsets = []
    voffsets = []
    for o1, l1, o2, l2 in offsets:
        koffsets += [l1, o1 + keystart]
        voffsets += [l2, o2 + valuestart]
    data = struct.pack("Iiiiiii", 0x950412DE, 0, n, orig_table, trans_table, size, hash_table)
    data += struct.pack(f"{len(koffsets)}i", *koffsets)
    data += struct.pack(f"{len(voffsets)}i", *voffsets)
    data += struct.pack(f"{size}I", *table)
    data += ids + strs
    with open(out, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    write(parse(sys.argv[1]), sys.argv[2])
