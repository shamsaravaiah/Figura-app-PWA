#!/usr/bin/env python3
"""Generate RS256 PEM key pair for JWT. Paste into .env as single-line with \\n."""

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def main() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    print("JWT_PRIVATE_KEY=" + private_pem.replace("\n", "\\n"))
    print()
    print("JWT_PUBLIC_KEY=" + public_pem.replace("\n", "\\n"))


if __name__ == "__main__":
    main()
