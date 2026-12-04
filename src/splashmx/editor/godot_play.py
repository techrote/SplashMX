"""Bounded canonical -> Godot editor Play projection.

This module projects only author-visible visual/Timeline semantics needed by the
SMX-051C Godot Play slice.  Godot/runtime/browser handles never enter the
projection and the projection never becomes canonical state.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from splashmx.canonical.core import PortDirection, PortKind, ThingId
from splashmx.editor.authoring import CLICKED_PORT_ID, VISUAL_EASINGS, VISUAL_COMMANDS, visual_rule_for_port
from splashmx.canonical.serialization import CanonicalProjectRevision
from splashmx.runtime.godot import validate_target_value
from splashmx.runtime.lifecycle import WorldRuntime

EDITOR_GODOT_PLAY_CONTRACT = "splashmx.editor-godot-play/1"
EDITOR_GODOT_RUNTIME_UPDATE_CONTRACT = "splashmx.editor-godot-runtime-update/1"
POINTER_CLICK_EVENT = "pointer_click"
VISUAL_PROPERTIES = frozenset({
    "visual.x",
    "visual.y",
    "visual.rotation",
    "visual.width",
    "visual.height",
    "visual.opacity",
    "visual.fill",
})
_MAX_THINGS = 10_000
_MAX_TRACKS = 4_096
_MAX_KEYFRAMES = 4_096


class EditorGodotPlayError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fail(code: str, message: str) -> None:
    raise EditorGodotPlayError(code, message)


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail("godot_play.invalid_visual", f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        _fail("godot_play.invalid_visual", f"{label} must be finite")
    return result


def _visual(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        _fail("godot_play.invalid_visual", "visual authored state must be an object")
    required = {"x", "y", "width", "height", "rotation", "shape", "fill"}
    allowed = required | {"layer", "opacity", "text", "font_size"}
    if not required.issubset(set(value)) or not set(value).issubset(allowed):
        _fail("godot_play.invalid_visual", "visual authored state fields are invalid")
    shape = value["shape"]
    fill = value["fill"]
    if shape not in {"rectangle", "ellipse", "text"}:
        _fail("godot_play.invalid_visual", "unsupported visual shape")
    if (
        not isinstance(fill, str)
        or len(fill) != 7
        or not fill.startswith("#")
        or any(ch not in "0123456789abcdefABCDEF" for ch in fill[1:])
    ):
        _fail("godot_play.invalid_visual", "visual fill must be six-digit RGB")
    width = _number(value["width"], "width")
    height = _number(value["height"], "height")
    opacity = _number(value.get("opacity", 1.0), "opacity")
    if not 0.0 <= opacity <= 1.0:
        _fail("godot_play.invalid_visual", "opacity must be between zero and one")
    if width < 12 or height < 12:
        _fail("godot_play.invalid_visual", "visual size is below the supported minimum")
    extra = {}
    if shape == "text":
        content = value.get("text")
        size = _number(value.get("font_size"), "font size")
        if (not isinstance(content, str) or len(content) > 256 or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in content)
            or not size.is_integer() or not 8 <= size <= 96):
            _fail("godot_play.invalid_visual", "text content or font size outside the supported range")
        extra = {"text": content, "font_size": int(size)}
    elif "text" in value or "font_size" in value:
        _fail("godot_play.invalid_visual", "text fields require the text shape")
    return {
        "x": _number(value["x"], "x"),
        "y": _number(value["y"], "y"),
        "width": width,
        "height": height,
        "rotation": _number(value["rotation"], "rotation"),
        "layer": _number(value.get("layer", 0), "layer"),
        "opacity": opacity,
        "shape": shape,
        "fill": fill.lower(),
        **extra,
    }


def _tracks(value: Any, thing_id: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or len(value) > _MAX_TRACKS:
        _fail("godot_play.invalid_timeline", "Timeline track collection is invalid or too large")
    rows: list[dict[str, Any]] = []
    for track in value:
        if not isinstance(track, Mapping):
            _fail("godot_play.invalid_timeline", "Timeline track must be an object")
        try:
            validate_target_value(track, where="editor Godot Play Timeline track")
        except ValueError as exc:
            _fail(getattr(exc, "code", "godot_play.invalid_timeline"), str(exc))
        if str(track.get("target_thing_id", "")) != thing_id:
            _fail("godot_play.invalid_timeline", "Timeline target differs from containing Thing")
        prop = track.get("property")
        if prop not in VISUAL_PROPERTIES:
            continue
        keyframes = track.get("keyframes")
        if not isinstance(keyframes, (list, tuple)) or not keyframes or len(keyframes) > _MAX_KEYFRAMES:
            _fail("godot_play.invalid_timeline", "visual Timeline keyframes are invalid or too large")
        clean: list[dict[str, Any]] = []
        prior_tick = -1.0
        for frame in keyframes:
            if not isinstance(frame, Mapping):
                _fail("godot_play.invalid_timeline", "Timeline keyframe must be an object")
            tick = _number(frame.get("tick"), "Timeline tick")
            if prop == "visual.fill":
                value_number = frame.get("value")
                if (not isinstance(value_number, str) or len(value_number) != 7 or not value_number.startswith("#")
                    or any(ch not in "0123456789abcdefABCDEF" for ch in value_number[1:])):
                    _fail("godot_play.invalid_timeline", "colour keyframes must be six-digit RGB")
                value_number = value_number.lower()
            else:
                value_number = _number(frame.get("value"), "Timeline value")
            if prop == "visual.opacity" and not 0 <= value_number <= 1:
                _fail("godot_play.invalid_timeline", "opacity keyframes must be between zero and one")
            if tick < 0 or tick < prior_tick:
                _fail("godot_play.invalid_timeline", "Timeline ticks must be non-negative and ordered")
            prior_tick = tick
            clean.append({"tick": tick, "value": value_number})
        easing = track.get("easing", "linear")
        cycles = track.get("cycles", 1)
        if not isinstance(easing, str) or easing not in VISUAL_EASINGS:
            _fail("godot_play.invalid_timeline", "unsupported interpolation")
        if isinstance(cycles, bool) or not isinstance(cycles, int) or not 1 <= cycles <= 8:
            _fail("godot_play.invalid_timeline", "invalid animation cycle count")
        if cycles > 1 and (clean[-1]["tick"] <= clean[0]["tick"] or clean[0]["tick"] + cycles * (clean[-1]["tick"] - clean[0]["tick"]) > 3600):
            _fail("godot_play.invalid_timeline", "invalid repeated animation duration")
        row = {"property": prop, "keyframes": clean}
        if easing != "linear":
            row["easing"] = easing
        if cycles != 1:
            row["cycles"] = cycles
        rows.append(row)
    return rows


def _interactive_events(project: CanonicalProjectRevision, thing_id: ThingId, thing: Any) -> list[str]:
    events: set[str] = set()
    if any(visual_rule_for_port(thing, port) is not None for port in VISUAL_COMMANDS):
        events.add(POINTER_CLICK_EVENT)
    clicked = thing.ports.get(CLICKED_PORT_ID)
    if (
        clicked is not None
        and clicked.kind is PortKind.EVENT
        and clicked.direction is PortDirection.OUT
        and any(
            not connection.tombstoned
            and str(connection.source.thing_id) == str(thing_id)
            and str(connection.source.port_id) == str(CLICKED_PORT_ID)
            for connection in project.document.connections.values()
        )
    ):
        # The target is validated again at event dispatch time so a stale action
        # remains clickable enough to produce an explicit recovery diagnostic.
        events.add(POINTER_CLICK_EVENT)
    return sorted(events)


def build_editor_godot_play_projection(project: CanonicalProjectRevision) -> dict[str, Any]:
    if not isinstance(project, CanonicalProjectRevision):
        _fail("godot_play.invalid_project", "Godot Play requires a canonical project revision")
    things = []
    for thing_id, thing in sorted(project.document.things.items(), key=lambda row: str(row[0])):
        if thing.tombstoned:
            continue
        visual = _visual(thing.authored_state.get("visual"))
        if visual is None:
            continue
        identity = str(thing_id)
        things.append({
            "thing_id": identity,
            "label": str(thing.label),
            "visual": visual,
            "timeline_tracks": _tracks(thing.authored_state.get("timeline_tracks"), identity),
            "interactive_events": _interactive_events(project, thing_id, thing),
        })
        if len(things) > _MAX_THINGS:
            _fail("godot_play.resource_limit", "Godot Play visual Thing limit exceeded")

    required_features = ["render_2d"]
    if any(thing["interactive_events"] for thing in things):
        required_features.insert(0, "input")
    projection = {
        "contract": EDITOR_GODOT_PLAY_CONTRACT,
        "project_id": str(project.document.project_id),
        "project_revision_id": str(project.document.project_revision_id),
        "ticks_per_second": 60,
        "required_features": required_features,
        "things": things,
    }
    # Reuse the production target-value guard so forbidden target/runtime identity
    # classes cannot be smuggled through this editor-specific projection.
    try:
        validate_target_value(projection, where="editor Godot Play projection")
    except ValueError as exc:
        _fail(getattr(exc, "code", "godot_play.invalid_projection"), str(exc))
    return projection



def build_editor_godot_runtime_update(
    world: WorldRuntime,
    *,
    project_revision_id: str,
    thing_id: str | ThingId,
) -> dict[str, Any]:
    """Project one post-event transient runtime visual back to the Godot target."""
    if not isinstance(world, WorldRuntime):
        _fail("godot_play.runtime_unavailable", "Play is not active.")
    tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
    state = world.runtime.states.get(tid)
    if state is None:
        _fail("godot_play.unknown_thing", "That interactive Thing is not active in Play.")
    visual = _visual(state.public_state.get("visual"))
    if visual is None:
        _fail("godot_play.missing_visual", "That interactive Thing has no visible runtime state.")
    overrides = {key: state.public_state["visual." + key] for key in ("fill", "x", "y", "opacity")
                 if "visual." + key in state.public_state}
    if overrides:
        visual = _visual({**visual, **overrides})
        if visual is None:
            _fail("godot_play.invalid_visual", "The interactive Rule produced invalid visible state.")
        if any(key in overrides and not -10000 <= visual[key] <= 10000 for key in ("x", "y")):
            _fail("godot_play.invalid_visual", "The interactive position exceeds the supported Stage range.")
        overrides = {key: visual[key] for key in overrides}
    update = {
        "contract": EDITOR_GODOT_RUNTIME_UPDATE_CONTRACT,
        "project_revision_id": str(project_revision_id),
        "thing_id": str(tid),
        "visual": visual,
        "runtime_overrides": overrides,
    }
    try:
        validate_target_value(update, where="editor Godot runtime update")
    except ValueError as exc:
        _fail(getattr(exc, "code", "godot_play.invalid_runtime_update"), str(exc))
    return update


__all__ = [
    "EDITOR_GODOT_PLAY_CONTRACT",
    "EDITOR_GODOT_RUNTIME_UPDATE_CONTRACT",
    "EditorGodotPlayError",
    "POINTER_CLICK_EVENT",
    "VISUAL_PROPERTIES",
    "build_editor_godot_play_projection",
    "build_editor_godot_runtime_update",
]
