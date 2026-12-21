"""Write a CA bundle with certifi's roots plus the Windows certificate store: `uv run scripts/ca_bundle.py`.

On Windows LiveKit finds no OpenSSL trust store and falls back to certifi alone, which lacks the root certificate a
company proxy uses to inspect TLS; every call to ElevenLabs, Anthropic or OpenAI then fails with
CERTIFICATE_VERIFY_FAILED. Point SSL_CERT_FILE at the file this writes (see .env.example)."""

import ssl
import sys
from pathlib import Path

import certifi

OUT = Path(".certs/ca-bundle.pem")


def windows_roots() -> list[str]:
    pems = []
    for store in ("ROOT", "CA"):
        for cert, encoding, trust in ssl.enum_certificates(store):
            # trust is True (any purpose) or a set of OIDs; keep certificates trusted for server authentication
            if encoding == "x509_asn" and (trust is True or "1.3.6.1.5.5.7.3.1" in trust):
                pems.append(ssl.DER_cert_to_PEM_cert(cert))
    return pems


def main() -> None:
    if sys.platform != "win32":
        sys.exit("Only needed on Windows: elsewhere OpenSSL finds the system trust store itself.")
    extra = windows_roots()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(Path(certifi.where()).read_text(encoding="ascii") + "\n" + "".join(extra), encoding="ascii")
    print(f"{OUT.resolve()}: certifi + {len(extra)} certificates from the Windows store")


if __name__ == "__main__":
    main()
