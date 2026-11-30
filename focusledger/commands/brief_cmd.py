"""Read and optionally copy a local activity brief."""
import json
import shutil
import subprocess
import sys

from focusledger.config import load_config
from focusledger.services import mcp
from focusledger.services.context import local_brief
from focusledger.services.mcp_privacy import LEVELS


def register(subparsers):
    parser = subparsers.add_parser("brief", help="Show a brief of recent activity.")
    parser.add_argument("--minutes", type=int, default=60, help="Minutes to look back (default: 60).")
    parser.add_argument("--privacy", choices=LEVELS, help="Override the configured brief_privacy.")
    parser.add_argument("--json", action="store_true", help="Show the structured brief.")
    parser.add_argument("--copy", action="store_true", help="Also copy the displayed output.")
    parser.set_defaults(func=cmd_brief)


def copy_text(text):
    if sys.platform == "win32":
        # clip.exe accepts UTF-16LE from a pipe, independent of the console code page.
        command, encoding = ["clip.exe"], "utf-16-le"
    elif sys.platform == "darwin":
        command, encoding = ["pbcopy"], "utf-8"
    elif shutil.which("wl-copy"):
        command, encoding = ["wl-copy"], "utf-8"
    elif shutil.which("xclip"):
        command, encoding = ["xclip", "-selection", "clipboard"], "utf-8"
    elif shutil.which("xsel"):
        command, encoding = ["xsel", "--clipboard", "--input"], "utf-8"
    else:
        raise ValueError("No clipboard tool available. Use wl-copy, xclip or xsel, or copy the printed brief.")
    subprocess.run(command, input=text.encode(encoding), check=True)


def cmd_brief(args):
    try:
        brief, text = local_brief(load_config(), level=args.privacy, minutes=args.minutes)
        output = json.dumps(brief, ensure_ascii=False, indent=2) if args.json else text
        if sys.stdout is not None:  # pythonw shortcuts have no console.
            if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            sys.stdout.write(output)
        if args.copy:
            copy_text(output)
    except (mcp.LedgerUnavailable, ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
