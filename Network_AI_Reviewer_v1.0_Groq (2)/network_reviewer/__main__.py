"""Autonomous CLI; no team integration and no arbitrary candidate execution."""
import argparse
import json
from pathlib import Path
import sys
from .groq_client import GroqClient, APIError, read_local_key, MODEL
from .events import ingest
from .contracts import RunnerReport,patch_digest
from .reviewer import review
from benchmark.run import run

def main(argv=None):
    p=argparse.ArgumentParser(description="Network AI Reviewer — autonomous evaluation")
    p.add_argument("--env",default=".env",help="local environment file")
    p.add_argument("--model",default=MODEL,choices=(MODEL,"openai/gpt-oss-20b"))
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("benchmark",help="offline independent tests")
    b.add_argument("--output",default="results")
    live=sub.add_parser("live-benchmark",help="run actual Groq review on built-in defect fixtures")
    live.add_argument("--output",default="live_results")
    live.add_argument("--limit",type=int,default=15,choices=range(1,16),metavar="1..15")
    sub.add_parser("check-api",help="actual minimal Groq inference")
    e=sub.add_parser("events",help="validate and publish event data")
    e.add_argument("--source",required=True); e.add_argument("--output",required=True)
    e.add_argument("--stations",nargs="+",required=True)
    r=sub.add_parser("review",help="static Groq review of an existing diff; never executes it")
    r.add_argument("--diff",required=True); r.add_argument("--files",required=True,nargs="+")
    r.add_argument("--allow",required=True,nargs="+"); r.add_argument("--task",required=True)
    r.add_argument("--output",default="review_result.json")
    r.add_argument("--confirm-send",action="store_true",help="confirm consent to send diff to Groq")
    args=p.parse_args(argv)
    try:
        if args.command=="benchmark":
            from benchmark.mutation_run import run as mutations
            return int(bool(run(args.output) | mutations(args.output)))
        if args.command=="events":
            result=ingest(args.source,args.output,set(args.stations))
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return 0 if result["status"]=="ready" else 1
        if args.command=="review" and not args.confirm_send:
            p.error("review requires --confirm-send: diff will be sent to Groq")
        client=GroqClient(read_local_key(args.env,prompt=sys.stdin.isatty()),model=args.model)
        if args.command=="check-api":
            print(json.dumps(client.healthcheck(),ensure_ascii=False))
            return 0
        if args.command=="live-benchmark":
            from benchmark.live import run_live
            return run_live(args.output,client,args.limit)
        diff=Path(args.diff).read_text(encoding="utf-8")
        report=RunnerReport("",patch_digest(diff),"not_run",1,())
        result=review(task=args.task,criteria=["static review only; Runner not executed"],diff=diff,
                      changed_files=tuple(args.files),allowed_files=set(args.allow),report=report,
                      llm=client,live_llm=True)
        Path(args.output).write_text(json.dumps(result.to_dict(),ensure_ascii=False,indent=2),encoding="utf-8")
        print(result.status, result.evidence["llm_mode"],args.output)
        return 0 if result.evidence["llm_mode"]=="live" else 1
    except APIError as error:
        print(f"Groq error: {error}",file=sys.stderr)
        return 2
    except (OSError,ValueError) as error:
        print(f"Operation failed: {type(error).__name__}",file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
