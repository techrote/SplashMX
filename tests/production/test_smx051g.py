from __future__ import annotations

from pathlib import Path
import re
import tempfile
import unittest

from splashmx.editor.authoring import AuthoringError, AuthoringSession
from splashmx.editor.browser_runtime import BrowserRuntimeError, BrowserRuntimeSession
from splashmx.editor.godot_play import build_editor_godot_play_projection


BASE_VISUAL = {
    "x": 64,
    "y": 64,
    "width": 160,
    "height": 100,
    "rotation": 0,
    "layer": 0,
    "shape": "rectangle",
    "fill": "#336699",
}


class SMX051GEditorHardeningTests(unittest.TestCase):
    def test_saved_dirty_reload_state_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = BrowserRuntimeSession(
                AuthoringSession.blank("smx051g-dirty"),
                Path(tmp) / "project.sqlite3",
            )
            self.assertEqual(runtime.snapshot()["storage"]["state"], "never-saved")
            self.assertTrue(runtime.snapshot()["storage"]["dirty"])

            runtime.authoring.create_thing(label="Saved", authored_state={"visual": dict(BASE_VISUAL)})
            saved = runtime.save()["saved_revision_id"]
            state = runtime.snapshot()["storage"]
            self.assertEqual(state["state"], "saved")
            self.assertFalse(state["dirty"])
            self.assertEqual(state["saved_revision_id"], saved)

            runtime.authoring.create_thing(label="Unsaved", authored_state={"visual": dict(BASE_VISUAL)})
            state = runtime.snapshot()["storage"]
            self.assertEqual(state["state"], "dirty")
            self.assertTrue(state["dirty"])
            runtime.reload()
            state = runtime.snapshot()
            self.assertEqual(state["storage"]["state"], "saved")
            self.assertFalse(state["storage"]["dirty"])
            self.assertEqual(len(state["canonical"]["things"]), 1)

    def test_smx050_backup_restore_is_prepare_before_replace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = BrowserRuntimeSession(
                AuthoringSession.blank("smx051g-backup"),
                Path(tmp) / "project.sqlite3",
            )
            first = runtime.authoring.create_thing(
                label="First",
                thing_id="first",
                authored_state={"visual": dict(BASE_VISUAL)},
            )
            revision_one = runtime.save()["saved_revision_id"]
            archive = runtime.export_recovery()

            runtime.authoring.create_thing(
                label="Later",
                thing_id="later",
                authored_state={"visual": {**BASE_VISUAL, "x": 300}},
            )
            revision_two = runtime.save()["saved_revision_id"]
            self.assertNotEqual(revision_two, revision_one)

            restored = runtime.import_recovery(archive)
            self.assertEqual(restored["recovered_revision_id"], revision_one)
            self.assertTrue(restored["requires_save"])
            self.assertIn(first, runtime.authoring.document.things)
            self.assertNotIn("later", {str(value) for value in runtime.authoring.document.things})
            self.assertEqual(runtime.snapshot()["storage"]["state"], "dirty")

    def test_invalid_backup_keeps_current_unsaved_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = BrowserRuntimeSession(
                AuthoringSession.blank("smx051g-invalid-backup"),
                Path(tmp) / "project.sqlite3",
            )
            runtime.authoring.create_thing(label="Current", authored_state={"visual": dict(BASE_VISUAL)})
            before = runtime.authoring.project
            with self.assertRaises(BrowserRuntimeError) as caught:
                runtime.import_recovery(b"not-a-splashmx-backup")
            self.assertTrue(caught.exception.code.startswith("distribution."))
            self.assertIs(runtime.authoring.project, before)
            diagnostic = runtime.snapshot()["diagnostics"][-1]
            self.assertIn("unchanged", diagnostic["message"].lower())

    def test_visual_layer_is_canonical_and_reaches_godot_projection(self) -> None:
        session = AuthoringSession.blank("smx051g-layer")
        thing = session.create_thing(
            label="Layered",
            thing_id="layered",
            authored_state={"visual": {**BASE_VISUAL, "layer": 7}},
        )
        self.assertEqual(session.document.things[thing].authored_state["visual"]["layer"], 7.0)
        session.update_visual_state(thing, visual={"layer": -3})
        projection = build_editor_godot_play_projection(session.project)
        self.assertEqual(projection["things"][0]["visual"]["layer"], -3.0)

    def test_localization_catalog_covers_marked_ordinary_ui(self) -> None:
        root = Path(__file__).resolve().parents[2]
        index = (root / "src/splashmx/editor/web/index.html").read_text(encoding="utf-8")
        catalog = (root / "src/splashmx/editor/web/i18n.js").read_text(encoding="utf-8")
        marked = set(re.findall(r'data-i18n="([^"]+)"', index))
        keys = set(re.findall(r'^\s*"([^"]+)":\s*"', catalog, re.MULTILINE))
        self.assertTrue(marked)
        self.assertEqual(marked - keys, set())
        for required in {
            "app.play", "app.save", "app.reload", "app.properties", "app.library",
            "app.rules", "app.connections", "app.timeline", "app.recovery",
        }:
            self.assertIn(required, keys)

    def test_raw_diagnostics_are_progressively_disclosed_and_shortcuts_visible(self) -> None:
        root = Path(__file__).resolve().parents[2]
        index = (root / "src/splashmx/editor/web/index.html").read_text(encoding="utf-8")
        self.assertIn('id="inspect-raw"', index)
        self.assertIn('<details id="inspect-raw">', index)
        self.assertIn('id="inspect-summary"', index)
        self.assertIn('id="shortcuts-help"', index)
        self.assertIn('aria-keyshortcuts="Alt+["', index)
        self.assertIn('aria-keyshortcuts="Control+0"', index)


