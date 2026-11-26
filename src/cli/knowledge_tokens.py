"""知识只读令牌管理 CLI：create / list / revoke。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.knowledge.tokens import KnowledgeTokenStore, default_token_db


def _store() -> KnowledgeTokenStore:
    """按环境变量或默认路径打开令牌库。"""
    override = os.environ.get("CELLSPATIO_KNOWLEDGE_TOKENS_DB", "").strip()
    return KnowledgeTokenStore(Path(override) if override else default_token_db())


def main(argv: list[str] | None = None) -> int:
    """签发、列出或撤销只读知识令牌。"""
    parser = argparse.ArgumentParser(description="CellSpatio 知识只读令牌")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="签发令牌")
    create.add_argument("--name", default="knowledge")
    create.add_argument("--per-minute", type=int, default=60)
    revoke = sub.add_parser("revoke", help="撤销令牌")
    revoke.add_argument("id")
    sub.add_parser("list", help="列出令牌")
    args = parser.parse_args(argv)
    if args.command == "create":
        record, token = _store().create(args.name, per_minute=max(1, args.per_minute))
        print(f"created {record['id']} ({record['name']})")
        print(token)
        return 0
    if args.command == "revoke":
        print("revoked" if _store().revoke(args.id) else "not found or already revoked")
        return 0
    for record in _store().list():
        state = "revoked" if record["revoked_at"] else "active"
        print(f"{record['id']}  {record['name']}  {state}  {record['per_minute']}/min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
