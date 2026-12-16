"""Acquire public manufacturer archives and preserve their exact bytes."""
import hashlib
from io import BytesIO
import json
from urllib.request import Request, urlopen
from zipfile import ZipFile

from config import MODELS

SOURCES = {
    "OPA627": ("sbom099d", "OPA627.LIB", "https://www.ti.com/product/OPA627", "D"),
    "OPA2227": ("sbom051e", "OPAx227.LIB", "https://www.ti.com/product/OPA2227", "E"),
}


def main():
    raw = MODELS / "vendor_raw"
    raw.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for part, (slug, member, product_url, revision) in SOURCES.items():
        url = f"https://www.ti.com/lit/zip/{slug}"
        archive = raw / f"{slug}.zip"
        if archive.exists():
            payload = archive.read_bytes()
        else:
            request = Request(url, headers={"User-Agent": "STM Phase 1 model verification"})
            with urlopen(request, timeout=45) as response:
                payload = response.read()
        with ZipFile(BytesIO(payload)) as bundle:
            lib = bundle.read(member)
        archive.write_bytes(payload)
        (raw / member).write_bytes(lib)
        manifest[part] = {
            "product_url": product_url, "download_url": url, "archive_revision": revision,
            "archive": archive.name, "archive_sha256": hashlib.sha256(payload).hexdigest(),
            "library": member, "library_sha256": hashlib.sha256(lib).hexdigest(),
        }
    (raw / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
