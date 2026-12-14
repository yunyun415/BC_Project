
import argparse
import socket
import threading
import queue
import time
import uuid

from network.protocol import encode_message, extract_messages
from game.core import is_valid_number, calculate_ab
from game.commit_reveal import verify_reveal


HOST = "0.0.0.0"
PORT = 5040

MIN_PLAYERS = 2
MAX_PLAYERS = 6
MAX_TURNS = 120

GUESS_TIMEOUT = 60
FEEDBACK_TIMEOUT = 60
COMMIT_TIMEOUT = 30
REVEAL_TIMEOUT = 15
MAX_SKIPS = 3


class GameServer:

    def __init__(self, host=HOST, port=PORT, player_count=2):
        if not MIN_PLAYERS <= player_count <= MAX_PLAYERS:
            raise ValueError("玩家人數必須介於 2 到 6 人")

        self.host = host
        self.port = port
        self.player_count = player_count

        self.server_socket = None
        self.players = []
        self.running = True
        self.worker_threads = []

        self.game_id = str(uuid.uuid4())
        self.turn_id = 0

    # 傳送訊息
    def send(self, player, data):
        try:
            player["socket"].sendall(encode_message(data))
            return True
        except OSError:
            return False

    # 廣播訊息
    def broadcast(self, data):
        for player in self.players:
            if player["socket"] is not None:
                self.send(player, data)

    # 接收玩家訊息的背景執行緒
    def receive_worker(self, player):
        buffer = b""

        try:
            while self.running:
                chunk = player["socket"].recv(4096)

                if not chunk:
                    break

                buffer += chunk
                messages, buffer = extract_messages(buffer)

                for message in messages:
                    player["inbox"].put(message)

        except (OSError, ValueError):
            pass

        finally:
            player["inbox"].put(None)

    # 等待指定玩家傳送指定訊息
    def wait_message(self, player, expected_type, timeout=60):

        deadline = time.monotonic() + timeout

        while self.running:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                return None

            try:
                message = player["inbox"].get(timeout=remaining)
            except queue.Empty:
                return None

            if message is None:
                return None

            msg_type = message.get("type")

            if msg_type == "PING":
                self.send(player, {"type": "PONG"})
                continue

            if msg_type == "PONG":
                continue

            if msg_type == "CHAT":
                text = message.get("message", "")

                if isinstance(text, str):
                    self.broadcast({
                        "type": "CHAT",
                        "from": player["name"],
                        "text": text[:200]
                    })

                continue

            if msg_type == expected_type:
                return message

            self.send(player, {
                "type": "ERROR",
                "message": "目前不能傳送這種訊息"
            })

        return None

    # 等待玩家連線
    def accept_players(self):

        print(f"等待 {self.player_count} 位玩家連線...")

        self.server_socket = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        self.server_socket.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1
        )

        self.server_socket.bind((self.host, self.port))
        self.server_socket.listen(self.player_count)

        while len(self.players) < self.player_count and self.running:

            conn, address = self.server_socket.accept()

            player = {
                "socket": conn,
                "address": address,
                "name": None,
                "commit": None,
                "alive": True,
                "status": "SURVIVOR",
                "inbox": queue.Queue(),
                "history": [],
                "out_turn": None,
                "revealed": False
            }

            self.players.append(player)

            worker = threading.Thread(
                target=self.receive_worker,
                args=(player,),
                daemon=True
            )

            self.worker_threads.append(worker)
            worker.start()

            print("[連線]", address)

            message = self.wait_message(
                player,
                "HELLO",
                timeout=10
            )

            if message is None:
                self.players.remove(player)
                conn.close()
                continue

            name = message.get("name")

            if (
                not isinstance(name, str)
                or not name.strip()
                or len(name) > 20
            ):
                self.send(player, {
                    "type": "ERROR",
                    "message": "玩家名稱不合法"
                })

                self.players.remove(player)
                conn.close()
                continue

            name = name.strip()

            if message.get("protocol") != "BC/1.0":
                self.send(player, {
                    "type": "ERROR",
                    "message": "協定版本不支援"
                })

                self.players.remove(player)
                conn.close()
                continue

            if any(
                p["name"] == name
                for p in self.players
                if p is not player
            ):
                self.send(player, {
                    "type": "ERROR",
                    "message": "玩家名稱重複"
                })

                self.players.remove(player)
                conn.close()
                continue

            player["name"] = name

            self.send(player, {
                "type": "WELCOME",
                "player_id": f"p{len(self.players)}",
                "protocol": "BC/1.0"
            })

            print("[加入]", name)

        if self.server_socket:
            self.server_socket.close()
            self.server_socket = None

    # 承諾階段
    def commit_phase(self):

        print("\n===== 承諾階段 =====")

        self.broadcast({
            "type": "GAME_START",
            "game_id": self.game_id,
            "players": [p["name"] for p in self.players],
            "max_turns": MAX_TURNS
        })

        for player in self.players:

            message = self.wait_message(
                player,
                "COMMIT",
                timeout=30
            )

            if message is None:
                print("[承諾失敗]", player["name"])
                player["alive"] = False
                player["status"] = "FORFEIT"
                continue

            commit = message.get("commit")

            if (
                not isinstance(commit, str)
                or len(commit) != 64
                or any(c not in "0123456789abcdef" for c in commit)
            ):
                print("[承諾格式錯誤]", player["name"])
                player["alive"] = False
                player["status"] = "DQ"
                continue

            player["commit"] = commit

            print("[已收到承諾]", player["name"])

        valid_players = [
            p for p in self.players
            if p["commit"] is not None and p["alive"]
        ]

        self.broadcast({
            "type": "COMMITS",
            "commits": {
                p["name"]: p["commit"]
                for p in self.players
                if p["commit"] is not None
            }
        })

        return len(valid_players) >= MIN_PLAYERS

    # 驗證玩家揭露的秘密數字
    def reveal_player(self, player, reason):

        if player["revealed"]:
            return

        self.send(player, {
            "type": "REVEAL_REQUEST",
            "reason": reason
        })

        message = self.wait_message(
            player,
            "REVEAL",
            timeout=REVEAL_TIMEOUT
        )

        secret = None
        salt = None
        verdict = "NO_REVEAL"
        bad_turns = []

        if message is not None:

            secret = message.get("secret")
            salt = message.get("salt")

            valid_commit = verify_reveal(
                secret,
                salt,
                player["commit"]
            )

            if valid_commit:
                verdict = "OK"

                # 檢查玩家過去回報是否一致
                for record in player["history"]:
                    actual = calculate_ab(
                        secret,
                        record["guess"]
                    )

                    if actual != (record["a"], record["b"]):
                        bad_turns.append(record["turn_id"])

                if bad_turns:
                    verdict = "INCONSISTENT"

            else:
                verdict = "BAD_COMMIT"

        if verdict != "OK":
            player["alive"] = False
            player["status"] = "DQ"

        player["revealed"] = True

        self.broadcast({
            "type": "REVEALED",
            "player": player["name"],
            "secret": secret if verdict == "OK" else None,
            "salt": salt if verdict == "OK" else None,
            "verdict": verdict,
            "bad_turns": bad_turns
        })

        print("[揭露驗證]", player["name"], verdict)

    # 遊戲猜數字階段
    def play_phase(self):

        print("\n===== 遊戲開始 =====")

        current_index = 0

        while self.turn_id < MAX_TURNS and self.running:

            alive = [
                p for p in self.players
                if p["alive"]
            ]

            if len(alive) <= 1:
                break

            # 從原始玩家順序中找到下一位存活玩家
            guesser = None

            for offset in range(len(self.players)):
                index = (current_index + offset) % len(self.players)
                candidate = self.players[index]

                if candidate["alive"]:
                    guesser = candidate
                    current_index = (index + 1) % len(self.players)
                    break

            if guesser is None:
                break

            responders = [
                p for p in alive
                if p is not guesser
            ]

            self.turn_id += 1
            turn_id = self.turn_id

            print(
                f"\n第 {turn_id} 回合，輪到 {guesser['name']}"
            )

            self.broadcast({
                "type": "TURN",
                "turn_id": turn_id,
                "guesser": guesser["name"],
                "alive": [p["name"] for p in alive]
            })

            guess_message = self.wait_message(
                guesser,
                "GUESS",
                timeout=GUESS_TIMEOUT
            )

            if guess_message is None:

                print("[猜測逾時或玩家離線]", guesser["name"])

                guesser["alive"] = False
                guesser["status"] = "FORFEIT"
                guesser["out_turn"] = turn_id

                self.reveal_player(guesser, "FORFEIT")

                continue

            guess = guess_message.get("guess")

            if (
                guess_message.get("turn_id") != turn_id
                or not is_valid_number(guess)
            ):
                self.send(guesser, {
                    "type": "ERROR",
                    "message": "猜測格式或回合編號錯誤"
                })

                # 非法猜測不消耗回合，重新等待
                self.turn_id -= 1
                current_index = self.players.index(guesser)
                continue

            print("[猜測]", guesser["name"], guess)

            self.broadcast({
                "type": "GUESS_MADE",
                "turn_id": turn_id,
                "guesser": guesser["name"],
                "guess": guess,
                "responders": [p["name"] for p in responders]
            })

            results = []

            for player in responders:

                feedback = self.wait_message(
                    player,
                    "FEEDBACK",
                    timeout=FEEDBACK_TIMEOUT
                )

                if feedback is None:

                    print("[回報逾時或玩家離線]", player["name"])

                    player["alive"] = False
                    player["status"] = "FORFEIT"
                    player["out_turn"] = turn_id

                    self.reveal_player(player, "FORFEIT")
                    continue

                a = feedback.get("a")
                b = feedback.get("b")

                if (
                    feedback.get("turn_id") != turn_id
                    or type(a) is not int
                    or type(b) is not int
                    or a < 0
                    or b < 0
                    or a + b > 4
                    or (a, b) == (3, 1)
                ):
                    self.send(player, {
                        "type": "ERROR",
                        "message": "回報格式錯誤"
                    })

                    player["alive"] = False
                    player["status"] = "DQ"
                    player["out_turn"] = turn_id

                    self.reveal_player(player, "DISQUALIFIED")
                    continue

                player["history"].append({
                    "turn_id": turn_id,
                    "guess": guess,
                    "a": a,
                    "b": b
                })

                results.append({
                    "player": player["name"],
                    "a": a,
                    "b": b
                })

                if (a, b) == (4, 0):

                    player["alive"] = False
                    player["status"] = "GUESSED"
                    player["out_turn"] = turn_id

                    print("[玩家淘汰]", player["name"])

                    # 被猜中的玩家立即揭露
                    self.reveal_player(player, "ELIMINATED")

            self.broadcast({
                "type": "TURN_RESULT",
                "turn_id": turn_id,
                "guesser": guesser["name"],
                "guess": guess,
                "skipped": False,
                "results": results,
                "eliminated": [
                    p["name"]
                    for p in self.players
                    if p["status"] == "GUESSED"
                ],
                "forfeited": [
                    p["name"]
                    for p in self.players
                    if p["status"] == "FORFEIT"
                ],
                "disqualified": [
                    p["name"]
                    for p in self.players
                    if p["status"] == "DQ"
                ]
            })

        return self.turn_id

    # 揭露尚未揭露的玩家
    def reveal_phase(self):

        print("\n===== 揭露階段 =====")

        for player in self.players:
            if not player["revealed"] and player["commit"] is not None:
                self.reveal_player(player, "GAME_END")

    # 遊戲結束
    def finish_game(self, turns):

        print("\n===== 遊戲結束 =====")

        alive_players = [
            p for p in self.players
            if p["alive"] and p["status"] == "SURVIVOR"
        ]

        if len(alive_players) <= 1:
            reason = "LAST_PLAYER"
        elif turns >= MAX_TURNS:
            reason = "MAX_TURNS"
        else:
            reason = "ABORTED"

        ranking = sorted(
            self.players,
            key=lambda p: (
                p["status"] == "DQ",
                p["status"] == "FORFEIT",
                p["status"] == "GUESSED",
                p["out_turn"] if p["out_turn"] is not None else float("inf")
            )
        )

        ranking_data = []

        for index, player in enumerate(ranking, start=1):

            ranking_data.append({
                "player": player["name"],
                "status": player["status"],
                "out_turn": player["out_turn"],
                "rank": index
            })

        self.broadcast({
            "type": "GAME_OVER",
            "game_id": self.game_id,
            "reason": reason,
            "turns": turns,
            "ranking": ranking_data
        })

        print("結束原因：", reason)

        for item in ranking_data:
            print(
                item["rank"],
                item["player"],
                item["status"],
                "淘汰回合：",
                item["out_turn"]
            )

    # 關閉伺服器
    def shutdown(self):

        self.running = False

        if self.server_socket:
            try:
                self.server_socket.close()
            except OSError:
                pass

        for player in self.players:

            try:
                player["socket"].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

            try:
                player["socket"].close()
            except OSError:
                pass

        for worker in self.worker_threads:
            if worker.is_alive():
                worker.join(timeout=2)

        print("伺服器已關閉")

    # 啟動伺服器
    def start(self):

        try:

            self.accept_players()

            if len(self.players) < MIN_PLAYERS:
                print("玩家人數不足")
                return

            if not self.commit_phase():
                print("有效玩家不足，遊戲無法開始")
                return

            turns = self.play_phase()

            self.reveal_phase()

            self.finish_game(turns)

        except KeyboardInterrupt:
            print("\n伺服器停止")

        except OSError as error:
            print("[伺服器錯誤]", error)

        finally:
            self.shutdown()


def main():

    parser = argparse.ArgumentParser(
        description="BC/1.0 幾A幾B遊戲伺服器"
    )

    parser.add_argument(
        "--host",
        default=HOST
    )

    parser.add_argument(
        "--port",
        type=int,
        default=PORT
    )

    parser.add_argument(
        "--players",
        type=int,
        default=2
    )

    args = parser.parse_args()

    server = GameServer(
        host=args.host,
        port=args.port,
        player_count=args.players
    )

    server.start()


if __name__ == "__main__":
    main()
