import argparse
import json
import sys
import time
from pathlib import Path

from . import discovery, formal, history, library, privacy, workflow
from .pilot import report, seed, step, tool_trial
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
        "tool-trial",
    ):
        commands.add_parser(name)
    tools = commands.add_parser("tools", help="search private mathematical tools")
    tools.add_argument("query", nargs="?", default="")
    tools.add_argument("--id")
    tools.add_argument("--all-versions", action="store_true")
    for name in ("save-tool", "apply-tool"):
        commands.add_parser(name).add_argument("file", type=Path)
    commands.add_parser("discover").add_argument("--generator", type=Path)
    reopen = commands.add_parser("reopen")
    reopen.add_argument("job")
    reopen.add_argument("reason")
    commands.add_parser("freeze").add_argument("file", type=Path)
    submit = commands.add_parser("submit")
    submit.add_argument("file", type=Path)
    submit.add_argument(
        "--verifier", help="installed verifier version, initially builtin-v1"
    )
    commands.add_parser("verification-history").add_argument("claim", nargs="?")
    replay = commands.add_parser(
        "reverify", help="recheck stored formal proofs without rerunning research"
    )
    mode = replay.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true")
    mode.add_argument(
        "--affected-only",
        action="store_true",
        help="changed, suspended or selected arguments",
    )
    scope = replay.add_mutually_exclusive_group()
    scope.add_argument("--claim")
    scope.add_argument("--proof", help="argument ID from verification-history")
    scope.add_argument("--from-verifier", help="version that last checked an argument")
    replay.add_argument(
        "--verifier",
        help="override the lab default or each proof's previous verifier",
    )
    replay.add_argument("--dry-run", action="store_true")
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
    sub = commands.add_parser(
        "research-plan", help="freeze a bounded hosted research campaign"
    )
    sub.add_argument("objective", type=Path)
    sub.add_argument("provider", type=Path)
    sub.add_argument("--reader", type=Path)
    sub.add_argument(
        "--brief", type=Path, help="approved opening director decision JSON"
    )
    sub.add_argument("--max-calls", type=int)
    sub.add_argument(
        "--max-retries",
        type=int,
        default=0,
        choices=(0, 1, 2),
        help="extra calls for confirmed truncation, at most one per turn",
    )
    sub.add_argument(
        "--role-tokens", type=Path, help="JSON mapping roles to initial token limits"
    )
    sub.add_argument(
        "--local-search", action="store_true", help="generate additional SAT challenges"
    )
    sub.add_argument(
        "--local-close",
        action="store_true",
        help="finish SAT locally after the last review or replayed refutation",
    )
    sub.add_argument("--continue-from", help="pin successful turns from a failed plan")
    sub.add_argument("--rounds", type=int, required=True)
    sub.add_argument("--cap-nusd", type=int, required=True)
    sub = commands.add_parser("research")
    sub.add_argument("--approve-cohort")
    sub.add_argument("--approve-plan", required=True)
    sub.add_argument("--research-settings", type=Path)
    sub.add_argument(
        "--one", action="store_true", help="make at most one new provider request"
    )
    commands.add_parser("research-status").add_argument("plan")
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
        if args.command in ("research-plan", "research", "research-status"):
            from . import providers, research, research_calls

            try:
                if args.command == "research-plan":
                    manifest = research.plan(
                        store,
                        providers.parse(args.objective.read_bytes()),
                        providers.Provider(
                            **providers.parse(args.provider.read_bytes())
                        ),
                        args.rounds,
                        args.cap_nusd,
                        providers.Provider(**providers.parse(args.reader.read_bytes()))
                        if args.reader
                        else None,
                        max_calls=args.max_calls,
                        max_retries=args.max_retries,
                        role_tokens=providers.parse(args.role_tokens.read_bytes())
                        if args.role_tokens
                        else None,
                        local_search=args.local_search,
                        local_close=args.local_close,
                        continue_from=args.continue_from,
                        brief=providers.parse(args.brief.read_bytes())
                        if args.brief
                        else None,
                    )
                    key = store.put(manifest)
                    result = {
                        "plan": key,
                        **manifest,
                        "budget_preview": research_calls.preview(store, key, manifest),
                    }
                elif args.command == "research-status":
                    result = research.status(store, args.plan)
                else:
                    result = research.run(
                        store,
                        approve_plan=args.approve_plan,
                        approve_cohort=args.approve_cohort,
                        settings=args.research_settings,
                        one=args.one,
                    )
            except (ValueError, TypeError, KeyError, RuntimeError, OSError) as exc:
                parser.error(str(exc))
            if (
                args.command == "research"
                and result["records"]
                and not result["records"][-1].get("next")
            ):
                # An installed user path unit coalesces notifications during a capture.
                # Backup downtime must never change a campaign's result.
                try:
                    request = Path.home() / ".local/share/math-research/request"
                    if request.is_file():
                        request.touch()
                except OSError:
                    pass
            print(json.dumps(result, indent=2, ensure_ascii=False))
            if (
                args.command == "research"
                and result["records"]
                and result["records"][-1].get("failed")
            ):
                raise SystemExit(1)
            return
        if args.command == "tools":
            with store.transaction():
                result = library.search(
                    store, args.query, name=args.id, all_versions=args.all_versions
                )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return
        if args.command in ("save-tool", "apply-tool"):
            try:
                result = library.submit(
                    store,
                    json.loads(args.file.read_text()),
                    application=args.command == "apply-tool",
                )
            except (ValueError, TypeError) as exc:
                parser.error(str(exc))
            report(store)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return
        if args.command in ("reverify", "verification-history"):
            from . import reverification

            try:
                if args.command == "verification-history":
                    records = reverification.records(store, args.claim)
                    print(json.dumps(records, indent=2))
                    return
                result = reverification.reverify(
                    store,
                    all_proofs=args.all,
                    verifier=args.verifier,
                    claim=args.claim,
                    proof=args.proof,
                    from_verifier=args.from_verifier,
                    dry_run=args.dry_run,
                )
            except (ValueError, PermissionError) as exc:
                parser.error(str(exc))
            if not args.dry_run:
                report(store)
            print(json.dumps(result, indent=2))
            raise SystemExit(1 if result["failed"] else 0)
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
        elif args.command == "tool-trial":
            tool_trial(store)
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
            try:
                key = formal.submit(
                    store, verifier=args.verifier, **json.loads(args.file.read_text())
                )
            finally:
                report(store)
            print(key)
            print((store.root / "note.md").read_text())
            return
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
