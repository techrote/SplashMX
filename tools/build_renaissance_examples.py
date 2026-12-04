"""Build exact editable examples through the production authoring/recovery APIs.

No project-specific Godot script, alternative persistence, or unchecked JSON model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from splashmx.editor.authoring import AuthoringSession, CLICKED_PORT_ID, CHANGE_COLOUR_PORT_ID
from splashmx.editor.browser_runtime import BrowserRuntimeSession
from splashmx.editor.godot_play import build_editor_godot_play_projection


class Scene:
    def __init__(self, slug, title, guide, background="#14243a"):
        self.slug, self.title, self.guide = slug, title, guide
        self.session = AuthoringSession.blank("renaissance-" + slug)
        self.box("Backdrop", 0, 0, 640, 360, background, layer=-100)
        self.source = self.box("Activate colour", 24, 304, 106, 36, "#f4bf57", layer=30)
        self.targets = {}

    def box(self, label, x, y, width, height, fill, *, shape="rectangle", layer=0, rotation=0):
        return self.session.create_thing(label=label, authored_state={"visual": {
            "x": x, "y": y, "width": width, "height": height, "fill": fill,
            "shape": shape, "layer": layer, "rotation": rotation,
        }})

    def track(self, tid, prop, values):
        self.session.edit_visual_timeline(tid, property_name="visual." + prop,
            keyframes=[{"tick": tick, "value": value} for tick, value in values])

    def activate(self, tid, fill):
        self.session.attach_visual_rule(tid, fill=fill)
        self.session.connect_named(source_thing_id=self.source, source_port_id=CLICKED_PORT_ID,
            target_thing_id=tid, target_port_id=CHANGE_COLOUR_PORT_ID)
        self.targets[str(tid)] = fill


def kinetic_poster():
    s = Scene("kinetic-poster", "Kinetic poster",
              "Watch the staggered moving panels; click the gold rectangle at the lower left to illuminate the composition.")
    for i, colour in enumerate(("#376796", "#8257aa", "#287f83", "#bd656d")):
        x = 65 + i * 134
        bar = s.box(f"Moving panel {i + 1}", x, 76, 86, 140, colour)
        s.track(bar, "y", [(0, 76), (20 + 10*i, 35 + 8*i), (90, 76)])
        s.track(bar, "rotation", [(0, -12), (45, 12), (90, 0)])
        s.activate(bar, ("#fce4ac", "#86ddd1", "#fca5a5", "#b0c8ff")[i])
    return s


def orbit_study():
    s = Scene("orbit-study", "Orbit diagram",
              "Watch a body trace a keyframed path around the central disc. Click the gold rectangle to change the moving body's colour. This is a drawn path, not an orbital-physics simulation.",
              "#111e30")
    s.box("Orbit centre", 280, 130, 80, 80, "#e3a657", shape="ellipse")
    for i, (x, y) in enumerate(((175, 155), (305, 40), (435, 155), (305, 270))):
        s.box(f"Path marker {i + 1}", x, y, 20, 20, "#37506e", shape="ellipse")
    body = s.box("Orbiting body", 165, 145, 40, 40, "#84b9ea", shape="ellipse", layer=10)
    s.track(body, "x", [(0, 165), (30, 295), (60, 425), (90, 295), (120, 165)])
    s.track(body, "y", [(0, 145), (30, 30), (60, 145), (90, 260), (120, 145)])
    s.activate(body, "#f6a1ad")
    return s


def kinetic_sculpture():
    s = Scene("kinetic-sculpture", "Kinetic sculpture",
              "Three rotating beams make a mechanical-looking composition. The gold rectangle recolours the beams; Play again restarts authored motion.")
    s.box("Pedestal", 175, 240, 290, 40, "#455875")
    for i, color in enumerate(("#a678d2", "#6fcac2", "#e69f75")):
        beam = s.box(f"Beam {i + 1}", 220 + 22*i, 72 + 32*i, 176 - 22*i, 20, color, layer=5+i)
        s.track(beam, "rotation", [(0, -65 + 30*i), (45, 50 - 20*i), (100, -40 + 20*i)])
        s.activate(beam, ("#e0b8ff", "#d4fff2", "#ffd6a1")[i])
    return s


def triptych():
    s = Scene("chromatic-triptych", "Chromatic triptych",
              "Three animated panels form a visual storyboard. Click gold to reveal all three accents; click a coloured panel to invoke its own Rule. This is not a branching narrative engine.")
    for i, color in enumerate(("#294d73", "#513961", "#3d665b")):
        x = 44 + i*188
        s.box(f"Panel frame {i + 1}", x, 38, 174, 242, color)
        accent = s.box(f"Panel accent {i + 1}", x+35, 78, 104, 104, "#8193ad", shape="ellipse", layer=4)
        s.track(accent, "width", [(0,104),(30,72),(60,104)])
        s.track(accent, "height", [(0,104),(30,132),(60,104)])
        s.activate(accent, ("#fdca8e","#f2a7d5","#93e0bc")[i])
    return s


def control_board():
    s = Scene("control-board", "Visual control board",
              "The gold control changes all three lamps. The blue control changes only the centre lamp. Click any lamp to invoke its own Rule.")
    s.box("Console body", 46, 30, 548, 250, "#31465e", layer=-10)
    secondary = s.box("Centre lamp control", 154, 304, 106, 36, "#6aa5dc", layer=30)
    for i, fill in enumerate(("#a4f1c1", "#ffbf70", "#b3bbff")):
        x=92+i*162
        s.box(f"Lamp housing {i + 1}", x, 75, 132, 142, "#152437")
        lamp = s.box(f"Lamp {i+1}", x+26, 104, 80, 80, "#596b82", shape="ellipse", layer=6)
        s.track(lamp, "y", [(0,104),(30,117),(60,104)])
        s.activate(lamp, fill)
        if i==1:
            s.session.connect_named(source_thing_id=secondary, source_port_id=CLICKED_PORT_ID,
                target_thing_id=lamp, target_port_id=CHANGE_COLOUR_PORT_ID)
    return s


def modular_tiles():
    s = Scene("modular-tiles", "Reusable tile gallery",
              "The three tiles share one Definition, including a local colour Rule template. Concrete attachments are independently editable. Gold activates all three colours.")
    frame=s.box("Tile base", 50, 65, 152, 200, "#35536e")
    accent=s.box("Tile accent", 86, 106, 80, 80, "#6e9ac3", shape="ellipse", layer=5)
    s.track(accent, "y", [(0,106),(30,135),(60,106)])
    s.session.attach_visual_rule(accent,fill="#a7ebc1")
    root=s.session.group_things([frame,accent], label="Tile")
    definition=s.session.make_reusable(root)
    original=s.session.document.instances[root]
    element=next(e for e,t in original.thing_by_element.items() if t==accent)
    roots=[root, s.session.instantiate_reusable(definition, offset_x=194, offset_y=0),
           s.session.instantiate_reusable(definition, offset_x=388, offset_y=0)]
    for i, instance_root in enumerate(roots):
        tid=s.session.document.instances[instance_root].thing_by_element[element]
        fill=("#a7ebc1","#f4bb95","#c8b8fa")[i]
        rule=next(iter(s.session.document.things[tid].behaviours.values()))
        if i:
            s.session.update_visual_rule(tid,rule.attachment_id,fill=fill)
        s.session.connect_named(source_thing_id=s.source,source_port_id=CLICKED_PORT_ID,
            target_thing_id=tid,target_port_id=CHANGE_COLOUR_PORT_ID)
        s.targets[str(tid)]=fill
    return s


def wave_study():
    s = Scene("wave-study", "Wave motion study",
              "Six discs move through staggered keyframes. Gold changes the palette. This is authored kinematics, not a fluid or wave solver.")
    for i in range(6):
        disc=s.box(f"Wave disc {i+1}", 44+94*i, 132, 66, 66, "#6586aa", shape="ellipse")
        peak=22+10*i
        s.track(disc,"y",[(0,132),(peak,44+12*i),(peak+25,210-8*i),(112,132)])
        s.activate(disc,("#c4e9ff","#b4d9ff","#a5d8dd","#8bdfc2","#b4edb4","#d9f2ae")[i])
    return s


def target_board():
    s=Scene("target-board","Interactive target board",
            "Click each target to reveal its colour; the gold rectangle reveals every target. There is no timer, collision simulation, or score counter.")
    for i, (x,y,colour) in enumerate(((80,65,"#ed9a8e"),(282,125,"#8fd9b3"),(480,55,"#b3a4f4"))):
        s.box(f"Target surround {i+1}", x-10, y-10, 94,94,"#455a73", shape="ellipse")
        target=s.box(f"Target {i+1}",x,y,74,74,"#8196ae",shape="ellipse",layer=5)
        s.track(target,"rotation",[(0,0),(30,45),(60,0)])
        s.activate(target,colour)
    return s


BUILDERS=(kinetic_poster,orbit_study,kinetic_sculpture,triptych,control_board,modular_tiles,wave_study,target_board)


def build_examples(output: Path, source_sha: str):
    if not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("Provide the exact checked-out source commit SHA.")
    output.mkdir(parents=True, exist_ok=True)
    manifest={"schema":"splashmx.renaissance-examples/1","source_sha":source_sha,"examples":[]}
    with tempfile.TemporaryDirectory() as tmp:
        for builder in BUILDERS:
            scene=builder()
            project=scene.session.project
            project_id=str(project.document.project_id)
            revision=str(project.document.project_revision_id)
            runtime=BrowserRuntimeSession(scene.session,Path(tmp)/(scene.slug+".sqlite3"))
            archive=runtime.export_recovery()
            restored=BrowserRuntimeSession(AuthoringSession.blank(project_id),Path(tmp)/(scene.slug+"-roundtrip.sqlite3"))
            restored.import_recovery(archive)
            if restored.authoring.project != project or restored.export_recovery() != archive:
                raise RuntimeError("Recovery changed authored semantics or archive bytes: "+scene.slug)
            projection=build_editor_godot_play_projection(restored.authoring.project)
            if len(projection["things"])<5 or not any(t["timeline_tracks"] for t in projection["things"]):
                raise RuntimeError("Insufficient authored composition: "+scene.slug)
            restored.play()
            affected=restored.dispatch_pointer_event(scene.source, {"pointer":"primary"})
            if set(map(str,affected))!=set(scene.targets):
                raise RuntimeError("Connection dispatch mismatch: "+scene.slug)
            for target in affected:
                if restored.world.runtime.states[target].public_state["visual.fill"]!=scene.targets[str(target)]:
                    raise RuntimeError("Wrong runtime colour: "+scene.slug)
            restored.stop()
            if restored.world is not None or restored.authoring.project!=project:
                raise RuntimeError("Stop altered authored state: "+scene.slug)
            filename=scene.slug+".smxbackup"
            (output/filename).write_bytes(archive)
            manifest["examples"].append({
                "slug":scene.slug,"title":scene.title,"guide":scene.guide,"project_id":project_id,
                "project_revision_id":revision,"archive":filename,"sha256":hashlib.sha256(archive).hexdigest(),
                "visible_things":len(projection["things"]),"definition_instances":len(project.document.instances),
                "source_thing_id":str(scene.source),"expected_targets":scene.targets,
                "semantic_recovery_and_dispatch":"pass",
            })
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return manifest


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--source-sha",required=True)
    args=parser.parse_args()
    print(json.dumps(build_examples(args.output,args.source_sha),indent=2))
