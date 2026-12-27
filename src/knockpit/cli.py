"""The `knockpit` command."""
import argparse
import json
import logging
import logging.handlers
import os
import shlex
import signal
import sys
from pathlib import Path

from . import DEFAULT_PORT, VERSION, client, hook, links, notify, window
from .agents import Agents
from .api import Api
from .archive import Archive
from .auth import Auth, load_key
from .held import Held
from .i18n import t as tr
from .paths import claude_folder, data_folder, private_folder, write_private
from .server import App, make_server
from .settings import Settings
from .store import Store

log = logging.getLogger("knockpit")
log.addHandler(logging.NullHandler())
WEB = Path(__file__).resolve().parent / "web"


def _port(text):
    if not text.isascii() or not text.isdigit() or int(text) > 65535:
        raise argparse.ArgumentTypeError("a number from 0 to 65535 is needed; 0 picks a free one")
    return int(text)


def _parser():
    ap = argparse.ArgumentParser(prog="knockpit", description="See what every Claude Code chat on this computer is doing, and which one is waiting for you.")
    ap.add_argument("--version", action="version", version=f"knockpit {VERSION}")
    ap.add_argument("--port", type=_port, default=DEFAULT_PORT, help=f"default: {DEFAULT_PORT}")
    ap.add_argument("--no-window", action="store_true", help="do not open a window, print the address")
    ap.add_argument("--demo", action="store_true", help="made-up chats; reads and changes nothing")
    sub = ap.add_subparsers(dest="command", metavar="{hook}")
    h = sub.add_parser("hook", help="answer question windows from the screen (optional)")
    h.add_argument("action", choices=("install", "remove", "status", "run"), help="'run' is what Claude Code starts")
    h.add_argument("--project", metavar="DIR", help="only for this project (.claude/settings.local.json) instead of all of them")
    return ap


def main(argv=None):
    args = _parser().parse_args(argv)
    if args.command == "hook":
        return _hook(args)
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        return _demo(args) if args.demo else _serve(args)
    except KeyboardInterrupt:
        return 0


def _quoted(path):
    if os.name != "nt":
        return shlex.quote(str(path))
    return f"'{path}'" if "$" in str(path) or "`" in str(path) else f'"{path}"'  # PowerShell fills in $names inside "


def _hook(args):
    if args.action == "run":
        hook.run(sys.stdin.buffer, sys.stdout)
        return 0
    Settings(data_folder())  # sets the language
    try:
        if args.action == "status":
            print(tr("hook.on" if hook.installed(args.project) else "hook.off", file=hook.settings_file(args.project)))
        else:
            path = hook.settings_file(args.project)
            if args.action == "install":
                hook.install(args.project)
                undo = f"knockpit hook remove --project {_quoted(Path(args.project).resolve())}" if args.project else "knockpit hook remove"
                print(tr("hook.installed", file=path, undo=undo))
            else:
                print(tr("hook.removed" if hook.remove(args.project) else "hook.absent", file=path))
        return 0
    except hook.HookError as e:
        print(f"{tr(str(e))}\n{hook.settings_file(args.project)}", file=sys.stderr)
        return 1


def _bind(port):
    try:
        return make_server(port)
    except (OSError, OverflowError):
        return None


def _busy(port):
    print(tr("cli.busy", port=port), file=sys.stderr)
    return 1


def _show(args, url):
    if args.no_window or not window.open_window(url):
        print(tr("cli.address", url=url), flush=True)
    else:
        print(tr("cli.running", url=url.split("?")[0]), flush=True)


def _demo(args):
    httpd = _bind(args.port) or _bind(0)
    if not httpd:
        return _busy(args.port)
    port = httpd.server_address[1]
    httpd.app = App(WEB, port)
    _show(args, f"http://127.0.0.1:{port}/?demo")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
    return 0


def _log_to(folder):
    try:
        h = logging.handlers.RotatingFileHandler(folder / "server.log", maxBytes=1 << 20, backupCount=1, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    except OSError:
        pass


def _serve(args):
    folder = private_folder(data_folder())
    settings = Settings(folder)
    other = client.running_port(folder)
    if other and client.known(other, folder):  # one server for a data folder: the hook looks for one only
        reply = client.ask(other, "/hook/ticket", {}, 5, folder)
        if reply and isinstance(reply.get("url"), str):
            _show(args, reply["url"])
            return 0
    httpd = _bind(args.port)
    if not httpd:
        reply = client.ask(args.port, "/hook/ticket", {}, 5, folder)
        if reply and isinstance(reply.get("url"), str):  # already running: only show it
            _show(args, reply["url"])
            return 0
        return _busy(args.port)
    _log_to(folder)
    port, auth, held = httpd.server_address[1], Auth(load_key(folder, create=True)), Held()
    projects = claude_folder() / "projects"
    agents = Agents(claude_folder() / "sessions", settings)
    store = Store(projects, settings, agents=agents.latest, held=held.open, own_dismissed=folder / "dismissed.json")
    api = Api(store, folder, Archive(folder, projects), settings, held, links.open_url, links.reveal)
    app = httpd.app = App(WEB, port, api, auth, agents, lambda title, text, job: notify.send(title, text, app.link(86400, job), job))
    state = folder / "server.json"
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # `kill` cleans up like Ctrl+C
    started = False
    try:
        app.safe_scan()
        app.start()
        write_private(state, json.dumps({"port": port, "pid": os.getpid()}))
        started = True
        log.info("started on 127.0.0.1:%s", port)
        _show(args, app.link(600 if args.no_window else 60))  # the browser needs it at once; other users could see it in the process list
        httpd.serve_forever()
    finally:
        app.stop()
        httpd.server_close()
        if started and client.running_port(folder) == port:
            state.unlink(missing_ok=True)
    return 0
