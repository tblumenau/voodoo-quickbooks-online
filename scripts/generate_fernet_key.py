#!/usr/bin/env python3
"""Print a new Fernet key for ``QBO_TOKEN_ENCRYPTION_KEY``.

Copy the output into protected deployment secret storage.  Do not commit it or
discard it after connecting QBO: the same key is required after every restart
to decrypt stored access and refresh tokens.
"""

from cryptography.fernet import Fernet

# Fernet supplies a cryptographically random, correctly encoded key.
print(Fernet.generate_key().decode())