class RenaissanceAuthoringTests(unittest.TestCase):
    def setUp(self):
        self.session = AuthoringSession.blank("renaissance")
        self.ids = [self.session.create_thing(label=label, authored_state={"visual": {**BASE_VISUAL, "x": x, "y": y, "width": w}})
                    for label, x, y, w in (("A", 10, 20, 40), ("B", 110, 60, 60), ("C", 310, 100, 80))]

    def visual(self, tid):
        return self.session.document.things[tid].authored_state["visual"]

    def test_alignment_translates_keys_and_projects_same_geometry(self):
        a, b, c = self.ids
        track_id = self.session.edit_visual_timeline(b, property_name="visual.y",
            keyframes=[{"tick": 0, "value": 60}, {"tick": 30, "value": 90}])
        before = self.session.document.project_revision_id
        self.session.layout_visual_things(self.ids, mode="top")
        self.assertNotEqual(self.session.document.project_revision_id, before)
        self.assertEqual([self.visual(tid)["y"] for tid in self.ids], [20, 20, 20])
        track = self.session.document.things[b].authored_state["timeline_tracks"][0]
        self.assertEqual(track["track_id"], track_id)
        self.assertEqual([frame["value"] for frame in track["keyframes"]], [20, 50])
        self.assertEqual(set(self.session.document.things), set(self.ids))
        projected = next(row for row in build_editor_godot_play_projection(self.session.project)["things"] if row["thing_id"] == str(b))
        self.assertEqual(projected["visual"]["y"], 20)
        self.assertEqual(projected["timeline_tracks"][0]["keyframes"][-1]["value"], 50)

    def test_distribution_preserves_outer_centres_and_is_deterministic(self):
        self.session.layout_visual_things(self.ids[::-1], mode="distribute-x")
        centres = [self.visual(tid)["x"] + self.visual(tid)["width"] / 2 for tid in self.ids]
        self.assertEqual(centres, [30, 190, 350])
        before = self.session.project
        self.session.layout_visual_things(self.ids, mode="distribute-x")
        self.assertIs(self.session.project, before)

    def test_layout_refusal_is_atomic(self):
        before = self.session.project
        for ids, mode in ((self.ids[:2], "distribute-x"), ([self.ids[0], self.ids[0]], "left"), ([self.ids[0], "missing"], "left")):
            with self.assertRaises(AuthoringError):
                self.session.layout_visual_things(ids, mode=mode)
            self.assertIs(self.session.project, before)

    def test_timeline_edit_keeps_id_and_rejects_invalid_keys(self):
        tid = self.ids[0]
        track_id = self.session.edit_visual_timeline(tid, property_name="visual.x",
            keyframes=[{"tick": 0, "value": 10}, {"tick": 60, "value": 100}])
        keys = [{"tick": 0, "value": 10}, {"tick": 30, "value": 80}, {"tick": 60, "value": 100}]
        self.assertEqual(self.session.edit_visual_timeline(tid, track_id=track_id, keyframes=keys), track_id)
        before = self.session.project
        for invalid in ([keys[0], {"tick": 0, "value": 80}], [keys[0], {"tick": 30, "value": float("nan")}],
                        [keys[0], {"tick": 3601, "value": 80}], [keys[0], {"tick": 30, "value": 10001}]):
            with self.assertRaises(AuthoringError):
                self.session.edit_visual_timeline(tid, track_id=track_id, keyframes=invalid)
            self.assertIs(self.session.project, before)
        with self.assertRaises(AuthoringError):
            self.session.edit_visual_timeline(tid, property_name="visual.x", keyframes=keys)
        self.assertIs(self.session.project, before)
        self.session.edit_visual_timeline(tid, track_id=track_id, remove=True)
        self.assertFalse(self.session.document.things[tid].authored_state["timeline_tracks"])

    def test_timeline_edit_on_reusable_instance_has_explicit_override(self):
        a, b, _ = self.ids
        original_track = self.session.edit_visual_timeline(a, property_name="visual.x",
            keyframes=[{"tick": 0, "value": 10}, {"tick": 60, "value": 100}])
        root = self.session.group_things([a, b])
        definition = self.session.make_reusable(root)
        other_root = self.session.instantiate_reusable(definition)
        first_instance = self.session.document.instances[root]
        second_instance = self.session.document.instances[other_root]
        element = next(element for element, tid in first_instance.thing_by_element.items() if tid == a)
        copy = second_instance.thing_by_element[element]
        copy_track = self.session.document.things[copy].authored_state["timeline_tracks"][0]["track_id"]
        self.session.edit_visual_timeline(copy, track_id=copy_track,
            keyframes=[{"tick": 0, "value": 200}, {"tick": 60, "value": 300}])
        override = self.session.document.instances[other_root].state_overrides[element]["timeline_tracks"]
        self.assertEqual(override[0]["keyframes"][0]["value"], 200)
        self.assertEqual(self.session.document.things[a].authored_state["timeline_tracks"][0]["track_id"], original_track)
        self.assertEqual(self.session.document.things[a].authored_state["timeline_tracks"][0]["keyframes"][0]["value"], 10)


