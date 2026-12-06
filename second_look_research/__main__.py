"""python -m second_look_research serve [--port 8781]   |   python -m second_look_research ask "question"   |   ... context"""
import argparse
import json
import sys

from . import agent, context, server


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="second_look_research")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the local research workspace")
    s.add_argument("--port", type=int, default=8781)
    s.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to serve beyond this machine (needs SLR_ACCESS_CODE)")
    a = sub.add_parser("ask", help="run one investigation in the terminal (sends case facts to the model provider)")
    a.add_argument("question")
    a.add_argument("--yes", action="store_true", help="confirm sending the case facts to the model provider")
    sub.add_parser("context", help="print the case facts the agent would send")
    args = p.parse_args(argv)

    if args.cmd == "serve":
        server.main(args.port, args.host)
    elif args.cmd == "context":
        print(context.for_model(context.build()))
    elif args.cmd == "ask":
        if not args.yes:
            print("This sends the de-identified case facts (see `context`) to the model provider. Re-run with --yes.", file=sys.stderr)
            return 2
        for ev in agent.run(args.question):
            if ev["type"] == "done":
                print(json.dumps(ev["report"], indent=1, ensure_ascii=False))
            elif ev["type"] == "thinking":
                continue
            else:
                print(json.dumps(ev, ensure_ascii=False)[:300], file=sys.stderr)
            if ev["type"] == "error":
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
