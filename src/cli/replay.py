"""CLI: python -m src.cli.replay <run_id> [--execute] [--copy-inputs]"""

from __future__ import annotations

import argparse
import json

from src.control.replay import replay_run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assemble or reproduce a CellSpatio analysis run from its provenance"
    )
    parser.add_argument("run_id", help="Run ID whose snapshot should be restored")
    parser.add_argument("--repo", default=None, help="Repository root (default: cwd)")
    parser.add_argument("--execute", action="store_true", help="Re-run the recorded script")
    parser.add_argument("--copy-inputs", action="store_true", help="Copy inputs into replay dir")
    parser.add_argument("--analysis-root", default=None, help="Analysis root for package replay")
    parser.add_argument(
        "--stages", action="store_true", help="List fixed single-cell stage evidence"
    )
    parser.add_argument("--session", default=None, help="Session ID for --stages")
    args = parser.parse_args(argv)

    if args.stages:
        from src.control.stage_view import list_single_cell_stages

        try:
            result = list_single_cell_stages(
                args.run_id, args.session, args.repo or ".", store=None
            )
        except ValueError as exc:
            result = {"status": "error", "message": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "ok" else 1

    kwargs: dict[str, object] = {"repo_root": args.repo}
    if args.execute:
        kwargs["execute"] = True
    if args.copy_inputs:
        kwargs["copy_inputs"] = True
    if args.analysis_root:
        kwargs["analysis_root"] = args.analysis_root
    result = replay_run(args.run_id, **kwargs)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("restored", "reproduced") else 1


if __name__ == "__main__":
    raise SystemExit(main())
