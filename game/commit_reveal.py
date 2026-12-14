
import hashlib
import secrets
import re

from game.core import is_valid_number


def create_commit(secret):
    """
    建立秘密數字的承諾。
    回傳 salt 和 commit。
    """

    if not is_valid_number(secret):
        raise ValueError("秘密數字格式錯誤")

    # 產生 16 bytes 的隨機 salt（32 個小寫十六進位字元）
    salt = secrets.token_hex(16)

    # 計算 SHA-256
    message = f"{secret}:{salt}"
    commit = hashlib.sha256(message.encode("utf-8")).hexdigest()

    return salt, commit


def verify_reveal(secret, salt, commit):
    """
    驗證玩家揭露的秘密數字與 salt 是否正確。
    """

    if not is_valid_number(secret):
        return False

    if not isinstance(salt, str):
        return False

    if not re.fullmatch(r"[0-9a-f]{32}", salt):
        return False

    if not isinstance(commit, str):
        return False

    if not re.fullmatch(r"[0-9a-f]{64}", commit):
        return False

    message = f"{secret}:{salt}"
    calculated = hashlib.sha256(
        message.encode("utf-8")
    ).hexdigest()

    return secrets.compare_digest(calculated, commit)



if __name__ == "__main__":
    print("===== 老師指定測試向量 =====")

    secret = "0275"
    salt = "2eb6594c74b9b9d71e2d9b5bd14300df"

    expected_commit = (
        "6b05c8fe4113aa24833fcbd089d33f0fe48ff68e"
        "b0a7d7fff87319a394338721"
    )

    message = f"{secret}:{salt}"
    actual_commit = hashlib.sha256(
        message.encode("ascii")
    ).hexdigest()

    print("秘密數字：", secret)
    print("Salt：", salt)
    print("計算結果：", actual_commit)
    print("老師標準：", expected_commit)

    print("\n是否符合老師標準：", actual_commit == expected_commit)
    print(
        "揭露驗證：",
        verify_reveal(secret, salt, expected_commit)
    )

    print("\n===== 測試結束 =====")
