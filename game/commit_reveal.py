"""SHA-256 commit/reveal utilities."""
import hashlib
import re
import secrets
from game.core import is_valid_number


def create_commit(secret):
    if not is_valid_number(secret):
        raise ValueError("秘密數字格式錯誤")
    salt = secrets.token_hex(16)
    commit = hashlib.sha256(f"{secret}:{salt}".encode("ascii")).hexdigest()
    return salt, commit


def verify_reveal(secret, salt, commit):
    if not is_valid_number(secret) or not isinstance(salt, str) or not re.fullmatch(r"[0-9a-f]{32}", salt):
        return False
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{64}", commit):
        return False
    expected = hashlib.sha256(f"{secret}:{salt}".encode("ascii")).hexdigest()
    return secrets.compare_digest(expected, commit)
