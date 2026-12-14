
import secrets
import re


def generate_secret():
    """產生四位數字，數字不可重複。"""
    digits = secrets.SystemRandom().sample("0123456789", 4)
    return "".join(digits)


def is_valid_number(number):
    """檢查是否為合法的四位不重複數字。"""
    if not isinstance(number, str):
        return False

    if not re.fullmatch(r"[0-9]{4}", number):
        return False

    if len(set(number)) != 4:
        return False

    return True


def calculate_ab(secret, guess):
    """計算猜測結果，回傳 A 和 B。"""

    if not is_valid_number(secret):
        raise ValueError("秘密數字格式錯誤")

    if not is_valid_number(guess):
        raise ValueError("猜測數字格式錯誤")

    a = 0

    for i in range(4):
        if secret[i] == guess[i]:
            a += 1

    common = len(set(secret) & set(guess))
    b = common - a

    return a, b


if __name__ == "__main__":
    print("===== 幾A幾B核心測試 =====")

    secret = generate_secret()
    print("隨機產生的秘密數字：", secret)

    print("\n合法性測試：")
    print("0275：", is_valid_number("0275"))
    print("1123：", is_valid_number("1123"))
    print("123：", is_valid_number("123"))
    print("１２３４：", is_valid_number("１２３４"))

    print("\n幾A幾B測試：")
    a, b = calculate_ab("0275", "0927")
    print("秘密數字：0275")
    print("猜測數字：0927")
    print(f"結果：{a}A{b}B")

    print("\n===== 測試結束 =====")
