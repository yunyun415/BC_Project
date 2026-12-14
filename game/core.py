"""核心幾 A 幾 B 規則。"""
import re
import secrets


def generate_secret():
    return "".join(secrets.SystemRandom().sample("0123456789", 4))


def is_valid_number(number):
    return isinstance(number, str) and re.fullmatch(r"[0-9]{4}", number) is not None and len(set(number)) == 4


def calculate_ab(secret, guess):
    if not is_valid_number(secret):
        raise ValueError("秘密數字格式錯誤")
    if not is_valid_number(guess):
        raise ValueError("猜測數字格式錯誤")
    a = sum(x == y for x, y in zip(secret, guess))
    b = len(set(secret) & set(guess)) - a
    return a, b


def all_numbers():
    import itertools
    return ["".join(p) for p in itertools.permutations("0123456789", 4)]
