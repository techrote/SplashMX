"""Extract the produced ZIP and exercise its own Python and local editor startup."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import tempfile
import threading
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


def smoke():
    with tempfile.TemporaryDirectory() as tmp:
        bundle=Path(tmp)/"extracted"
        shutil.unpack_archive(ROOT/"artifacts/renaissance-windows.zip",bundle)
        manifest=json.loads((bundle/"examples/manifest.json").read_text(encoding="utf-8"))
        entry=manifest["examples"][0]
        env=dict(os.environ)
        env.update(PYTHONHOME=str(bundle/"python"),PYTHONPATH=str(bundle/"src"),PYTHONNOUSERSITE="1")
        command=[str(bundle/"python/python.exe"),"-B","-s",str(bundle/"tools/launch_renaissance_evaluator.py"),"--example",entry["slug"],"--no-browser"]
        proc=subprocess.Popen(command,cwd=bundle,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
        lines=queue.Queue()
        thread=threading.Thread(target=lambda:[lines.put(line) for line in proc.stdout],daemon=True)
        thread.start()
        try:
            url=None
            for _ in range(20):
                line=lines.get(timeout=15)
                if line.startswith("SMX032 READY "):
                    url=line.strip().split()[-1]
                    break
            if not url:
                raise RuntimeError("Extracted evaluator did not advertise a local URL.")
            with urllib.request.urlopen(url+"/api/state",timeout=10) as response:
                state=json.load(response)["state"]
            assert state["canonical"]["project_id"]==entry["project_id"]
            assert state["canonical"]["project_revision_id"]==entry["project_revision_id"]
            assert state["godot_player"]["available"]
            assert state["storage"]["state"]=="saved"
            with urllib.request.urlopen(url+"/godot/index.html",timeout=10) as response:
                assert response.status==200
            request=urllib.request.Request(url+"/api/action",
                data=json.dumps({"action":"play","data":{}}).encode(),headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(request,timeout=10) as response:
                assert json.load(response)["state"]["runtime"]["mode"]=="play"
            with urllib.request.urlopen(url+"/api/godot-play-projection",timeout=10) as response:
                projection=json.load(response)["projection"]
            assert len(projection["things"])==entry["visible_things"]
            return {"source_sha":manifest["source_sha"],"extracted_bundled_python_startup":"pass",
                    "canonical_example_loaded":"pass","web_runtime_served":"pass","play_projection":"pass",
                    "actual_windows_browser_rendering":"not-run"}
        finally:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()


if __name__=="__main__":
    evidence=smoke()
    output=ROOT/"artifacts/renaissance-windows-startup.json"
    output.write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(evidence,indent=2))
