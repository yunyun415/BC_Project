
import socket
import threading
import argparse
import secrets
import hashlib
import queue

from network.protocol import encode_message, extract_messages
from game.core import generate_secret, calculate_ab


class GameClient:

    def __init__(self, host, port, name):
        self.host = host
        self.port = port
        self.name = name

        self.sock = None
        self.running = True
        self.send_lock = threading.Lock()
        self.events = queue.Queue()

        # 本地秘密資料
        self.secret = generate_secret()
        self.salt = secrets.token_hex(16)

        self.commit = hashlib.sha256(
            f"{self.secret}:{self.salt}".encode("ascii")
        ).hexdigest()

        print("================================")
        print("       幾A幾B 玩家客戶端")
        print("================================")
        print("玩家名稱：", self.name)
        print("秘密數字：", self.secret)
        print("Commit：", self.commit)

    def send(self, data):
        """傳送 JSON 訊息。"""
        try:
            with self.send_lock:
                self.sock.sendall(encode_message(data))
        except OSError as error:
            print("[傳送失敗]", error)
            self.running = False

    def receive_worker(self):
        """背景接收伺服器訊息。"""
        buffer = b""

        try:
            while self.running:
                chunk = self.sock.recv(4096)

                if not chunk:
                    break

                buffer += chunk
                messages, buffer = extract_messages(buffer)

                for message in messages:
                    self.events.put(message)

        except (OSError, ValueError) as error:
            print("[接收錯誤]", error)

        finally:
            self.running = False
            self.events.put(None)

    def handle_message(self, message):
        """處理伺服器訊息。"""

        msg_type = message.get("type")

        if msg_type == "WELCOME":
            print("\n[連線成功]")
            print("玩家 ID：", message.get("player_id"))

        elif msg_type == "GAME_START":
            print("\n===== 遊戲開始 =====")
            print("參賽玩家：", message.get("players"))

            self.send({
                "type": "COMMIT",
                "commit": self.commit
            })

            print("[已送出秘密數字承諾]")

        elif msg_type == "COMMITS":
            print("\n[承諾階段完成]")
            print(message.get("commits"))

        elif msg_type == "TURN":
            print("\n===== 新回合 =====")
            print("回合：", message.get("turn_id"))
            print("喊數玩家：", message.get("guesser"))

            if message.get("guesser") == self.name:
                self.make_guess(message.get("turn_id"))

        elif msg_type == "GUESS_MADE":
            guesser = message.get("guesser")
            guess = message.get("guess")
            turn_id = message.get("turn_id")

            print(
                f"\n{guesser} 猜測 {guess}"
            )

            responders = message.get("responders", [])

            if self.name in responders:
                a, b = calculate_ab(self.secret, guess)

                print(f"我的秘密數字：{self.secret}")
                print(f"自動計算結果：{a}A{b}B")

                self.send({
                    "type": "FEEDBACK",
                    "turn_id": turn_id,
                    "a": a,
                    "b": b
                })

                print("[已送出回報]")

        elif msg_type == "TURN_RESULT":
            print("\n===== 本回合結果 =====")
            print("猜測者：", message.get("guesser"))
            print("猜測數字：", message.get("guess"))
            print("回報：", message.get("results"))
            print("淘汰：", message.get("eliminated"))

        elif msg_type == "REVEAL_REQUEST":
            print("\n[收到秘密揭露要求]")

            self.send({
                "type": "REVEAL",
                "secret": self.secret,
                "salt": self.salt
            })

            print("[已揭露秘密數字]")

        elif msg_type == "REVEALED":
            print("\n[揭露驗證]")
            print("玩家：", message.get("player"))
            print("結果：", message.get("verdict"))

        elif msg_type == "GAME_OVER":
            print("\n================================")
            print("             遊戲結束")
            print("================================")

            for player in message.get("ranking", []):
                print(
                    player.get("rank"),
                    player.get("player"),
                    player.get("status")
                )

            self.running = False

        elif msg_type == "CHAT":
            print(
                f"\n[聊天] {message.get('from')}: "
                f"{message.get('text')}"
            )

        elif msg_type == "ERROR":
            print("\n[伺服器錯誤]", message)

        elif msg_type == "PING":
            self.send({"type": "PONG"})

        else:
            print("\n[伺服器訊息]", message)

    def make_guess(self, turn_id):
        """輪到自己時輸入猜測。"""

        while self.running:
            guess = input("\n請輸入四位不重複數字：").strip()

            from game.core import is_valid_number

            if not is_valid_number(guess):
                print("格式錯誤，請重新輸入。")
                continue

            self.send({
                "type": "GUESS",
                "turn_id": turn_id,
                "guess": guess
            })

            break

    def start(self):
        try:
            self.sock = socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM
            )

            self.sock.connect((self.host, self.port))

            print("\n已連接伺服器！")

            self.send({
                "type": "HELLO",
                "protocol": "BC/1.0",
                "name": self.name,
                "team": "G01",
                "kind": "human"
            })

            threading.Thread(
                target=self.receive_worker,
                daemon=True
            ).start()

            while self.running:
                try:
                    message = self.events.get(timeout=0.2)
                except queue.Empty:
                    continue

                if message is None:
                    break

                self.handle_message(message)

        except ConnectionRefusedError:
            print("無法連線，請確認伺服器是否啟動。")

        except OSError as error:
            print("[連線錯誤]", error)

        finally:
            self.running = False

            if self.sock:
                self.sock.close()

            print("\nClient 已結束")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5055)
    parser.add_argument("--name", required=True)

    args = parser.parse_args()

    client = GameClient(
        args.host,
        args.port,
        args.name
    )

    client.start()
