"""Local mailbox metadata controls."""
import json
import sqlite3
from pathlib import Path

from focusledger.config import load_config
from focusledger.services import mail_sensor, outlook_bridge


def register(subparsers):
    mail = subparsers.add_parser("mail", help="Combine mailbox activity from classic Outlook and local exports.")
    actions = mail.add_subparsers(required=True)
    show = actions.add_parser("outlook-list", help="Show delivery store codes in running classic Outlook.")
    show.set_defaults(func=cmd_mail, action="list")
    link = actions.add_parser("link", help="Bind one local alias to an Outlook store code.")
    link.add_argument("account")
    link.add_argument("code")
    link.set_defaults(func=cmd_mail, action="link")
    sync = actions.add_parser("sync", help="Read selected classic Outlook metadata on demand.")
    sync.add_argument("--account", help="Only this alias. Defaults to all linked stores.")
    sync.add_argument("--days", type=int, default=28)
    sync.set_defaults(func=cmd_mail, action="sync")
    overview = actions.add_parser("overview", help="Combined counts with separate account breakdowns.")
    overview.add_argument("--days", type=int, default=28)
    overview.set_defaults(func=cmd_mail, action="overview")
    add = actions.add_parser("import", help="Import EML or mbox metadata to a separate local database.")
    add.add_argument("account", help="Local alias, e.g. school")
    add.add_argument("source", type=Path)
    add.add_argument("--folder", choices=("sent", "inbox", "unknown"), default="unknown")
    add.add_argument("--preview", action="store_true", help="Check this batch in memory without writing.")
    add.set_defaults(func=cmd_mail, action="import")
    stats = actions.add_parser("brief", help="Summarize a single account.")
    stats.add_argument("account")
    stats.add_argument("--days", type=int, default=28)
    stats.set_defaults(func=cmd_mail, action="brief")
    forget = actions.add_parser("forget", help="Delete the local imported metadata for an alias.")
    forget.add_argument("account")
    forget.add_argument("--yes", action="store_true", required=True)
    forget.set_defaults(func=cmd_mail, action="forget")


def cmd_mail(args):
    db = load_config().data_dir / "mail" / "metadata.sqlite3"
    try:
        if args.action == "list":
            result = outlook_bridge.available()
        elif args.action == "link":
            result = outlook_bridge.link(db, args.account, args.code)
        elif args.action == "sync":
            result = outlook_bridge.sync(db, args.days, args.account)
        elif args.action == "overview":
            result = outlook_bridge.overview(db, args.days)
        elif args.action == "import":
            result = mail_sensor.ingest(db, args.account, args.source, args.folder, preview=args.preview)
        elif args.action == "brief":
            result = mail_sensor.brief(db, args.account, args.days)
        else:
            result = {"removed": mail_sensor.forget(db, args.account)}
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))
