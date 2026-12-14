import argparse
import json
import sys
import time
from pathlib import Path

from . import discovery, formal, history, privacy, workflow
from .pilot import report, seed, step
from .store import Store, digest, encode


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".lab")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "seed",
        "run",
        "step",
        "pause",
        "resume",
        "report",
        "fit",
        "evaluate",
        "tick",
        "serve",
        "director",
    ):
        commands.add_parser(name)
    commands.add_parser("discover").add_argument("--generator", type=Path)
    reopen = commands.add_parser("reopen")
    reopen.add_argument("job")
    reopen.add_argument("reason")
    for name in ("freeze", "submit"):
        commands.add_parser(name).add_argument("file", type=Path)
    commands.add_parser("supersede").add_argument("claim")
    commands.add_parser("pin-owner").add_argument("file", type=Path)
    commands.add_parser("interval").add_argument("days", type=int)
    request = commands.add_parser("decision-message")
    request.add_argument("revision")
    request.add_argument("decision", choices=["approve", "reject"])
    decide = commands.add_parser("decide")
    decide.add_argument("revision")
    decide.add_argument("decision", choices=["approve", "reject"])
    decide.add_argument("signature", type=Path)
    for cmd in ("preview", "mock-release"):
        sub = commands.add_parser(cmd)
        sub.add_argument("claim")
        sub.add_argument("destination")
        if cmd == "mock-release":
            sub.add_argument("signature", type=Path)
    for cmd in ("review-plan", "review"):
        sub = commands.add_parser(cmd)
        sub.add_argument("packet", type=Path)
        sub.add_argument("provider", type=Path)
        sub.add_argument("commitment")
        sub.add_argument(
            "--semantic",
            action="store_true",
            help="Review only claim/target correspondence, check proof terms locally at assessment",
        )
        if cmd == "review":
            sub.add_argument("--approve-plan")
            sub.add_argument("--research-settings", type=Path)
    sub = commands.add_parser("assess")
    sub.add_argument("directory", type=Path)
    sub.add_argument("trial")
    sub.add_argument("commitment")
    commands.add_parser("charges")
    sub = commands.add_parser("reconcile")
    sub.add_argument("operation")
    sub.add_argument("cost_nusd", type=int)
    sub.add_argument("receipt")
    args = parser.parse_args()
    store = Store(args.root)
    try:
        if args.command in ("charges", "reconcile"):
            from . import model_calls

            if args.command == "reconcile":
                model_calls.reconcile(
                    store, args.operation, args.cost_nusd, args.receipt
                )
                report(store)
            with store.transaction():
                print(
                    json.dumps(
                        {
                            **model_calls.balance(store),
                            "outstanding": model_calls.outstanding(store),
                        },
                        indent=2,
                    )
                )
            return
        if args.command in ("review-plan", "review"):
            from . import providers, verifier

            packet = providers.parse(args.packet.read_bytes())
            provider = providers.Provider(**providers.parse(args.provider.read_bytes()))
            if args.command == "review-plan":
                manifest = verifier.plan(
                    packet, provider, args.commitment, semantic=args.semantic
                )
                print(digest(encode(manifest)))
                print(json.dumps(manifest, indent=2, ensure_ascii=False))
                print(f"Per call up to {provider.bound} nUSD for {len(packet)} calls")
                return
            trial = verifier.review(
                store,
                packet,
                provider,
                args.commitment,
                args.approve_plan,
                args.research_settings,
                semantic=args.semantic,
            )
            report(store)
            print(trial)
            return
        if args.command == "assess":
            from .evaluation import assess

            summary, path = assess(store, args.directory, args.trial, args.commitment)
            report(store)
            print(json.dumps(summary, indent=2))
            print(path)
            raise SystemExit(0 if summary["passed"] else 1)
        if args.command == "seed":
            seed(store)
        elif args.command == "discover":
            discovery.plan(store, args.generator)
        elif args.command == "fit":
            discovery.prepare_fit(store)
        elif args.command == "director":
            history.direct(store)
        elif args.command == "pin-owner":
            workflow.pin_owner(store, args.file.read_text())
        elif args.command == "decision-message":
            row = store.sql(
                "SELECT base FROM proposals WHERE status='pending' AND revision=?",
                (args.revision,),
            ).fetchone()
            if not row:
                parser.error("no pending revision")
            sys.stdout.buffer.write(
                encode(
                    {
                        "revision": args.revision,
                        "decision": args.decision,
                        "base": row[0],
                    }
                )
            )
            return
        elif args.command == "decide":
            workflow.decide(
                store, args.revision, args.decision, args.signature.read_bytes()
            )
        elif args.command == "interval":
            if args.days < 1:
                parser.error("positive interval required")
            store.sql(
                "UPDATE workflow SET interval_s=?,due=last+?",
                (args.days * 86400, args.days * 86400),
            )
        elif args.command == "preview":
            sys.stdout.buffer.write(
                encode(privacy.preview(store, args.claim, args.destination))
            )
            return
        elif args.command == "mock-release":
            privacy.release(
                store, args.claim, args.destination, args.signature.read_bytes()
            )
        elif args.command in ("evaluate", "tick"):
            workflow.tick(store, args.command == "evaluate")
        elif args.command == "reopen":
            store.reopen(args.job, args.reason)
        elif args.command == "freeze":
            obj = json.loads(args.file.read_text())
            spec = obj["spec"]
            for field in (
                "statement",
                "lean",
                "scope",
                "definitions",
                "prior",
                "assumptions",
            ):
                if field not in spec:
                    parser.error(f"missing {field}")
            with store.transaction():
                store.freeze(obj["name"], spec)
                print(store.claim(obj["name"])["spec"])
        elif args.command == "submit":
            print(formal.submit(store, **json.loads(args.file.read_text())))
        elif args.command == "supersede":
            formal.supersede(store, args.claim)
        elif args.command in ("pause", "resume"):
            store.pause(args.command == "pause")
        elif args.command in ("step", "run", "serve"):
            report(store)
            while True:
                if not step(store):
                    busy = store.sql("""SELECT 1 FROM jobs,control
                                        WHERE state='running' AND paused=0""").fetchone()
                    if args.command in ("run", "serve") and busy:
                        time.sleep(1)
                        continue
                    if args.command != "step":
                        history.direct(store)
                        workflow.tick(store)
                    if args.command == "serve":
                        report(store)
                        time.sleep(30)
                        continue
                    break
                report(store)
                if args.command == "step":
                    break
        report(store)
        print((store.root / "note.md").read_text())
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
