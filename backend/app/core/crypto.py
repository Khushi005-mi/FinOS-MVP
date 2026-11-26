import hashlib
import os
import secrets
from cryptography.fernet import Fernet
from dotenv import dotenv_values

def _get_master_key() -> bytes:
    key = os.environ.get("APP_MASTER_KEY") or dotenv_values(".env").get("APP_MASTER_KEY")
    if not key:
        raise RuntimeError("APP_MASTER_KEY is not configured in environment or .env")
    return key.encode("utf-8")

def sha256_str(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)

def encrypt_secret(plaintext: str) -> str:
    return Fernet(_get_master_key()).encrypt(plaintext.encode("utf-8")).decode("utf-8")

def decrypt_secret(ciphertext: str) -> str:
    return Fernet(_get_master_key()).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
