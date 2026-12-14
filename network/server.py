"""BC/1.0 authoritative multiplayer server."""
import argparse
import itertools
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from game.core import all_numbers, calculate_ab, is_valid_number
from game.commit_reveal import verify_reveal
from network.protocol import encode_message, extract_messages


class GameServer:
    def __init__(self, host="0.0.0.0", port=5040, player_count=2, bot_count=0,
                 log_dir="logs", games=1, guess_timeout=60, feedback_timeout=60,
                 commit_timeout=30, reveal_timeout=15, max_turns=120, max_skips=3):
        if type(player_count) is not int or not 2 <= player_count <= 6:
            raise ValueError("--players 必須介於 2 到 6")
        if type(bot_count) is not int or not 0 <= bot_count <= player_count:
            raise ValueError("--bots 必須介於 0 到 --players")
        if type(games) is not int or games < 0:
            raise ValueError("--games 必須大於或等於 0")
        for key, value in {"guess_timeout": guess_timeout, "feedback_timeout": feedback_timeout,
                           "commit_timeout": commit_timeout, "reveal_timeout": reveal_timeout}.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{key} 必須大於 0")
        if type(max_turns) is not int or max_turns < 1 or type(max_skips) is not int or max_skips < 1:
            raise ValueError("max-turns 與 max-skips 必須是正整數")
        self.host, self.port = host, port
        self.player_count, self.bot_count, self.games = player_count, bot_count, games
        self.timeouts = {"guess_timeout": float(guess_timeout), "feedback_timeout": float(feedback_timeout),
                         "commit_timeout": float(commit_timeout), "reveal_timeout": float(reveal_timeout),
                         "max_turns": max_turns, "max_skips": max_skips}
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.all = all_numbers()
        self.stop_event = threading.Event()
        self._new_game_state()

    def _new_game_state(self):
        self.running = True
        self.game_id = str(uuid.uuid4())
        self.turn_id = 0
        self.players = []
        self.worker_threads = []
        self.bot_processes = []
        self.server_socket = None
        self.log_lock = threading.Lock()
        self.log_file = open(self.log_dir / f"{self.game_id}.jsonl", "w", encoding="utf-8", newline="\n")

    def _log(self, direction, player, msg):
        addr = player.get("address", ("unknown", 0)) if player else ("unknown", 0)
        peer = player.get("player_id") or f"{addr[0]}:{addr[1]}"
        record = {"ts": time.time(), "dir": direction, "peer": peer, "msg": msg}
        with self.log_lock:
            if not self.log_file.closed:
                self.log_file.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
                self.log_file.flush()

    def send(self, player, msg):
        if not player or player.get("closed"):
            return False
        try:
            data = encode_message(msg)
            with player["send_lock"]:
                player["socket"].sendall(data)
            self._log("send", player, msg)
            return True
        except (OSError, ValueError):
            player["disconnected"] = True
            return False

    def broadcast(self, msg):
        for p in list(self.players):
            if p.get("hello") and not p.get("closed"):
                self.send(p, msg)

    def _error(self, p, code, message, fatal=False):
        p["errors"] += 1
        self.send(p, {"type": "ERROR", "code": code, "message": message, "fatal": bool(fatal)})
        if fatal or p["errors"] > 20:
            if p["errors"] > 20:
                self.send(p, {"type": "ERROR", "code": "TOO_MANY_ERRORS", "message": "錯誤次數超過 20 次", "fatal": True})
            p["disconnected"] = True
            try: p["socket"].shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def _recv_worker(self, p):
        buf = b""
        try:
            while self.running and not p["closed"]:
                chunk = p["socket"].recv(4096)
                if not chunk: break
                buf += chunk
                msgs, buf = extract_messages(buf)
                for msg in msgs:
                    self._log("recv", p, msg)
                    p["inbox"].put(msg)
        except ValueError:
            self._log("recv", p, {"raw": buf.decode("utf-8", errors="replace")})
            self._error(p, "BAD_FIELD", "無法解析訊息", True)
        except OSError:
            pass
        finally:
            p["disconnected"] = True
            p["inbox"].put(None)

    def _next_message(self, p, timeout):
        deadline = time.monotonic() + timeout
        while self.running and time.monotonic() < deadline:
            if p.get("disconnected"):
                return None
            try: msg = p["inbox"].get(timeout=min(0.2, max(0.01, deadline-time.monotonic())))
            except queue.Empty: continue
            if msg is None: return None
            typ = msg.get("type")
            if typ == "PING":
                self.send(p, {"type": "PONG", **({"nonce": msg["nonce"]} if "nonce" in msg else {})}); continue
            if typ == "PONG": continue
            if typ == "CHAT":
                text = msg.get("text")
                if isinstance(text, str) and 1 <= len(text) <= 200 and not any(ord(c)<32 for c in text):
                    self.broadcast({"type": "CHAT", "from": p["name"], "text": text})
                else: self._error(p, "INVALID_VALUE", "CHAT text 格式錯誤")
                continue
            return msg
        return None

    def _console_start(self, started):
        if not sys.stdin or not sys.stdin.isatty(): return
        def read_commands():
            while self.running and not started.is_set():
                try: line = sys.stdin.readline()
                except (OSError, ValueError): return
                if not line: return
                if line.strip().lower() == "start" and len([p for p in self.players if p["hello"] and not p["disconnected"]]) >= 2:
                    started.set(); return
        threading.Thread(target=read_commands, daemon=True).start()

    def start_bots(self):
        target_host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        root = Path(__file__).resolve().parent.parent
        for i in range(1, self.bot_count + 1):
            cmd = [sys.executable, str(root / "bc.py"), "ai", "--host", target_host,
                   "--port", str(self.port), "--name", f"BOT-{i}", "--team", "G00", "--quiet"]
            self.bot_processes.append(subprocess.Popen(cmd, cwd=str(root)))

    def stop_bots(self):
        for proc in self.bot_processes:
            if proc.poll() is None: proc.terminate()
        for proc in self.bot_processes:
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        self.bot_processes.clear()

    def accept_players(self):
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind((self.host, self.port))
        self.server_socket.listen(self.player_count)
        self.server_socket.settimeout(0.5)
        self.start_bots()
        started = threading.Event()
        self._console_start(started)
        print(f"等待玩家加入：{self.player_count} 人；輸入 start 可提早開始（至少 2 人）")
        while self.running and len([p for p in self.players if p["hello"] and not p["disconnected"]]) < self.player_count:
            try: conn, addr = self.server_socket.accept()
            except socket.timeout:
                if started.is_set() and len([p for p in self.players if p["hello"] and not p["disconnected"]]) >= 2: break
                continue
            except OSError: break
            p = {"socket": conn, "address": addr, "player_id": None, "name": None, "team": "G00", "kind": "human",
                 "hello": False, "closed": False, "disconnected": False, "inbox": queue.Queue(), "send_lock": threading.Lock(),
                 "errors": 0, "commit": None, "alive": True, "status": "SURVIVOR", "out_turn": None,
                 "history": [], "revealed": False, "skips": 0}
            self.players.append(p)
            t = threading.Thread(target=self._recv_worker, args=(p,), daemon=True); self.worker_threads.append(t); t.start()
            hello = self._next_message(p, 10)
            if not hello or hello.get("type") != "HELLO":
                self._error(p, "TIMEOUT", "10 秒內未收到 HELLO", True); continue
            protocol = hello.get("protocol")
            if not isinstance(protocol, str) or not protocol.startswith("BC/1."):
                self._error(p, "VERSION_UNSUPPORTED", "不支援的協定版本", True); continue
            name, team, kind = hello.get("name"), hello.get("team", "G00"), hello.get("kind")
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 20 or not isinstance(team, str) or not team or kind not in ("human", "ai"):
                self._error(p, "BAD_FIELD", "HELLO 欄位錯誤", True); continue
            name = name.strip()
            if any(q["hello"] and q["name"] == name for q in self.players):
                self._error(p, "NAME_TAKEN", "玩家名稱重複", True); continue
            p.update(name=name, team=team, kind=kind, hello=True, player_id=f"p{len([x for x in self.players if x['hello']])+1}")
            self.send(p, {"type": "WELCOME", "protocol": "BC/1.0", "player_id": p["player_id"], "server": "BC_Project/1.0"})
            self.broadcast_lobby()
            print(f"[加入] {name} ({p['player_id']})")
        if self.server_socket:
            try: self.server_socket.close()
            except OSError: pass
            self.server_socket = None
        self.players = [p for p in self.players if p["hello"]]

    def broadcast_lobby(self):
        self.broadcast({"type": "LOBBY", "players": [{"id":p["player_id"],"name":p["name"],"team":p["team"],"kind":p["kind"]} for p in self.players if p["hello"] and not p["disconnected"]], "min_players":2,"max_players":self.player_count})

    def commit_phase(self):
        order = self.players[:]
        # randomize turn order for fairness
        import secrets
        secrets.SystemRandom().shuffle(order)
        self.order = order
        self.broadcast({"type":"GAME_START", "game_id":self.game_id,
                        "players":[{"id":p["player_id"],"name":p["name"],"team":p["team"],"kind":p["kind"]} for p in order],
                        "order":[p["player_id"] for p in order], "rules":self.timeouts})
        for p in order:
            msg = self._next_message(p, self.timeouts["commit_timeout"])
            commit = msg.get("commit") if msg and msg.get("type")=="COMMIT" else None
            if not isinstance(commit,str) or len(commit)!=64 or any(c not in "0123456789abcdef" for c in commit):
                p["alive"] = False; p["status"] = "FORFEIT"; p["out_turn"] = 0
            else: p["commit"] = commit
        active = [p for p in order if p["commit"] and p["alive"]]
        self.broadcast({"type":"COMMITS", "order":[p["player_id"] for p in active], "commits":{p["player_id"]:p["commit"] for p in active}})
        return len(active) >= 2

    def _reveal(self, p, reason):
        if p["revealed"] or not p["commit"]: return
        self.send(p, {"type":"REVEAL_REQUEST", "reason":reason})
        msg = None if p.get("disconnected") else self._next_message(p, self.timeouts["reveal_timeout"])
        secret = msg.get("secret") if msg and msg.get("type")=="REVEAL" else None
        salt = msg.get("salt") if msg and msg.get("type")=="REVEAL" else None
        bad = []
        if msg is None or msg.get("type") != "REVEAL": verdict = "NO_REVEAL"
        elif not verify_reveal(secret, salt, p["commit"]): verdict = "BAD_COMMIT"
        else:
            for h in p["history"]:
                if calculate_ab(secret, h["guess"]) != (h["a"], h["b"]): bad.append(h["turn_id"])
            verdict = "INCONSISTENT" if bad else "OK"
        if verdict != "OK": p["status"]="DQ"; p["alive"]=False
        p["revealed"] = True
        self.broadcast({"type":"REVEALED", "player":p["player_id"], "secret":secret if verdict=="OK" else None,
                        "salt":salt if verdict=="OK" else None, "verdict":verdict, "bad_turns":bad})

    def _valid_feedback(self, msg, turn):
        a,b = msg.get("a"),msg.get("b")
        return msg.get("turn_id")==turn and type(a) is int and type(b) is int and 0<=a<=4 and 0<=b<=4 and a+b<=4 and (a,b)!=(3,1)

    def play_phase(self):
        active_order = self.order[:]
        idx = 0
        while self.turn_id < self.timeouts["max_turns"] and sum(p["alive"] for p in self.players) > 1:
            guesser = None
            for _ in range(len(active_order)):
                p = active_order[idx % len(active_order)]; idx += 1
                if p["alive"]: guesser=p; break
            if guesser is None: break
            alive = [p for p in active_order if p["alive"]]
            responders = [p for p in alive if p is not guesser]
            self.turn_id += 1; turn = self.turn_id
            self.broadcast({"type":"TURN", "turn_id":turn, "guesser":guesser["player_id"], "alive":[p["player_id"] for p in alive]})
            gmsg = self._next_message(guesser, self.timeouts["guess_timeout"])
            guess = gmsg.get("guess") if gmsg and gmsg.get("type")=="GUESS" else None
            if not gmsg or gmsg.get("type")!="GUESS" or gmsg.get("turn_id")!=turn or not is_valid_number(guess):
                guesser["skips"] += 1
                if guesser["skips"] >= self.timeouts["max_skips"] or guesser["disconnected"]:
                    guesser["alive"] = False; guesser["status"]="FORFEIT"; guesser["out_turn"]=turn
                    self._reveal(guesser,"FORFEIT")
                self.broadcast({"type":"TURN_RESULT","turn_id":turn,"guesser":guesser["player_id"],"guess":None,"skipped":True,"results":[],"eliminated":[],"forfeited":[p["player_id"] for p in self.players if p["status"]=="FORFEIT"],"disqualified":[p["player_id"] for p in self.players if p["status"]=="DQ"]})
                continue
            guesser["skips"] = 0
            self.broadcast({"type":"GUESS_MADE","turn_id":turn,"guesser":guesser["player_id"],"guess":guess,"responders":[p["player_id"] for p in responders]})
            feedbacks = []
            # Collect all responses before revealing any response to anyone.
            for p in responders:
                msg = self._next_message(p, self.timeouts["feedback_timeout"])
                if msg and msg.get("type")=="FEEDBACK" and self._valid_feedback(msg,turn):
                    a,b=msg["a"],msg["b"]
                    p["history"].append({"turn_id":turn,"guess":guess,"a":a,"b":b})
                    feedbacks.append((p,a,b))
                else:
                    p["alive"]=False; p["status"]="FORFEIT"; p["out_turn"]=turn
                    self._reveal(p,"FORFEIT")
            results=[]; eliminated=[]; dqs=[]
            for p,a,b in feedbacks:
                # Public consistency check against every prior response.
                candidates = [s for s in self.all if all(calculate_ab(s,h["guess"])==(h["a"],h["b"]) for h in p["history"])]
                if not candidates:
                    p["alive"]=False; p["status"]="DQ"; p["out_turn"]=turn; dqs.append(p["player_id"])
                elif (a,b)==(4,0):
                    p["alive"]=False; p["status"]="GUESSED"; p["out_turn"]=turn; eliminated.append(p["player_id"])
                results.append({"player":p["player_id"],"a":a,"b":b})
            self.broadcast({"type":"TURN_RESULT","turn_id":turn,"guesser":guesser["player_id"],"guess":guess,"skipped":False,"results":results,
                            "eliminated":eliminated,"forfeited":[p["player_id"] for p in self.players if p["status"]=="FORFEIT"],
                            "disqualified":[p["player_id"] for p in self.players if p["status"]=="DQ"]})
            for p in responders:
                if p["status"] in ("GUESSED","DQ") and not p["revealed"]: self._reveal(p,"ELIMINATED" if p["status"]=="GUESSED" else "DISQUALIFIED")
        return self.turn_id

    def _ranking(self):
        cat={"SURVIVOR":0,"GUESSED":1,"FORFEIT":2,"DQ":3}
        key=lambda p:(cat[p["status"]],0 if p["status"]=="SURVIVOR" else -(p["out_turn"] or 0))
        ordered=sorted(self.players,key=key)
        rows=[]
        for p in ordered:
            rank=None if p["status"]=="DQ" else 1+sum(key(q)<key(p) for q in ordered if q["status"]!="DQ")
            rows.append({"player":p["player_id"],"status":p["status"],"out_turn":p["out_turn"],"rank":rank})
        return rows

    def finish_game(self):
        alive=sum(p["alive"] and p["status"]=="SURVIVOR" for p in self.players)
        reason="LAST_PLAYER" if alive<=1 else "MAX_TURNS" if self.turn_id>=self.timeouts["max_turns"] else "ABORTED"
        self.broadcast({"type":"GAME_OVER","game_id":self.game_id,"reason":reason,"turns":self.turn_id,"ranking":self._ranking()})

    def run_one_game(self):
        self.accept_players()
        if len([p for p in self.players if p["hello"] and not p["disconnected"]])<2:
            print("玩家不足，取消本局"); return
        if not self.commit_phase():
            self.broadcast({"type":"GAME_OVER","game_id":self.game_id,"reason":"ABORTED","turns":0,"ranking":self._ranking()}); return
        self.play_phase()
        for p in self.players:
            if p["commit"] and not p["revealed"]: self._reveal(p,"GAME_END")
        self.finish_game()

    def shutdown_game(self):
        self.running=False
        if self.server_socket:
            try:self.server_socket.close()
            except OSError:pass
        for p in self.players:
            p["closed"]=True
            try:p["socket"].shutdown(socket.SHUT_RDWR)
            except OSError:pass
            try:p["socket"].close()
            except OSError:pass
        for t in self.worker_threads:
            if t.is_alive():t.join(timeout=1)
        self.stop_bots()
        with self.log_lock:
            if not self.log_file.closed:self.log_file.flush();self.log_file.close()

    def start(self):
        game_no=0
        try:
            while self.games==0 or game_no<self.games:
                if game_no: self._new_game_state()
                game_no+=1
                print(f"\n========== 第 {game_no} 局 ==========")
                try:self.run_one_game()
                except OSError as exc:print("[伺服器錯誤]",exc)
                finally:self.shutdown_game()
        except KeyboardInterrupt:
            print("\n收到停止指令")
            if not self.log_file.closed:self.shutdown_game()
        print("伺服器已結束")


def main():
    ap=argparse.ArgumentParser(description="BC/1.0 幾A幾B伺服器")
    ap.add_argument("--host",default="0.0.0.0");ap.add_argument("--port",type=int,default=5040)
    ap.add_argument("--players",type=int,default=2);ap.add_argument("--bots",type=int,default=0)
    ap.add_argument("--guess-timeout",type=float,default=60);ap.add_argument("--feedback-timeout",type=float,default=60)
    ap.add_argument("--commit-timeout",type=float,default=30);ap.add_argument("--reveal-timeout",type=float,default=15)
    ap.add_argument("--max-turns",type=int,default=120);ap.add_argument("--max-skips",type=int,default=3)
    ap.add_argument("--games",type=int,default=1);ap.add_argument("--log-dir",default="logs")
    a=ap.parse_args(); GameServer(a.host,a.port,a.players,a.bots,a.log_dir,a.games,a.guess_timeout,a.feedback_timeout,a.commit_timeout,a.reveal_timeout,a.max_turns,a.max_skips).start()

if __name__=="__main__":main()
