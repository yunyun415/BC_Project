"""Root command-line entry point for BC/1.0."""
import argparse
from network.server import GameServer
from network.client import GameClient
from players.ai import AIPlayer


def main():
    parser=argparse.ArgumentParser(description="BC/1.0 幾A幾B網路對戰系統")
    subs=parser.add_subparsers(dest="command",required=True)
    sp=subs.add_parser("server",help="啟動伺服器")
    sp.add_argument("--host",default="0.0.0.0");sp.add_argument("--port",type=int,default=5040)
    sp.add_argument("--players",type=int,default=2);sp.add_argument("--bots",type=int,default=0)
    sp.add_argument("--guess-timeout",type=float,default=60);sp.add_argument("--feedback-timeout",type=float,default=60)
    sp.add_argument("--commit-timeout",type=float,default=30);sp.add_argument("--reveal-timeout",type=float,default=15)
    sp.add_argument("--max-turns",type=int,default=120);sp.add_argument("--max-skips",type=int,default=3)
    sp.add_argument("--games",type=int,default=1);sp.add_argument("--log-dir",default="logs")
    cp=subs.add_parser("client",help="啟動人類玩家")
    cp.add_argument("--host",required=True);cp.add_argument("--port",type=int,default=5040);cp.add_argument("--name",required=True);cp.add_argument("--team",default="G00")
    ap=subs.add_parser("ai",help="啟動 AI 玩家")
    ap.add_argument("--host",required=True);ap.add_argument("--port",type=int,default=5040);ap.add_argument("--name",required=True);ap.add_argument("--team",default="G00");ap.add_argument("--quiet",action="store_true")
    a=parser.parse_args()
    try:
        if a.command=="server":
            GameServer(a.host,a.port,a.players,a.bots,a.log_dir,a.games,a.guess_timeout,a.feedback_timeout,a.commit_timeout,a.reveal_timeout,a.max_turns,a.max_skips).start()
        elif a.command=="client":GameClient(a.host,a.port,a.name,a.team).start()
        else:AIPlayer(a.host,a.port,a.name,a.team,a.quiet).run()
    except ValueError as e:parser.error(str(e))

if __name__=="__main__":main()
