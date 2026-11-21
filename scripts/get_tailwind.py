"""Download the official Tailwind CSS v4 standalone CLI into bin/.

Usage:  python scripts/get_tailwind.py

Why a standalone binary: it needs no Node.js or npm. One file builds our CSS.

The version is pinned, and every download is checked against the SHA-256 hash that
Tailwind publishes for that release (sha256sums.txt on the GitHub release page).
If the hash does not match, the file is deleted and the script fails, so we never
run a binary we did not expect. bin/ is gitignored; each machine runs this once.

To upgrade: change TAILWIND_VERSION, copy the new hashes from
https://github.com/tailwindlabs/tailwindcss/releases/download/v<version>/sha256sums.txt
into SHA256 below, run the script, and rebuild the CSS.
"""

import hashlib
import platform
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

TAILWIND_VERSION = "4.3.3"

# From the release's sha256sums.txt (asset name -> SHA-256).
SHA256 = {
    "tailwindcss-linux-arm64": "55fd0b241214eff3de1e8ee4f22796662f2d2e7a49bcfca7477cfd0bac398195",
    "tailwindcss-linux-x64": "dc61b3ac6b8c9ca874c0cc4c57b2409791a64c5540404ca5f5367360babc313a",
    "tailwindcss-macos-arm64": "cdf646702987a743464dff4d9c60fd4480d1c1e73dd819a9a67f1078815dce9d",
    "tailwindcss-macos-x64": "7922e0953f2110c05976e3bf58f14e643d90427575e766b7d433f5f80cbee7e1",
    "tailwindcss-windows-x64.exe": (
        "e0e260ce048014e9268f6237ff18f8ccf02cef521cbd0ae04e82c2cdf7aa3955"
    ),
}

BIN_DIR = Path(__file__).resolve().parent.parent / "bin"


def asset_name() -> str:
    """Pick the release asset for this operating system and CPU."""
    system = platform.system()  # "Windows", "Linux" or "Darwin"
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if system == "Windows":
        return "tailwindcss-windows-x64.exe"
    if system == "Darwin":
        return f"tailwindcss-macos-{arch}"
    if system == "Linux":
        return f"tailwindcss-linux-{arch}"
    sys.exit(f"Unsupported platform: {system} {machine}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    name = asset_name()
    # Local file name has no OS suffix, so the build command is the same everywhere.
    target = BIN_DIR / ("tailwindcss.exe" if name.endswith(".exe") else "tailwindcss")
    url = (
        "https://github.com/tailwindlabs/tailwindcss/releases/download/"
        f"v{TAILWIND_VERSION}/{name}"
    )

    BIN_DIR.mkdir(exist_ok=True)
    print(f"Downloading {url}")
    urllib.request.urlretrieve(url, target)

    actual = sha256_of(target)
    if actual != SHA256[name]:
        target.unlink()
        sys.exit(f"Checksum mismatch for {name}: expected {SHA256[name]}, got {actual}")
    target.chmod(0o755)

    # Run it once to prove it works and reports the version we pinned.
    output = subprocess.run([str(target), "--help"], capture_output=True, text=True)
    text = re.sub(r"\x1b\[[0-9;]*m", "", output.stdout + output.stderr)  # drop colour codes
    banner = text.strip().splitlines()[0]
    if TAILWIND_VERSION not in banner:
        sys.exit(f"Unexpected binary output: {banner!r}")
    print(f"OK: {target} ({banner}, sha256 verified)")


if __name__ == "__main__":
    main()