class RenaissanceAnimationBreadthTests(unittest.TestCase):
    def test_text_and_colour_tracks_are_canonical_and_bounded(self):
        session = AuthoringSession.blank("ren-text")
        tid = session.create_thing(label="Title", authored_state={"visual": {**BASE_VISUAL, "shape": "text", "text": "SplashMX", "font_size": 32}})
        track = session.edit_visual_timeline(tid, property_name="visual.fill", keyframes=[{"tick": 0, "value": "#000000"}, {"tick": 60, "value": "#FFFFFF"}])
        projection = build_editor_godot_play_projection(session.project)["things"][0]
        self.assertEqual(projection["visual"]["text"], "SplashMX")
        self.assertEqual(projection["visual"]["font_size"], 32)
        self.assertEqual(projection["timeline_tracks"][0]["keyframes"][-1]["value"], "#ffffff")
        before = session.project
        for visual in ({"text": "x" * 257}, {"font_size": 3}):
            with self.assertRaises(AuthoringError):
                session.update_visual_state(tid, visual=visual)
            self.assertIs(session.project, before)
        with self.assertRaises(AuthoringError):
            session.edit_visual_timeline(tid, track_id=track, keyframes=[{"tick": 0, "value": "#000000"}, {"tick": 60, "value": "invalid"}])
        self.assertIs(session.project, before)
        duplicate = session.duplicate_visual_thing(tid)
        self.assertEqual(session.document.things[duplicate].authored_state["visual"]["text"], "SplashMX")

    def test_opacity_easing_cycles_and_duplicate(self):
        session = AuthoringSession.blank("ren-animation")
        tid = session.create_thing(label="Animated", authored_state={"visual": {**BASE_VISUAL, "opacity": 0.7}})
        track = session.edit_visual_timeline(tid, property_name="visual.opacity",
            keyframes=[{"tick": 0, "value": 0.2}, {"tick": 60, "value": 1}], easing="ease-in", cycles=3)
        move = session.edit_visual_timeline(tid, property_name="visual.x",
            keyframes=[{"tick": 0, "value": 64}, {"tick": 60, "value": 100}])
        session.attach_visual_rule(tid, fill="#ff0000")
        copy_id = session.duplicate_visual_thing(tid)
        self.assertNotEqual(copy_id, tid)
        copy = session.document.things[copy_id]
        self.assertEqual(copy.authored_state["visual"]["x"], 88)
        self.assertEqual(copy.authored_state["visual"]["opacity"], 0.7)
        self.assertFalse(copy.behaviours)
        self.assertEqual(len(copy.ports), 1)
        tracks = copy.authored_state["timeline_tracks"]
        self.assertNotEqual(tracks[0]["track_id"], track)
        self.assertNotEqual(tracks[1]["track_id"], move)
        self.assertEqual(tracks[1]["target_thing_id"], str(copy_id))
        self.assertEqual(tracks[1]["keyframes"][1]["value"], 124)
        projection = build_editor_godot_play_projection(session.project)
        original = next(row for row in projection["things"] if row["thing_id"] == str(tid))
        self.assertEqual(original["visual"]["opacity"], 0.7)
        self.assertEqual(original["timeline_tracks"][0]["easing"], "ease-in")
        self.assertEqual(original["timeline_tracks"][0]["cycles"], 3)
        before = session.project
        for params in ({"cycles": 9}, {"easing": "unknown"}, {"cycles": True}):
            with self.assertRaises(AuthoringError):
                session.edit_visual_timeline(tid, track_id=track,
                    keyframes=[{"tick": 0, "value": 0.2}, {"tick": 60, "value": 1}], **params)
            self.assertIs(session.project, before)
        with self.assertRaises(AuthoringError):
            session.update_visual_state(tid, visual={"opacity": 1.1})
        self.assertIs(session.project, before)


if __name__ == "__main__":
    unittest.main()
