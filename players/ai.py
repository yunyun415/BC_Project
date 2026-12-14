
"""Fully automatic BC/1.0 AI agent using multi-opponent partition strategy."""

import argparse
import queue
import secrets
import socket
import threading

from game.commit_reveal import create_commit
from game.core import all_numbers, calculate_ab, is_valid_number
from network.protocol import encode_message, extract_messages


class AIPlayer:
    def __init__(self, host, port, name, team="G00", quiet=False):
        self.host = host
        self.port = port
        self.name = name
        self.team = team

        self.secret = "".join(
            secrets.SystemRandom().sample("0123456789", 4)
        )
        self.salt, self.commit = create_commit(self.secret)

        self.sock = None
        self.running = True
        self.quiet = quiet
        self.buffer = b""
        self.send_lock = threading.Lock()

        self.pid = None
        self.turn_id = 0
        self.order = []

        self.all = all_numbers()
        self.candidates = {}

        # 最多評估 256 個猜測，控制多人遊戲的計算時間。
        self.max_guess_candidates = 256

    def log(self, *args):
        if not self.quiet:
            print(*args, flush=True)

    def send(self, msg):
        try:
            with self.send_lock:
                self.sock.sendall(encode_message(msg))
            return True
        except (OSError, ValueError) as exc:
            self.log("[AI 傳送失敗]", exc)
            self.running = False
            return False

    def receive_one(self):
        while self.running:
            chunk = self.sock.recv(4096)

            if not chunk:
                return

            self.buffer += chunk
            messages, self.buffer = extract_messages(self.buffer)

            for message in messages:
                self.handle(message)

    def handle(self, msg):
        msg_type = msg.get("type")

        if msg_type == "WELCOME":
            self.pid = msg.get("player_id")

        elif msg_type == "GAME_START":
            self.order = msg.get("order", [])

            # 每位對手都有自己的候選秘密數字集合。
            self.candidates = {
                pid: self.all.copy()
                for pid in self.order
                if pid != self.pid
            }

            self.turn_id = 0

            self.send({
                "type": "COMMIT",
                "commit": self.commit
            })

            self.log("[AI] 遊戲開始，對手數量：", len(self.candidates))

        elif msg_type == "TURN":
            self.turn_id = msg.get("turn_id", 0)

            if msg.get("guesser") == self.pid:
                self.guess()

        elif msg_type == "GUESS_MADE":
            if self.pid in msg.get("responders", []):
                guess = msg.get("guess")

                if is_valid_number(guess):
                    a, b = calculate_ab(self.secret, guess)

                    self.send({
                        "type": "FEEDBACK",
                        "turn_id": msg.get("turn_id"),
                        "a": a,
                        "b": b
                    })

        elif msg_type == "TURN_RESULT":
            self.update(msg)

        elif msg_type == "REVEAL_REQUEST":
            self.send({
                "type": "REVEAL",
                "secret": self.secret,
                "salt": self.salt
            })

        elif msg_type == "PING":
            response = {"type": "PONG"}

            if "nonce" in msg:
                response["nonce"] = msg["nonce"]

            self.send(response)

        elif msg_type == "GAME_OVER":
            self.log(
                "[AI] 遊戲結束",
                msg.get("reason"),
                msg.get("ranking")
            )
            self.running = False

        elif msg_type == "ERROR":
            self.log("[AI] 伺服器錯誤", msg)

            if msg.get("fatal"):
                self.running = False

        # 未知訊息類型忽略，以保留協定擴充性。

    def _guess_pool(self, targets):
        """
        從所有對手的候選集合建立猜測池。
        候選過多時，使用固定間隔取樣。
        """

        union = set()

        for _, candidates in targets:
            union.update(candidates)

        pool = sorted(union)

        if len(pool) <= self.max_guess_candidates:
            return pool

        step = len(pool) / self.max_guess_candidates

        sampled = [
            pool[int(i * step)]
            for i in range(self.max_guess_candidates)
        ]

        return sampled

    def _evaluate_guess(self, guess, targets):
        """
        評估一次猜測對所有對手的資訊價值。

        第一優先：
        降低所有對手的平均預期剩餘候選比例。

        第二優先：
        降低最難處理對手的最大分區比例。

        第三優先：
        增加不同回饋結果的種類。
        """

        expected_remaining = 0.0
        worst_partition = 0.0
        total_partitions = 0

        for _, candidates in targets:
            if not candidates:
                continue

            partitions = {}

            for secret in candidates:
                feedback = calculate_ab(secret, guess)
                partitions[feedback] = (
                    partitions.get(feedback, 0) + 1
                )

            count = len(candidates)

            # 預期剩餘候選數量 / 原候選數量。
            expected = sum(
                size * size for size in partitions.values()
            ) / (count * count)

            expected_remaining += expected

            largest = max(partitions.values()) / count

            worst_partition = max(
                worst_partition,
                largest
            )

            total_partitions += len(partitions)

        # 越小越好。
        return (
            expected_remaining,
            worst_partition,
            -total_partitions
        )

    def guess(self):
        targets = [
            (pid, candidates)
            for pid, candidates in self.candidates.items()
            if candidates
        ]

        if not targets:
            choice = self.all[0]

        else:
            pool = self._guess_pool(targets)

            if not pool:
                choice = self.all[0]

            else:
                choice = pool[0]
                best_score = None

                for candidate in pool:
                    score = self._evaluate_guess(
                        candidate,
                        targets
                    )

                    if best_score is None or score < best_score:
                        best_score = score
                        choice = candidate

        self.send({
            "type": "GUESS",
            "turn_id": self.turn_id,
            "guess": choice
        })

        self.log("[AI] 回合", self.turn_id, "猜測", choice)

    def update(self, msg):
        """
        根據 TURN_RESULT 更新每位對手的候選集合。
        """

        guess = msg.get("guess")

        if not is_valid_number(guess):
            return

        results = msg.get("results", [])

        for result in results:
            pid = result.get("player")

            if pid not in self.candidates:
                continue

            a = result.get("a")
            b = result.get("b")

            if type(a) is not int or type(b) is not int:
                continue

            if (
                a < 0
                or b < 0
                or a + b > 4
                or (a, b) == (3, 1)
            ):
                continue

            old_candidates = self.candidates[pid]

            self.candidates[pid] = [
                secret
                for secret in old_candidates
                if calculate_ab(secret, guess) == (a, b)
            ]

            self.log(
                "[AI] 對手",
                pid,
                "候選數量：",
                len(old_candidates),
                "->",
                len(self.candidates[pid])
            )

        # 移除已經不再存活的對手。
        removed = (
            msg.get("eliminated", [])
            + msg.get("forfeited", [])
            + msg.get("disqualified", [])
        )

        for pid in removed:
            self.candidates.pop(pid, None)

        if removed:
            self.log("[AI] 移除對手：", removed)

    def run(self):
        try:
            self.sock = socket.create_connection(
                (self.host, self.port),
                timeout=15
            )

            self.sock.settimeout(None)

            self.send({
                "type": "HELLO",
                "protocol": "BC/1.0",
                "name": self.name,
                "team": self.team,
                "kind": "ai",
                "software": "BC_Project/1.0"
            })

            self.receive_one()

        except (OSError, ValueError) as exc:
            self.log("[AI 連線錯誤]", exc)

        finally:
            self.running = False

            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass


def main():
    parser = argparse.ArgumentParser(
        description="BC/1.0 AI 玩家"
    )

    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=5040)
    parser.add_argument("--name", required=True)
    parser.add_argument("--team", default="G00")
    parser.add_argument("--quiet", action="store_true")

    args = parser.parse_args()

    AIPlayer(
        args.host,
        args.port,
        args.name,
        args.team,
        args.quiet
    ).run()


if __name__ == "__main__":
    main()
