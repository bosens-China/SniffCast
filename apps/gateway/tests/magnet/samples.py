"""Shared magnet links and hashes."""

import base64

SAMPLE_HEX_HASH = "0123456789abcdef0123456789abcdef01234567"
SAMPLE_B32_HASH = base64.b32encode(bytes.fromhex(SAMPLE_HEX_HASH)).decode("ascii")
SAMPLE_MAGNET = f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH}&dn=Test+Show+S01"
