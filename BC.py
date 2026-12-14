
import argparse

from network.server import GameServer
from network.client import GameClient
from players.ai import AIPlayer


def main():
    parser = argparse.ArgumentParser(
        description="BC/1.0 幾A幾B網路對戰系統"
    )

    subparsers = parser.add_subparsers(
        dest="command",
        required=True
    )

    # Server
    server_parser = subparsers.add_parser("server")
    server_parser.add_argument("--host", default="0.0.0.0")
    server_parser.add_argument("--port", type=int, default=5040)
    server_parser.add_argument("--players", type=int, default=2)
    server_parser.add_argument("--bots", type=int, default=0)
    server_parser.add_argument("--guess-timeout", type=int, default=60)
    server_parser.add_argument("--feedback-timeout", type=int, default=60)
    server_parser.add_argument("--commit-timeout", type=int, default=30)
    server_parser.add_argument("--reveal-timeout", type=int, default=15)
    server_parser.add_argument("--max-turns", type=int, default=120)
    server_parser.add_argument("--max-skips", type=int, default=3)
    server_parser.add_argument("--games", type=int, default=1)
    server_parser.add_argument("--log-dir", default="logs")

    # Client
    client_parser = subparsers.add_parser("client")
    client_parser.add_argument("--host", default="127.0.0.1")
    client_parser.add_argument("--port", type=int, default=5040)
    client_parser.add_argument("--name", required=True)
    client_parser.add_argument("--team", default="G00")

    # AI
    ai_parser = subparsers.add_parser("ai")
    ai_parser.add_argument("--host", default="127.0.0.1")
    ai_parser.add_argument("--port", type=int, default=5040)
    ai_parser.add_argument("--name", required=True)
    ai_parser.add_argument("--team", default="G00")
    ai_parser.add_argument("--quiet", action="store_true")

    args = parser.parse_args()

    if args.command == "server":
        if args.bots > 0:
            parser.error("目前 Server 尚未完成自動 Bot 功能")

        server = GameServer(
            host=args.host,
            port=args.port,
            player_count=args.players
        )
        server.start()

    elif args.command == "client":
        client = GameClient(
            args.host,
            args.port,
            args.name
        )
        client.start()

    elif args.command == "ai":
        ai = AIPlayer(
            args.host,
            args.port,
            args.name
        )
        ai.run()


if __name__ == "__main__":
    main()
