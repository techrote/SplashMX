"""Package a Windows evaluator candidate with an isolated Python and exact Godot export."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"artifacts/renaissance-windows"
EXAMPLES=ROOT/"artifacts/renaissance-examples"


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def package():
    if sys.platform!="win32":
        raise RuntimeError("Build this candidate on the Windows qualification runner.")
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    python_root=Path(sys.base_prefix)
    shutil.copytree(python_root,OUT/"python",ignore=shutil.ignore_patterns("__pycache__","*.pyc","site-packages"))
    shutil.copytree(ROOT/"src",OUT/"src",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    shutil.copytree(ROOT/"build/web",OUT/"build/web")
    shutil.copytree(EXAMPLES,OUT/"examples")
    (OUT/"tools").mkdir()
    shutil.copy2(ROOT/"tools/launch_renaissance_evaluator.py",OUT/"tools")
    shutil.copy2(ROOT/"docs/implementation/INTERACTIVE-MEDIA-AUTHORING-001.md",OUT/"AUTHOR-GUIDE.md")
    (OUT/"Start-SplashMX.cmd").write_text(
        '@echo off\nsetlocal\ncd /d "%~dp0"\nset "PYTHONHOME=%~dp0python"\n'
        'set "PYTHONPATH=%~dp0src"\nset "PYTHONNOUSERSITE=1"\n'
        '"%~dp0python\\python.exe" -B -s "%~dp0tools\\launch_renaissance_evaluator.py" %*\n'
        'exit /b %errorlevel%\n',encoding="ascii")
    manifest=json.loads((EXAMPLES/"manifest.json").read_text(encoding="utf-8"))
    if manifest["source_sha"]!=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip():
        raise RuntimeError("Example source differs from package source.")
    (OUT/"evaluator-manifest.json").write_text(json.dumps({
        "schema":"splashmx.renaissance-windows-evaluator/1",
        "source_sha":manifest["source_sha"],"python_version":sys.version,
        "godot_web_files":{str(p.relative_to(OUT)).replace("\\","/"):digest(p) for p in sorted((OUT/"build/web").rglob("*")) if p.is_file()},
        "example_manifest_sha256":digest(OUT/"examples/manifest.json"),
        "disposition":"Experimental / Draft/HOLD",
    },indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return shutil.make_archive(str(OUT),"zip",OUT)


if __name__=="__main__":
    print(package())
