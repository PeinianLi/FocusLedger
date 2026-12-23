"""Commands for local, single-user time streams."""
import csv
from datetime import date
import json
from pathlib import Path
import sqlite3

from focusledger.config import load_config
from focusledger.services import personal_timeline as timeline


def register(subparsers):
    parser = subparsers.add_parser('observations',help='Local bank, mail and screenshot observations.')
    actions = parser.add_subparsers(dest='operation',required=True)
    add = actions.add_parser('import-bank',help='Check CSV by default. Use --apply to store with Windows DPAPI.')
    add.add_argument('account')
    add.add_argument('csv',type=Path)
    add.add_argument('--apply',action='store_true')
    remove = actions.add_parser('forget-bank',help='Remove a local bank alias and its stored transactions.')
    remove.add_argument('account')
    remove.add_argument('--confirm',action='store_true',required=True)
    read = actions.add_parser('show',help='Print only explicitly named streams. Output includes private fields.')
    read.add_argument('--day',type=date.fromisoformat,required=True)
    for source in ('mail','bank'):
        read.add_argument('--'+source,action='append',default=[])
    read.add_argument('--screens',action='store_true')
    for action in (add,read,remove):
        action.set_defaults(func=command)


def command(args):
    root = load_config().data_dir
    try:
        if args.operation=='import-bank':
            out=timeline.import_bank(root,args.account,args.csv,apply=args.apply)
        elif args.operation=='forget-bank':
            out={'removed':timeline.forget_bank(root,args.account)}
        else:
            out=timeline.show(root,args.day,bank=args.bank,mail=args.mail,screens=args.screens)
    except (UnicodeError, csv.Error, OSError, ImportError, sqlite3.Error,OverflowError):
        raise SystemExit('Check local files, permissions, UTF-8 CSV and Windows DPAPI support.') from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(out,ensure_ascii=False,indent=2))
