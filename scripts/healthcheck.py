"""Docker HEALTHCHECK: exit 0 if /healthz answers 200, else 1.

Django rejects requests whose Host header is not in ALLOWED_HOSTS, so the check sends the
first real host from that variable (falling back to localhost for local runs).
"""

import os
import sys
import urllib.request

hosts = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",")]
host = next((h for h in hosts if h and not h.startswith(".") and h != "*"), "localhost")
request = urllib.request.Request(
    f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/healthz", headers={"Host": host}
)
try:
    ok = urllib.request.urlopen(request, timeout=3).status == 200
except OSError:  # connection refused, timeout or an HTTP error status
    ok = False
sys.exit(0 if ok else 1)
