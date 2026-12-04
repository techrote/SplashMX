"""Loopback-only owner evaluator for the existing SplashMX editor and Godot Web export."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import webbrowser

from splashmx.editor.authoring import AuthoringSession
from splashmx.editor.browser_runtime import BrowserRuntimeSession
from splashmx.editor.browser_server import BrowserBridge, BrowserHTTPServer

ROOT=Path(__file__).resolve().parents[1]


def read_examples(path: Path):
    manifest=json.loads((path/"manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema")!="splashmx.renaissance-examples/1":
        raise ValueError("Unsupported example manifest.")
    entries={}
    for entry in manifest["examples"]:
        slug=entry["slug"]
        if not re.fullmatch(r"[a-z0-9-]{1,64}",slug) or slug in entries:
            raise ValueError("Invalid example identity.")
        if entry["project_id"]!="renaissance-"+slug or entry["archive"]!=slug+".smxbackup":
            raise ValueError("Example manifest identity mismatch.")
        entries[slug]=entry
    return entries


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--examples-root",type=Path,default=ROOT/"examples")
    parser.add_argument("--godot-root",type=Path,default=ROOT/"build/web")
    parser.add_argument("--data-root",type=Path,default=ROOT/"data")
    parser.add_argument("--example",help="Example slug, or blank")
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    examples=read_examples(args.examples_root)
    if args.example is None:
        options=["blank",*examples]
        print("SplashMX — offline creative evaluator")
        print("0. Blank canvas")
        for index, entry in enumerate(examples.values(),1):
            print(f"{index}. {entry['title']}")
        choice=input("Choose a project [0]: ").strip() or "0"
        if not choice.isdigit() or int(choice)>=len(options):
            parser.error("Choose a displayed number.")
        args.example=options[int(choice)]
    if args.example!="blank" and args.example not in examples:
        parser.error("Unknown example slug.")
    slug=args.example
    entry=examples.get(slug)
    project_id=entry["project_id"] if entry else "local-project"
    store=args.data_root/(slug+".sqlite3")
    store.parent.mkdir(parents=True,exist_ok=True)
    fresh=not store.exists() and not Path(str(store)+".collaboration.sqlite3").exists()
    runtime=BrowserRuntimeSession(AuthoringSession.blank(project_id),store)
    if fresh and entry:
        archive=(args.examples_root/entry["archive"]).read_bytes()
        if hashlib.sha256(archive).hexdigest()!=entry["sha256"]:
            raise ValueError("Example archive digest mismatch.")
        runtime.import_recovery(archive)
        if str(runtime.authoring.document.project_revision_id)!=entry["project_revision_id"]:
            raise ValueError("Example revision mismatch.")
    bridge=BrowserBridge(runtime=runtime,store_path=store,godot_web_root=args.godot_root)
    try:
        if fresh and entry:
            bridge.apply({"action":"save","data":{}})
        server=BrowserHTTPServer(("127.0.0.1",0),bridge)
    except BaseException:
        bridge.close()
        raise
    url=f"http://127.0.0.1:{server.server_address[1]}"
    print(f"SMX032 READY {url}",flush=True)
    if entry:
        print(entry["guide"],flush=True)
    print("Save edits locally; close this console only after stopping Play.",flush=True)
    try:
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
