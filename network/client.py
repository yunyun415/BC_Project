
"""Interactive BC/1.0 terminal client. Network and console input run independently."""
import argparse
import queue
import socket
import threading
import time

from game.core import generate_secret, is_valid_number, calculate_ab
from game.commit_reveal import create_commit
from network.protocol import encode_message, extract_messages


class GameClient:
    def __init__(self, host, port, name, team="G00"):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 20:
            raise ValueError("玩家名稱需為 1–20 字")

        self.host = host
        self.port = port
        self.name = name.strip()
        self.team = team

        self.sock = None
        self.running = True
        self.send_lock = threading.Lock()

        self.prompts = queue.Queue()
        self.answers = queue.Queue()

        self.pid = None
        self.secret = None
        self.salt = None
        self.commit = None
        self.turn_id = None
        self.buffer = b""
        self.input_thread = None

    def send(self, msg):
        try:
            with self.send_lock:
                self.sock.sendall(encode_message(msg))
        except OSError as e:
            print("[傳送失敗]", e)
            self.running = False

    def input_worker(self):
        while self.running:
            task = self.prompts.get()

            if task is None:
                return

            kind, data = task

            try:
                if kind == "secret":
                    raw = input(
                        "輸入秘密數字（直接 Enter 隨機產生）："
                    ).strip()
                    self.answers.put((kind, raw))

                elif kind == "guess":
                    print(
                        f"輪到你喊數，回合 {data}。"
                        "輸入 q 可放棄本次喊數。"
                    )
                    raw = input("四位不重複數字：").strip()
                    self.answers.put((kind, raw))

                elif kind == "feedback":
                    turn_id, guess, a, b = data

                    print(
                        f"對方猜 {guess}；"
                        f"依我的秘密 {self.secret} 計算為 {a}A{b}B。"
                    )

                    raw = input(
                        "確認請按 Enter，若要修改請輸入 A,B："
                    ).strip()

                    na, nb = a, b

                    if raw:
                        try:
                            parts = raw.split(",")

                            if len(parts) != 2:
                                raise ValueError

                            na = int(parts[0].strip())
                            nb = int(parts[1].strip())

                            if (
                                na < 0
                                or nb < 0
                                or na + nb > 4
                                or (na, nb) == (3, 1)
                            ):
                                raise ValueError

                            confirm = input(
                                f"確認修改為 {na}A{nb}B？"
                                "輸入 YES 才送出："
                            ).strip().upper()

                            if confirm != "YES":
                                na, nb = a, b

                        except (ValueError, IndexError):
                            print("格式錯誤，使用自動計算結果。")
                            na, nb = a, b

                    self.answers.put(
                        (kind, (turn_id, na, nb))
                    )

                elif kind == "chat":
                    raw = input("聊天內容：").strip()
                    self.answers.put((kind, raw))

            except EOFError:
                self.answers.put((kind, ""))
                return

    def _get_answer(self, kind, timeout=None):
        end = (
            None
            if timeout is None
            else time.monotonic() + timeout
        )

        while self.running:
            try:
                wait = 0.2

                if end is not None:
                    wait = max(
                        0.01,
                        min(0.2, end - time.monotonic())
                    )

                k, v = self.answers.get(timeout=wait)

            except queue.Empty:
                if end is not None and time.monotonic() >= end:
                    return None
                continue

            if k == kind:
                return v

        return None

    def _new_secret(self):
        self.prompts.put(("secret", None))

    def handle(self, m):
        t = m.get("type")

        if t == "WELCOME":
            self.pid = m.get("player_id")
            print("連線成功，玩家 ID：", self.pid)

        elif t == "LOBBY":
            print(
                "[大廳]",
                [
                    (p.get("name"), p.get("team"))
                    for p in m.get("players", [])
                ]
            )

        elif t == "GAME_START":
            print(
                "\n===== 遊戲開始 =====\n輪轉順序：",
                m.get("order")
            )
            self._new_secret()

        elif t == "COMMITS":
            print("[承諾完成]", m.get("commits"))

        elif t == "TURN":
            self.turn_id = m.get("turn_id")

            print(
                f"\n第 {self.turn_id} 回合；"
                f"喊數者：{m.get('guesser')}；"
                f"存活：{m.get('alive')}"
            )

            if m.get("guesser") == self.pid:
                self.prompts.put(("guess", self.turn_id))

        elif t == "GUESS_MADE":
            guess = m.get("guess")
            print(f"{m.get('guesser')} 猜 {guess}")

            if (
                self.pid in m.get("responders", [])
                and is_valid_number(guess)
            ):
                a, b = calculate_ab(self.secret, guess)

                self.prompts.put(
                    (
                        "feedback",
                        (
                            m.get("turn_id"),
                            guess,
                            a,
                            b
                        )
                    )
                )

        elif t == "TURN_RESULT":
            print("[回合結果]", m)

        elif t == "REVEAL_REQUEST":
            self.send({
                "type": "REVEAL",
                "secret": self.secret,
                "salt": self.salt
            })
            print("[已自動揭露]")

        elif t == "REVEALED":
            print(
                "[揭露驗證]",
                m.get("player"),
                m.get("verdict"),
                "錯誤回合",
                m.get("bad_turns")
            )

        elif t == "GAME_OVER":
            print("\n===== 遊戲結束 =====", m.get("reason"))

            for row in m.get("ranking", []):
                print(
                    "名次",
                    row.get("rank"),
                    row.get("player"),
                    row.get("status"),
                    row.get("out_turn")
                )

            self.running = False

        elif t == "CHAT":
            print(
                f"[聊天] {m.get('from')}: {m.get('text')}"
            )

        elif t == "PING":
            msg = {"type": "PONG"}

            if "nonce" in m:
                msg["nonce"] = m["nonce"]

            self.send(msg)

        elif t == "ERROR":
            print(
                "[伺服器錯誤]",
                m.get("code"),
                m.get("message")
            )
            self.running = not m.get("fatal", False)

        # Unknown server message types are intentionally ignored.

    def _process_answers(self):
        while self.running:
            try:
                kind, value = self.answers.get(timeout=0.2)

            except queue.Empty:
                continue

            if kind == "secret":
                secret = value if value else generate_secret()

                if not is_valid_number(secret):
                    print("格式錯誤，請輸入四位不重複數字。")
                    self.prompts.put(("secret", None))
                    continue

                self.secret = secret
                self.salt, self.commit = create_commit(secret)

                print("秘密數字已設定（僅保存在本機記憶體）。")

                self.send({
                    "type": "COMMIT",
                    "commit": self.commit
                })

            elif kind == "guess":
                if value.lower() == "q":
                    continue

                if not is_valid_number(value):
                    print("格式錯誤，必須為四位不重複數字。")
                    self.prompts.put(("guess", self.turn_id))
                    continue

                self.send({
                    "type": "GUESS",
                    "turn_id": self.turn_id,
                    "guess": value
                })

            elif kind == "feedback":
                turn_id, a, b = value

                # 關鍵修正：將回饋真正傳送給 Server。
                self.send({
                    "type": "FEEDBACK",
                    "turn_id": turn_id,
                    "a": a,
                    "b": b
                })

                print(
                    f"[回饋已送出] 第 {turn_id} 回合：{a}A{b}B"
                )

            elif kind == "chat":
                if 1 <= len(value) <= 200:
                    self.send({
                        "type": "CHAT",
                        "text": value
                    })

    def start(self):
        try:
            self.sock = socket.create_connection(
                (self.host, self.port),
                timeout=15
            )
            self.sock.settimeout(None)

            self.input_thread = threading.Thread(
                target=self.input_worker,
                daemon=True
            )
            self.input_thread.start()

            threading.Thread(
                target=self._process_answers,
                daemon=True
            ).start()

            self.send({
                "type": "HELLO",
                "protocol": "BC/1.0",
                "name": self.name,
                "team": self.team,
                "kind": "human",
                "software": "BC_Project/1.0"
            })

            while self.running:
                chunk = self.sock.recv(4096)

                if not chunk:
                    break

                self.buffer += chunk
                msgs, self.buffer = extract_messages(self.buffer)

                for m in msgs:
                    self.handle(m)

        except (OSError, ValueError) as e:
            print("[連線結束]", e)

        finally:
            self.running = False
            self.prompts.put(None)

            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass


def main():
    p = argparse.ArgumentParser(
        description="BC/1.0 人類玩家客戶端"
    )

    p.add_argument("--host", required=True)
    p.add_argument("--port", type=int, default=5040)
    p.add_argument("--name", required=True)
    p.add_argument("--team", default="G00")

    a = p.parse_args()

    GameClient(
        a.host,
        a.port,
        a.name,
        a.team
    ).start()


if __name__ == "__main__":
    main()
