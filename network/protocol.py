
import json


MAX_LINE_SIZE = 4096


def encode_message(data):
    """
    將 Python 字典轉成 JSON 訊息。
    使用 UTF-8 編碼，最後加上 LF。
    """

    if not isinstance(data, dict):
        raise ValueError("訊息必須是字典")

    message = json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":")
    )

    encoded = message.encode("utf-8") + b"\n"

    if len(encoded) > MAX_LINE_SIZE:
        raise ValueError("訊息超過 4096 bytes")

    return encoded


def decode_message(data):
    """
    將 JSON bytes 解碼成 Python 字典。
    """

    if not isinstance(data, bytes):
        raise ValueError("輸入必須是 bytes")

    if len(data) > MAX_LINE_SIZE:
        raise ValueError("訊息超過 4096 bytes")

    try:
        message = data.decode("utf-8").rstrip("\r\n")
        result = json.loads(message)

    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("JSON 訊息格式錯誤")

    if not isinstance(result, dict):
        raise ValueError("JSON 訊息必須是物件")

    return result


def extract_messages(buffer):
    """
    從 TCP 接收緩衝區取出完整訊息。
    不完整的訊息會保留在 buffer。
    """

    if not isinstance(buffer, bytes):
        raise ValueError("緩衝區必須是 bytes")

    messages = []

    while b"\n" in buffer:
        line, buffer = buffer.split(b"\n", 1)

        if not line:
            raise ValueError("不允許空白訊息")

        messages.append(decode_message(line))

    if len(buffer) > MAX_LINE_SIZE:
        raise ValueError("訊息超過 4096 bytes")

    return messages, buffer


if __name__ == "__main__":
    print("===== JSON 通訊格式測試 =====")

    # 測試一：一般訊息編碼與解碼
    original = {
        "type": "HELLO",
        "protocol": "BC/1.0",
        "name": "測試玩家",
        "team": "G01"
    }

    encoded = encode_message(original)
    decoded = decode_message(encoded)

    print("\n測試一：編碼與解碼")
    print("資料是否一致：", original == decoded)

    # 測試二：一次收到兩則完整訊息
    msg1 = encode_message({"type": "HELLO"})
    msg2 = encode_message({"type": "PING"})

    messages, remaining = extract_messages(msg1 + msg2)

    print("\n測試二：一次收到兩則訊息")
    print("收到幾則：", len(messages))
    print("訊息內容：", messages)
    print("剩餘資料：", remaining)

    # 測試三：只收到半則訊息
    part1 = b'{"type":"HEL'
    part2 = b'LO"}\n'

    messages1, buffer = extract_messages(part1)
    messages2, buffer = extract_messages(buffer + part2)

    print("\n測試三：分段接收訊息")
    print("第一次收到：", messages1)
    print("第二次收到：", messages2)
    print("剩餘資料：", buffer)

    # 測試四：訊息大小
    print("\n測試四：訊息大小")
    print("一般訊息大小：", len(encoded), "bytes")

    print("\n===== 所有測試結束 =====")
