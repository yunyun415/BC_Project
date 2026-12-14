"""BC/1.0 JSON Lines framing helpers."""
import json

MAX_LINE_SIZE = 4096


def _reject_constant(value):
    raise ValueError(f"不允許 JSON 常數：{value}")


def encode_message(data):
    if not isinstance(data, dict):
        raise ValueError("訊息必須是 JSON 物件")
    if not isinstance(data.get("type"), str) or data["type"] != data["type"].upper():
        raise ValueError("訊息必須包含全大寫 type")
    try:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
    except (TypeError, ValueError) as exc:
        raise ValueError("訊息含有不可序列化資料") from exc
    if len(raw) > MAX_LINE_SIZE:
        raise ValueError("訊息超過 4096 bytes")
    return raw


def decode_message(data):
    if not isinstance(data, bytes) or len(data) > MAX_LINE_SIZE:
        raise ValueError("訊息格式或長度錯誤")
    try:
        text = data.decode("utf-8").removesuffix("\r").removesuffix("\n")
        obj = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("JSON 訊息格式錯誤") from exc
    if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
        raise ValueError("訊息必須是含 type 的 JSON 物件")
    return obj


def extract_messages(buffer):
    if not isinstance(buffer, bytes):
        raise ValueError("緩衝區必須是 bytes")
    messages = []
    while b"\n" in buffer:
        line, buffer = buffer.split(b"\n", 1)
        if not line.strip():
            continue  # 規範要求接收端忽略空行
        if len(line) + 1 > MAX_LINE_SIZE:
            raise ValueError("訊息超過 4096 bytes")
        messages.append(decode_message(line))
    if len(buffer) >= MAX_LINE_SIZE:
        raise ValueError("訊息超過 4096 bytes")
    return messages, buffer
