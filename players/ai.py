
import argparse
import hashlib
import itertools
import secrets
import socket

from network.protocol import encode_message, extract_messages
from game.core import calculate_ab, is_valid_number


class AIPlayer:

    def __init__(self, host, port, name):
        self.host = host
        self.port = port
        self.name = name

        self.secret = "".join(
            secrets.SystemRandom().sample("0123456789", 4)
        )

        self.salt = secrets.token_hex(16)
        self.commit = hashlib.sha256(
            f"{self.secret}:{self.salt}".encode("ascii")
        ).hexdigest()

        self.sock = None
        self.buffer = b""
        self.running = True

        self.turn_id = 0
        self.players = []
        self.candidates = {}

        self.all_numbers = [
            "".join(p)
            for p in itertools.permutations("0123456789", 4)
        ]

    def send(self, data):
        self.sock.sendall(encode_message(data))

    def connect(self):
        self.sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        self.sock.connect((self.host, self.port))

        self.send({
            "type": "HELLO",
            "protocol": "BC/1.0",
            "name": self.name,
            "team": "LOCAL",
            "kind": "ai"
        })

        print("[AI] 已連接伺服器")
        print("[AI] 玩家名稱：", self.name)
        print("[AI] 秘密數字：", self.secret)

    def receive(self):
        while self.running:
            chunk = self.sock.recv(4096)

            if not chunk:
                break

            self.buffer += chunk
            messages, self.buffer = extract_messages(self.buffer)

            for message in messages:
                self.handle_message(message)

    def handle_message(self, message):

        msg_type = message.get("type")

        if msg_type == "WELCOME":
            print("[AI] 連線成功")

        elif msg_type == "GAME_START":
            self.players = message.get("players", [])

            self.candidates = {
                player: self.all_numbers.copy()
                for player in self.players
                if player != self.name
            }

            self.send({
                "type": "COMMIT",
                "commit": self.commit
            })

            print("[AI] 已送出秘密數字承諾")

        elif msg_type == "COMMITS":
            print("[AI] 承諾階段完成")

        elif msg_type == "TURN":
            self.turn_id = message.get("turn_id", 0)

            if message.get("guesser") == self.name:
                self.make_guess()

        elif msg_type == "GUESS_MADE":

            guess = message.get("guess")
            responders = message.get("responders", [])

            if (
                self.name in responders
                and is_valid_number(guess)
            ):
                a, b = calculate_ab(self.secret, guess)

                self.send({
                    "type": "FEEDBACK",
                    "turn_id": message.get("turn_id"),
                    "a": a,
                    "b": b
                })

                print(
                    f"[AI] 回報 {guess}：{a}A{b}B"
                )

        elif msg_type == "TURN_RESULT":
            self.update_candidates(message)

        elif msg_type == "REVEAL_REQUEST":
            self.send({
                "type": "REVEAL",
                "secret": self.secret,
                "salt": self.salt
            })

            print("[AI] 已揭露秘密數字")

        elif msg_type == "REVEALED":
            print(
                "[AI] 揭露驗證：",
                message.get("verdict")
            )

        elif msg_type == "GAME_OVER":
            print("\n===== AI 遊戲結束 =====")
            print("結束原因：", message.get("reason"))
            print("排名：", message.get("ranking"))

            self.running = False

        elif msg_type == "PING":
            self.send({
                "type": "PONG"
            })

        elif msg_type == "ERROR":
            print("[AI 錯誤]", message.get("message"))

    def make_guess(self):

        available = [
            player
            for player in self.candidates
            if self.candidates[player]
        ]

        if available:
            target = min(
                available,
                key=lambda player: len(self.candidates[player])
            )

            guess = self.candidates[target][0]

        else:
            guess = self.all_numbers[0]

        self.send({
            "type": "GUESS",
            "turn_id": self.turn_id,
            "guess": guess
        })

        print("[AI] 猜測：", guess)

    def update_candidates(self, message):

        guesser = message.get("guesser")
        guess = message.get("guess")

        if guesser != self.name:
            return

        for result in message.get("results", []):

            player = result.get("player")

            if player not in self.candidates:
                continue

            a = result.get("a")
            b = result.get("b")

            if type(a) is not int or type(b) is not int:
                continue

            self.candidates[player] = [
                number
                for number in self.candidates[player]
                if calculate_ab(number, guess) == (a, b)
            ]

            print(
                f"[AI] {player} 剩餘候選數字："
                f"{len(self.candidates[player])}"
            )

    def run(self):

        try:
            self.connect()
            self.receive()

        except ConnectionRefusedError:
            print("[AI] 無法連線，請確認伺服器是否啟動")

        except (OSError, ValueError) as error:
            print("[AI] 連線錯誤：", error)

        finally:
            self.running = False

            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass

            print("[AI] 已結束")


def main():

    parser = argparse.ArgumentParser(
        description="幾A幾B AI 玩家"
    )

    parser.add_argument(
        "--host",
        default="127.0.0.1"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=5055
    )

    parser.add_argument(
        "--name",
        default="AI"
    )

    args = parser.parse_args()

    ai = AIPlayer(
        args.host,
        args.port,
        args.name
    )

    ai.run()


if __name__ == "__main__":
    main()
