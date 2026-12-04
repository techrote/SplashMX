"""SMX-032 production authoring projection over the SplashMX canonical core.

This module deliberately does not define a browser-side shadow document model.  Every
ordinary author operation is translated into SMX-023 semantic transactions, while
Rule and Behaviour projections lower to the SMX-026 constrained IR.  Selection and
other editor-only state live in :class:`EditorState` and never enter the canonical
project revision.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import math
import re
from typing import Any, Mapping, Sequence

from splashmx.canonical.core import (
    AddBehaviourAttachment,
    AddConnection,
    AddPort,
    AddThing,
    AssetId,
    BehaviourAttachmentId,
    BehaviourAttachmentRecord,
    CanonicalDocument,
    ConnectionEndpoint,
    ConnectionId,
    ConnectionRecord,
    DefinitionId,
    ElementId,
    InstantiateDefinition,
    PortDirection,
    PortId,
    PortKind,
    PortRecord,
    ProjectId,
    ProjectRevisionId,
    PromoteGroup,
    RemoveBehaviourAttachment,
    ReplaceBehaviourAttachment,
    ReplaceConnection,
    RelationId,
    RelationshipKind,
    SemanticError,
    SemanticTransaction,
    SetAuthoredState,
    SetContainment,
    SetInstanceStateOverride,
    ThingId,
    ThingRecord,
    TombstoneConnection,
    TombstoneRelationship,
    TombstoneThing,
    apply_transaction,
    empty_document,
)
from splashmx.canonical.serialization import (
    CanonicalProjectRevision,
    ProtectedAssetRevision,
    SerializationError,
)
from splashmx.execution.ir import IRProgram, compile_rule


_FORBIDDEN_AUTHOR_VOCABULARY = (
    "nodepath",
    "scenetree",
    "resourceuid",
    "godot rpc",
    "package manager",
    "build pipeline",
    "export preset",
)
_SAFE_TOKEN = re.compile(r"[^A-Za-z0-9._:-]+")
_GENERATED_ID_SUFFIX = re.compile(r"-(\d{6})(?::\d+)?$")

def _generated_identity_counter(project) -> int:
    """Recover the monotonic browser-generated identity floor from canonical state."""
    document = project.document
    tokens = [
        *(str(value) for value in document.things),
        *(str(value) for value in document.relationships),
        *(str(value) for value in document.connections),
        *(str(value) for value in document.definitions),
        *(str(value) for value in document.instances),
        *(str(value) for value in project.assets),
    ]
    for thing in document.things.values():
        for attachment in thing.behaviours.values():
            tokens.append(str(attachment.attachment_id))
            tokens.append(str(attachment.behaviour_revision))
        tracks = thing.authored_state.get("timeline_tracks", ())
        if isinstance(tracks, (list, tuple)):
            for row in tracks:
                if isinstance(row, Mapping) and isinstance(row.get("track_id"), str):
                    tokens.append(row["track_id"])
    for definition in document.definitions.values():
        for element in definition.elements.values():
            for attachment in element.behaviours.values():
                tokens.extend((str(attachment.attachment_id), str(attachment.behaviour_revision)))
    values = [int(match.group(1)) for token in tokens if (match := _GENERATED_ID_SUFFIX.search(token))]
    return max(values, default=0)


_VISUAL_FILL = re.compile(r"#[0-9A-Fa-f]{6}")
_VISUAL_SHAPES = {"rectangle", "ellipse", "text"}
POINTER_CLICK_EVENT = "pointer_click"
VISUAL_FILL_RULE_KIND = "visual-fill"
CLICKED_PORT_ID = PortId("clicked")
CHANGE_COLOUR_PORT_ID = PortId("change-colour")
CLICKED_PORT_NAME = "Clicked"
CHANGE_COLOUR_PORT_NAME = "Change colour"
VISUAL_OPACITY_RULE_KIND = "visual-opacity"
VISUAL_POSITION_RULE_KIND = "visual-position"
SET_OPACITY_PORT_ID = PortId("set-opacity")
MOVE_TO_PORT_ID = PortId("move-to")
VISUAL_COMMANDS = {
    CHANGE_COLOUR_PORT_ID: (VISUAL_FILL_RULE_KIND, CHANGE_COLOUR_PORT_NAME),
    SET_OPACITY_PORT_ID: (VISUAL_OPACITY_RULE_KIND, "Set opacity"),
    MOVE_TO_PORT_ID: (VISUAL_POSITION_RULE_KIND, "Move to position"),
}


def visual_rule_for_port(thing: ThingRecord, port_id: PortId) -> BehaviourAttachmentRecord | None:
    spec = VISUAL_COMMANDS.get(port_id)
    if spec is None:
        return None
    candidates = [
        row for row in thing.behaviours.values()
        if row.authored_config.get("projection") == "Rule"
        and row.authored_config.get("author_kind") == spec[0]
        and row.authored_config.get("event") == POINTER_CLICK_EVENT
    ]
    return candidates[0] if len(candidates) == 1 else None

VISUAL_EASINGS = frozenset({"linear", "ease-in", "ease-out", "smoothstep", "hold"})
_VISUAL_DEFAULTS = {
    "x": 64.0,
    "y": 64.0,
    "width": 160.0,
    "height": 100.0,
    "rotation": 0.0,
    "layer": 0.0,
    "opacity": 1.0,
    "shape": "rectangle",
    "fill": "#5b7cfa",
    "text": "Text",
    "font_size": 24,
}


def _visual_number(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise AuthoringError("authoring.invalid_visual", f"{label} must be a finite number.")
    result = float(value)
    if result < minimum or result > maximum:
        raise AuthoringError("authoring.invalid_visual", f"{label} is outside the supported Stage range.")
    return result


def _normalise_visual_state(value: Mapping[str, Any], *, base: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AuthoringError("authoring.invalid_visual", "Visual properties must be an object.")
    allowed = set(_VISUAL_DEFAULTS)
    unknown = sorted(set(map(str, value)) - allowed)
    if unknown:
        raise AuthoringError("authoring.invalid_visual", "Unsupported visual properties: " + ", ".join(unknown))
    merged = dict(_VISUAL_DEFAULTS)
    if isinstance(base, Mapping):
        merged.update({key: base[key] for key in allowed if key in base})
    merged.update(dict(value))
    shape = merged["shape"]
    fill = merged["fill"]
    if shape not in _VISUAL_SHAPES:
        raise AuthoringError("authoring.invalid_visual", "Choose rectangle, ellipse or text.")
    if not isinstance(fill, str) or _VISUAL_FILL.fullmatch(fill) is None:
        raise AuthoringError("authoring.invalid_visual", "Fill must be a six-digit colour such as #5b7cfa.")
    extra = {}
    if shape == "text":
        content = merged["text"]
        if not isinstance(content, str) or len(content) > 256 or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in content):
            raise AuthoringError("authoring.invalid_visual", "Text must contain at most 256 printable characters on one line.")
        size = _visual_number(merged["font_size"], "Font size", minimum=8, maximum=96)
        if not size.is_integer():
            raise AuthoringError("authoring.invalid_visual", "Choose a whole-number font size.")
        extra = {"text": content, "font_size": int(size)}
    return {
        "x": _visual_number(merged["x"], "X position", minimum=-10000, maximum=10000),
        "y": _visual_number(merged["y"], "Y position", minimum=-10000, maximum=10000),
        "width": _visual_number(merged["width"], "Width", minimum=12, maximum=4096),
        "height": _visual_number(merged["height"], "Height", minimum=12, maximum=4096),
        "rotation": _visual_number(merged["rotation"], "Rotation", minimum=-3600, maximum=3600),
        "layer": _visual_number(merged["layer"], "Layer", minimum=-1000, maximum=1000),
        "opacity": _visual_number(merged["opacity"], "Opacity", minimum=0, maximum=1),
        "shape": shape,
        "fill": fill.lower(),
        **extra,
    }


class AuthoringError(ValueError):
    """Typed author-facing failure without leaking substrate/toolchain terminology."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class EditorState:
    """Process-local editor state; never serialized into authored project semantics."""

    selection: set[ThingId] = field(default_factory=set)
    inspect_open: bool = False


class AuthoringSession:
    """One browser editor session backed directly by production semantic modules."""

    def __init__(self, project: CanonicalProjectRevision, *, revision_counter: int = 0):
        self.project = project
        self.editor = EditorState()
        self.programs: dict[str, IRProgram] = {}
        self._revision_counter = revision_counter
        self._identity_counter = _generated_identity_counter(project)

    @classmethod
    def blank(cls, project_id: str = "local-project") -> "AuthoringSession":
        document = empty_document(ProjectId(project_id), ProjectRevisionId("author-000000"))
        return cls(CanonicalProjectRevision(document, {}))

    @property
    def document(self) -> CanonicalDocument:
        return self.project.document

    def _next_revision(self) -> ProjectRevisionId:
        self._revision_counter += 1
        return ProjectRevisionId(f"author-{self._revision_counter:06d}")

    def allocate_id(self, prefix: str) -> str:
        self._identity_counter += 1
        clean = _SAFE_TOKEN.sub("-", prefix).strip("-._:") or "item"
        clean = clean[:72]
        return f"{clean}-{self._identity_counter:06d}"

    def _commit(self, *operations: Any, assets: Mapping[AssetId, ProtectedAssetRevision] | None = None) -> None:
        try:
            candidate_document = apply_transaction(
                self.project.document,
                SemanticTransaction(self._next_revision(), tuple(operations)),
            )
            candidate_assets = dict(self.project.assets if assets is None else assets)
            candidate = CanonicalProjectRevision(candidate_document, candidate_assets)
        except (SemanticError, SerializationError) as exc:
            code = getattr(exc, "code", "authoring.invalid_edit")
            raise AuthoringError(code, str(exc)) from exc
        self.project = candidate

    def create_thing(
        self,
        *,
        label: str,
        thing_id: str | None = None,
        authored_state: Mapping[str, Any] | None = None,
    ) -> ThingId:
        identifier = ThingId(thing_id or self.allocate_id("thing"))
        state = dict(authored_state or {})
        ports: dict[PortId, PortRecord] = {}
        if "visual" in state:
            state["visual"] = _normalise_visual_state(state["visual"])
            ports[CLICKED_PORT_ID] = PortRecord(
                CLICKED_PORT_ID,
                CLICKED_PORT_NAME,
                PortKind.EVENT,
                PortDirection.OUT,
            )
        self._commit(AddThing(ThingRecord(identifier, str(label), state, ports)))
        return identifier

    def add_port(
        self,
        thing_id: str | ThingId,
        *,
        port_id: str,
        name: str,
        kind: str,
        direction: str,
    ) -> PortId:
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        try:
            record = PortRecord(PortId(port_id), str(name), PortKind(kind), PortDirection(direction))
        except ValueError as exc:
            raise AuthoringError("authoring.invalid_port", "Choose a supported port kind and direction.") from exc
        self._commit(AddPort(tid, record))
        return record.port_id

    def _instance_membership(self, thing_id: ThingId) -> tuple[ThingId, Any, ElementId] | None:
        """Return the canonical instance root/record/element for one concrete Thing."""
        for root_id, instance in self.document.instances.items():
            for element_id, concrete_id in instance.thing_by_element.items():
                if concrete_id == thing_id:
                    return root_id, instance, element_id
        return None

    def _active_containment(self) -> tuple[dict[ThingId, ThingId], dict[ThingId, list[tuple[RelationId, ThingId]]]]:
        parent_by_child: dict[ThingId, ThingId] = {}
        children: dict[ThingId, list[tuple[RelationId, ThingId]]] = {}
        for relation in self.document.relationships.values():
            if relation.tombstoned or relation.kind is not RelationshipKind.CONTAINS:
                continue
            parent_by_child[relation.target] = relation.source
            children.setdefault(relation.source, []).append((relation.relation_id, relation.target))
        return parent_by_child, children

    def group_things(
        self,
        member_ids: Sequence[str | ThingId],
        *,
        label: str = "Group",
        group_id: str | None = None,
    ) -> ThingId:
        members = [value if isinstance(value, ThingId) else ThingId(value) for value in member_ids]
        if not members or len(set(members)) != len(members):
            raise AuthoringError("authoring.invalid_group", "Select one or more distinct Things to group.")
        for member in members:
            thing = self.document.things.get(member)
            if thing is None or thing.tombstoned:
                raise AuthoringError("authoring.unknown_thing", "Selection contains a Thing that is no longer available.")
            membership = self._instance_membership(member)
            if membership is not None and membership[0] != member:
                raise AuthoringError(
                    "authoring.partial_instance_group",
                    "Select a whole reusable instance rather than regrouping one of its internal Things.",
                )
        selected = set(members)
        parent_by_child, _ = self._active_containment()
        for member in members:
            current = parent_by_child.get(member)
            while current is not None:
                if current in selected:
                    raise AuthoringError("authoring.invalid_group", "Do not group a Thing together with one of its containing groups.")
                current = parent_by_child.get(current)
        group = ThingId(group_id or self.allocate_id("group"))
        operations: list[Any] = [AddThing(ThingRecord(group, label, {}))]
        for member in members:
            relation = RelationId(self.allocate_id("contains"))
            operations.append(SetContainment(member, group, relation))
        self._commit(*operations)
        self.editor.selection = {group}
        return group

    def _descendants(self, root: ThingId) -> set[ThingId]:
        live = self.document.things.get(root)
        if live is None or live.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        _, children = self._active_containment()
        result: set[ThingId] = set()
        pending = [root]
        while pending:
            current = pending.pop()
            if current in result:
                continue
            result.add(current)
            pending.extend(child for _, child in children.get(current, ()))
        return result

    def ungroup(self, root_id: str | ThingId) -> tuple[ThingId, ...]:
        """Dissolve an ordinary containment group without replacing its child Things."""
        root = root_id if isinstance(root_id, ThingId) else ThingId(root_id)
        thing = self.document.things.get(root)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That group is no longer available.")
        if self._instance_membership(root) is not None:
            raise AuthoringError(
                "authoring.reusable_ungroup_unsupported",
                "Reusable instances stay intact. Create or move instances from the Library instead.",
            )
        parent_by_child, children = self._active_containment()
        child_rows = children.get(root, [])
        if not child_rows:
            raise AuthoringError("authoring.not_a_group", "Select a group to ungroup.")
        parent = parent_by_child.get(root)
        operations: list[Any] = []
        for relation_id, child_id in child_rows:
            if parent is None:
                operations.append(TombstoneRelationship(relation_id))
            else:
                operations.append(SetContainment(child_id, parent, relation_id))
        operations.append(TombstoneThing(root))
        self._commit(*operations)
        child_ids = tuple(child_id for _, child_id in child_rows)
        self.editor.selection = set(child_ids)
        return child_ids

    @staticmethod
    def _translated_timeline_tracks(value: Any, *, thing_id: ThingId, dx: float, dy: float) -> Any:
        if not isinstance(value, (list, tuple)):
            return deepcopy(value)
        tracks: list[Any] = []
        for raw in value:
            if not isinstance(raw, Mapping):
                tracks.append(deepcopy(raw))
                continue
            track = deepcopy(dict(raw))
            if "target_thing_id" in track:
                track["target_thing_id"] = str(thing_id)
            shift = dx if track.get("property") == "visual.x" else dy if track.get("property") == "visual.y" else 0.0
            if shift and isinstance(track.get("keyframes"), (list, tuple)):
                keyframes = []
                for raw_frame in track["keyframes"]:
                    frame = deepcopy(dict(raw_frame)) if isinstance(raw_frame, Mapping) else deepcopy(raw_frame)
                    if isinstance(frame, dict):
                        value_number = frame.get("value")
                        if isinstance(value_number, (int, float)) and not isinstance(value_number, bool):
                            frame["value"] = float(value_number) + shift
                    keyframes.append(frame)
                track["keyframes"] = keyframes
            tracks.append(track)
        return tracks

    def _translate_concrete_state(self, thing_id: ThingId, dx: float, dy: float) -> tuple[dict[str, Any], dict[str, Any]]:
        thing = self.document.things[thing_id]
        state = deepcopy(dict(thing.authored_state))
        overrides: dict[str, Any] = {}
        visual = state.get("visual")
        if isinstance(visual, Mapping):
            shifted = _normalise_visual_state(
                {"x": float(visual.get("x", 0)) + dx, "y": float(visual.get("y", 0)) + dy},
                base=visual,
            )
            state["visual"] = shifted
            overrides["visual"] = deepcopy(shifted)
        if "timeline_tracks" in state:
            shifted_tracks = self._translated_timeline_tracks(
                state["timeline_tracks"],
                thing_id=thing_id,
                dx=dx,
                dy=dy,
            )
            state["timeline_tracks"] = shifted_tracks
            overrides["timeline_tracks"] = deepcopy(shifted_tracks)
        return state, overrides

    def _instance_override_operations(
        self,
        thing_id: ThingId,
        overrides: Mapping[str, Any],
    ) -> list[Any]:
        membership = self._instance_membership(thing_id)
        if membership is None or not overrides:
            return []
        root_id, instance, element_id = membership
        return [
            SetInstanceStateOverride(root_id, instance.definition_id, element_id, str(key), deepcopy(value))
            for key, value in overrides.items()
        ]

    def move_group(self, root_id: str | ThingId, *, dx: float, dy: float) -> tuple[ThingId, ...]:
        """Translate a visible group as one authoring gesture while retaining child identity."""
        root = root_id if isinstance(root_id, ThingId) else ThingId(root_id)
        descendants = self._descendants(root)
        if len(descendants) <= 1:
            raise AuthoringError("authoring.not_a_group", "Select a group to move as one object.")
        clean_dx = _visual_number(dx, "Horizontal move", minimum=-10000, maximum=10000)
        clean_dy = _visual_number(dy, "Vertical move", minimum=-10000, maximum=10000)
        operations: list[Any] = []
        moved: list[ThingId] = []
        for thing_id in sorted(descendants, key=str):
            if thing_id == root:
                continue
            thing = self.document.things[thing_id]
            if not isinstance(thing.authored_state.get("visual"), Mapping):
                continue
            state, overrides = self._translate_concrete_state(thing_id, clean_dx, clean_dy)
            operations.append(SetAuthoredState(thing_id, state))
            operations.extend(self._instance_override_operations(thing_id, overrides))
            moved.append(thing_id)
        if not operations:
            raise AuthoringError("authoring.group_has_no_visuals", "This group has no visible Things to move.")
        self._commit(*operations)
        self.editor.selection = {root}
        return tuple(moved)

    def layout_visual_things(
        self, thing_ids: Sequence[str | ThingId], *, mode: str,
    ) -> tuple[ThingId, ...]:
        """Align authored layout boxes or distribute their centres atomically.

        Layout boxes are unrotated x/y/width/height, as in Properties. Group
        roots are deliberately excluded; their separate move gesture stays
        authoritative. Positional keyframes move by the same delta.
        """
        modes = {
            "left", "center-x", "right", "top", "center-y", "bottom",
            "distribute-x", "distribute-y",
        }
        if mode not in modes:
            raise AuthoringError("authoring.invalid_layout", "Choose a supported layout operation.")
        ids = [value if isinstance(value, ThingId) else ThingId(value) for value in thing_ids]
        minimum = 3 if mode.startswith("distribute-") else 2
        if not minimum <= len(ids) <= 128 or len(set(ids)) != len(ids):
            raise AuthoringError(
                "authoring.invalid_layout",
                f"Select {minimum} to 128 distinct visible Things for this layout operation.",
            )
        _, children = self._active_containment()
        boxes: dict[ThingId, dict[str, Any]] = {}
        for tid in ids:
            thing = self.document.things.get(tid)
            if thing is None or thing.tombstoned or children.get(tid):
                raise AuthoringError("authoring.invalid_layout", "Select concrete visual Things, not groups or unavailable Things.")
            visual = thing.authored_state.get("visual")
            if not isinstance(visual, Mapping):
                raise AuthoringError("authoring.invalid_layout", "Every selected Thing must have authored visual properties.")
            boxes[tid] = _normalise_visual_state(visual)

        horizontal = mode in {"left", "center-x", "right", "distribute-x"}
        axis, extent = ("x", "width") if horizontal else ("y", "height")
        leading = min(box[axis] for box in boxes.values())
        trailing = max(box[axis] + box[extent] for box in boxes.values())
        positions: dict[ThingId, float] = {}
        if mode.startswith("distribute-"):
            ordered = sorted(ids, key=lambda tid: (boxes[tid][axis] + boxes[tid][extent] / 2, str(tid)))
            first = boxes[ordered[0]][axis] + boxes[ordered[0]][extent] / 2
            last = boxes[ordered[-1]][axis] + boxes[ordered[-1]][extent] / 2
            for index, tid in enumerate(ordered):
                positions[tid] = first + (last - first) * index / (len(ids) - 1) - boxes[tid][extent] / 2
        else:
            for tid, box in boxes.items():
                if mode in {"left", "top"}:
                    positions[tid] = leading
                elif mode in {"right", "bottom"}:
                    positions[tid] = trailing - box[extent]
                else:
                    positions[tid] = (leading + trailing - box[extent]) / 2

        operations: list[Any] = []
        for tid in sorted(ids, key=str):
            delta = positions[tid] - boxes[tid][axis]
            if delta == 0:
                continue
            state, overrides = self._translate_concrete_state(
                tid, delta if horizontal else 0.0, 0.0 if horizontal else delta,
            )
            # Apply the same bounds to translated standard position keys as
            # ordinary visual Timeline authoring, without rewriting other tracks.
            prop = "visual." + axis
            raw_tracks = state.get("timeline_tracks", ())
            if not isinstance(raw_tracks, (list, tuple)):
                raise AuthoringError("authoring.invalid_layout", "Repair the Timeline before arranging this Thing.")
            for track in raw_tracks:
                if isinstance(track, Mapping) and track.get("property") == prop:
                    frames = track.get("keyframes", ())
                    if not isinstance(frames, (list, tuple)):
                        raise AuthoringError("authoring.invalid_layout", "Repair the positional animation before arranging this Thing.")
                    for frame in frames:
                        if not isinstance(frame, Mapping):
                            raise AuthoringError("authoring.invalid_layout", "Repair the positional animation before arranging this Thing.")
                        _visual_number(frame.get("value"), "Position keyframe", minimum=-10000, maximum=10000)
            operations.append(SetAuthoredState(tid, state))
            operations.extend(self._instance_override_operations(tid, overrides))
        if operations:
            self._commit(*operations)
        return tuple(ids)

    def duplicate_visual_thing(self, thing_id: str | ThingId) -> ThingId:
        """Copy appearance and ordinary animation as a new standalone Thing."""
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned or not isinstance(thing.authored_state.get("visual"), Mapping):
            raise AuthoringError("authoring.invalid_duplicate", "Select one concrete visual Thing.")
        _, children = self._active_containment()
        if children.get(tid) or set(thing.authored_state) - {"visual", "timeline_tracks"}:
            raise AuthoringError("authoring.invalid_duplicate", "Duplicate supports ordinary visual and animation state only.")
        new_id = ThingId(self.allocate_id("thing"))
        state, _ = self._translate_concrete_state(tid, 24.0, 24.0)
        tracks = state.get("timeline_tracks", ())
        if not isinstance(tracks, (list, tuple)):
            raise AuthoringError("authoring.invalid_duplicate", "Repair the source animation before duplicating.")
        for row in tracks:
            if not isinstance(row, dict) or row.get("property") not in {
                "visual.x", "visual.y", "visual.width", "visual.height", "visual.rotation", "visual.opacity", "visual.fill",
            } or not set(row).issubset({"track_id", "target_thing_id", "property", "keyframes", "easing", "cycles"}):
                raise AuthoringError("authoring.invalid_duplicate", "Duplicate supports ordinary visual tracks only.")
            frames = row.get("keyframes", ())
            if not isinstance(frames, (list, tuple)) or any(not isinstance(frame, Mapping) or set(frame) != {"tick", "value"} for frame in frames):
                raise AuthoringError("authoring.invalid_duplicate", "Repair the source animation before duplicating.")
            row["track_id"] = self.allocate_id("track")
            row["target_thing_id"] = str(new_id)
            if row["property"] in {"visual.x", "visual.y"}:
                for frame in frames:
                    _visual_number(frame.get("value"), "Position keyframe", minimum=-10000, maximum=10000)
        # Rules, graph edges, containment and Definition lineage are deliberately
        # not copied; the author can wire the independent new Thing explicitly.
        clicked = PortRecord(CLICKED_PORT_ID, CLICKED_PORT_NAME, PortKind.EVENT, PortDirection.OUT)
        self._commit(AddThing(ThingRecord(new_id, thing.label + " copy", state, {CLICKED_PORT_ID: clicked})))
        self.editor.selection = {new_id}
        return new_id

    def make_reusable(self, root_id: str | ThingId, *, definition_id: str | None = None) -> DefinitionId:
        root = root_id if isinstance(root_id, ThingId) else ThingId(root_id)
        if root in self.document.instances:
            raise AuthoringError("authoring.already_reusable", "This Stage group is already a reusable instance.")
        selected = sorted(self._descendants(root), key=str)
        definition = DefinitionId(definition_id or self.allocate_id("definition"))
        mapping = {thing_id: ElementId(f"element-{index:04d}") for index, thing_id in enumerate(selected)}
        templates = {}
        for tid in selected:
            thing = self.document.things[tid]
            permitted = []
            for port_id, key in ((CHANGE_COLOUR_PORT_ID, "fill"), (SET_OPACITY_PORT_ID, "opacity")):
                attachment = visual_rule_for_port(thing, port_id)
                port = thing.ports.get(port_id)
                if attachment is None or port is None or port.kind is not PortKind.COMMAND or port.direction is not PortDirection.IN:
                    continue
                config = attachment.authored_config
                actions = config.get("actions")
                if not isinstance(actions, (list, tuple)) or len(actions) != 1:
                    continue
                action = actions[0]
                if not isinstance(action, Mapping) or set(action) != {"action", "key", "value"} or action["action"] != "set_public" or action["key"] != "visual." + key:
                    continue
                try:
                    _normalise_visual_state({key: action["value"]}, base=thing.authored_state.get("visual"))
                except AuthoringError:
                    continue
                permitted.append(attachment.attachment_id)
            if permitted:
                templates[tid] = tuple(permitted)
        self._commit(PromoteGroup(root, definition, mapping, {}, templates))
        self.editor.selection = {root}
        return definition

    def instantiate_reusable(
        self,
        definition_id: str | DefinitionId,
        *,
        offset_x: float | None = None,
        offset_y: float | None = None,
    ) -> ThingId:
        definition = definition_id if isinstance(definition_id, DefinitionId) else DefinitionId(definition_id)
        record = self.document.definitions.get(definition)
        if record is None:
            raise AuthoringError("authoring.unknown_reusable", "That reusable part is not available.")
        existing_count = sum(1 for instance in self.document.instances.values() if instance.definition_id == definition)
        default_offset = 48.0 * max(existing_count, 1)
        dx = default_offset if offset_x is None else _visual_number(offset_x, "Horizontal instance offset", minimum=-10000, maximum=10000)
        dy = default_offset if offset_y is None else _visual_number(offset_y, "Vertical instance offset", minimum=-10000, maximum=10000)
        thing_by_element = {
            element_id: ThingId(self.allocate_id("thing")) for element_id in record.elements
        }
        relations = {
            element_id: RelationId(self.allocate_id("contains"))
            for element_id in record.elements
            if element_id != record.root_element_id
        }
        root_id = thing_by_element[record.root_element_id]
        behaviour_allocations = {
            element_id: {template_id: BehaviourAttachmentId(self.allocate_id("behaviour"))
                for template_id in sorted(element.behaviours, key=str)}
            for element_id, element in record.elements.items() if element.behaviours
        }
        operations: list[Any] = [InstantiateDefinition(definition, thing_by_element, relations, behaviour_allocations)]
        for element_id, thing_id in thing_by_element.items():
            element = record.elements[element_id]
            state = deepcopy(dict(element.authored_state))
            overrides: dict[str, Any] = {}
            visual = state.get("visual")
            if isinstance(visual, Mapping):
                shifted = _normalise_visual_state(
                    {"x": float(visual.get("x", 0)) + dx, "y": float(visual.get("y", 0)) + dy},
                    base=visual,
                )
                state["visual"] = shifted
                overrides["visual"] = deepcopy(shifted)
            if "timeline_tracks" in state:
                tracks = self._translated_timeline_tracks(
                    state["timeline_tracks"],
                    thing_id=thing_id,
                    dx=dx,
                    dy=dy,
                )
                state["timeline_tracks"] = tracks
                overrides["timeline_tracks"] = deepcopy(tracks)
            if state != dict(element.authored_state):
                operations.append(SetAuthoredState(thing_id, state))
            for key, value in overrides.items():
                operations.append(SetInstanceStateOverride(root_id, definition, element_id, key, value))
        self._commit(*operations)
        self.editor.selection = {root_id}
        return root_id

    def attach_rule(
        self,
        thing_id: str | ThingId,
        *,
        attachment_id: str | None = None,
        event: str = "activate",
        actions: Sequence[Mapping[str, Any]] | None = None,
    ) -> BehaviourAttachmentId:
        return self._attach_projection(
            thing_id,
            projection="Rule",
            attachment_id=attachment_id,
            event=event,
            actions=actions or ({"action": "emit", "event": "activated", "payload": True},),
        )

    def attach_behaviour(
        self,
        thing_id: str | ThingId,
        *,
        attachment_id: str | None = None,
        event: str = "activate",
        actions: Sequence[Mapping[str, Any]] | None = None,
    ) -> BehaviourAttachmentId:
        return self._attach_projection(
            thing_id,
            projection="Behaviour",
            attachment_id=attachment_id,
            event=event,
            actions=actions or ({"action": "emit", "event": "activated", "payload": True},),
        )

    def _attach_projection(
        self,
        thing_id: str | ThingId,
        *,
        projection: str,
        attachment_id: str | None,
        event: str,
        actions: Sequence[Mapping[str, Any]],
        authored_metadata: Mapping[str, Any] | None = None,
        extra_operations: Sequence[Any] = (),
    ) -> BehaviourAttachmentId:
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        attachment = BehaviourAttachmentId(attachment_id or self.allocate_id("behaviour"))
        revision = self.allocate_id("ir") + ":1"
        plain_actions = [dict(action) for action in actions]
        try:
            program = compile_rule(
                f"author-{projection.lower()}",
                str(event),
                plain_actions,
                behaviour_revision=revision,
            )
        except Exception as exc:
            raise AuthoringError("authoring.invalid_behaviour", "This Rule or Behaviour cannot be represented safely.") from exc
        config: dict[str, Any] = {
            "projection": projection,
            "event": str(event),
            "actions": plain_actions,
        }
        if authored_metadata:
            config.update(dict(authored_metadata))
        record = BehaviourAttachmentRecord(attachment, revision, config)
        self._commit(*extra_operations, AddBehaviourAttachment(tid, record))
        self.programs[revision] = program
        return attachment

    def attach_visual_rule(
        self,
        thing_id: str | ThingId,
        *,
        fill: str,
        attachment_id: str | None = None,
    ) -> BehaviourAttachmentId:
        """Attach the first beginner visual Rule through the common constrained IR."""
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        if any(
            behaviour.authored_config.get("projection") == "Rule"
            and behaviour.authored_config.get("author_kind") == VISUAL_FILL_RULE_KIND
            for behaviour in thing.behaviours.values()
        ):
            raise AuthoringError(
                "authoring.rule_exists",
                "This Thing already has a click colour Rule. Edit the existing Rule below.",
            )
        visual = thing.authored_state.get("visual")
        if not isinstance(visual, Mapping):
            raise AuthoringError("authoring.rule_requires_visual", "Choose a visible Thing for this Rule.")
        target_visual = _normalise_visual_state({"fill": fill}, base=visual)
        operations: list[Any] = []
        action_port = thing.ports.get(CHANGE_COLOUR_PORT_ID)
        if action_port is None:
            operations.append(
                AddPort(
                    tid,
                    PortRecord(
                        CHANGE_COLOUR_PORT_ID,
                        CHANGE_COLOUR_PORT_NAME,
                        PortKind.COMMAND,
                        PortDirection.IN,
                    ),
                )
            )
        elif action_port.kind is not PortKind.COMMAND or action_port.direction is not PortDirection.IN:
            raise AuthoringError(
                "authoring.connection_action_conflict",
                "This Thing has an incompatible advanced port where Change colour would be exposed.",
            )
        return self._attach_projection(
            tid,
            projection="Rule",
            attachment_id=attachment_id,
            event=POINTER_CLICK_EVENT,
            actions=({"action": "set_public", "key": "visual.fill", "value": target_visual["fill"]},),
            authored_metadata={"author_kind": VISUAL_FILL_RULE_KIND},
            extra_operations=operations,
        )

    def update_visual_rule(
        self,
        thing_id: str | ThingId,
        attachment_id: str | BehaviourAttachmentId,
        *,
        fill: str,
    ) -> BehaviourAttachmentId:
        """Edit a beginner visual Rule while retaining its stable attachment identity."""
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        aid = attachment_id if isinstance(attachment_id, BehaviourAttachmentId) else BehaviourAttachmentId(attachment_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        prior = thing.behaviours.get(aid)
        if prior is None:
            raise AuthoringError("authoring.unknown_rule", "That Rule is no longer attached to this Thing.")
        config = dict(prior.authored_config)
        if config.get("projection") != "Rule" or config.get("author_kind") != VISUAL_FILL_RULE_KIND:
            raise AuthoringError("authoring.unsupported_rule_edit", "This advanced Behaviour cannot be edited with the beginner Rule controls.")
        visual = thing.authored_state.get("visual")
        if not isinstance(visual, Mapping):
            raise AuthoringError("authoring.rule_requires_visual", "Choose a visible Thing for this Rule.")
        target_visual = _normalise_visual_state({"fill": fill}, base=visual)
        actions = [{"action": "set_public", "key": "visual.fill", "value": target_visual["fill"]}]
        revision = self.allocate_id("ir") + ":1"
        try:
            program = compile_rule("author-rule", POINTER_CLICK_EVENT, actions, behaviour_revision=revision)
        except Exception as exc:
            raise AuthoringError("authoring.invalid_behaviour", "This Rule cannot be represented safely.") from exc
        replacement = BehaviourAttachmentRecord(
            aid,
            revision,
            {
                "projection": "Rule",
                "event": POINTER_CLICK_EVENT,
                "actions": actions,
                "author_kind": VISUAL_FILL_RULE_KIND,
            },
        )
        operations: list[Any] = []
        action_port = thing.ports.get(CHANGE_COLOUR_PORT_ID)
        if action_port is None:
            operations.append(
                AddPort(
                    tid,
                    PortRecord(
                        CHANGE_COLOUR_PORT_ID,
                        CHANGE_COLOUR_PORT_NAME,
                        PortKind.COMMAND,
                        PortDirection.IN,
                    ),
                )
            )
        elif action_port.kind is not PortKind.COMMAND or action_port.direction is not PortDirection.IN:
            raise AuthoringError(
                "authoring.connection_action_conflict",
                "This Thing has an incompatible advanced port where Change colour would be exposed.",
            )
        operations.append(ReplaceBehaviourAttachment(tid, replacement))
        self._commit(*operations)
        self.programs.pop(prior.behaviour_revision, None)
        self.programs[revision] = program
        return aid

    def set_visual_action_rule(
        self, thing_id: str | ThingId, *, kind: str, values: Mapping[str, Any],
        attachment_id: str | None = None,
    ) -> BehaviourAttachmentId:
        """Author bounded position/opacity commands using the existing Rule IR."""
        if kind == VISUAL_OPACITY_RULE_KIND:
            port_id, fields = SET_OPACITY_PORT_ID, ("opacity",)
        elif kind == VISUAL_POSITION_RULE_KIND:
            port_id, fields = MOVE_TO_PORT_ID, ("x", "y")
        else:
            raise AuthoringError("authoring.invalid_behaviour", "Choose a supported visual action.")
        if not isinstance(values, Mapping) or set(values) != set(fields):
            raise AuthoringError("authoring.invalid_behaviour", "Supply exactly the parameters for this action.")
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned or not isinstance(thing.authored_state.get("visual"), Mapping):
            raise AuthoringError("authoring.rule_requires_visual", "Choose a visible Thing for this Rule.")
        target = _normalise_visual_state(values, base=thing.authored_state["visual"])
        actions = [{"action": "set_public", "key": "visual." + key, "value": target[key]} for key in fields]
        existing = visual_rule_for_port(thing, port_id)
        if attachment_id is None and any(row.authored_config.get("author_kind") == kind for row in thing.behaviours.values()):
            raise AuthoringError("authoring.rule_exists", "Edit the existing Rule for this action.")
        if attachment_id is not None and (existing is None or str(existing.attachment_id) != attachment_id):
            raise AuthoringError("authoring.unsupported_rule_edit", "An existing Rule keeps its action type.")
        port = thing.ports.get(port_id)
        operations: list[Any] = []
        if port is None:
            operations.append(AddPort(tid, PortRecord(port_id, VISUAL_COMMANDS[port_id][1], PortKind.COMMAND, PortDirection.IN)))
        elif port.kind is not PortKind.COMMAND or port.direction is not PortDirection.IN:
            raise AuthoringError("authoring.connection_action_conflict", "This action conflicts with an advanced port.")
        if existing is None:
            return self._attach_projection(tid, projection="Rule", attachment_id=None,
                event=POINTER_CLICK_EVENT, actions=actions, authored_metadata={"author_kind": kind},
                extra_operations=operations)
        revision = self.allocate_id("ir") + ":1"
        program = compile_rule("author-rule", POINTER_CLICK_EVENT, actions, behaviour_revision=revision)
        config = {"projection": "Rule", "event": POINTER_CLICK_EVENT, "actions": actions, "author_kind": kind}
        operations.append(ReplaceBehaviourAttachment(tid, BehaviourAttachmentRecord(existing.attachment_id, revision, config)))
        self._commit(*operations)
        self.programs[revision] = program
        return existing.attachment_id

    def remove_rule(
        self,
        thing_id: str | ThingId,
        attachment_id: str | BehaviourAttachmentId,
    ) -> None:
        """Remove a Rule through a canonical semantic transaction."""
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        aid = attachment_id if isinstance(attachment_id, BehaviourAttachmentId) else BehaviourAttachmentId(attachment_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        prior = thing.behaviours.get(aid)
        if prior is None or prior.authored_config.get("projection") != "Rule":
            raise AuthoringError("authoring.unknown_rule", "That Rule is no longer attached to this Thing.")
        self._commit(RemoveBehaviourAttachment(tid, aid))
        self.programs.pop(prior.behaviour_revision, None)

    def connect(
        self,
        *,
        source_thing_id: str | ThingId,
        source_port_id: str | PortId,
        target_thing_id: str | ThingId,
        target_port_id: str | PortId,
        connection_id: str | None = None,
    ) -> ConnectionId:
        source_thing = source_thing_id if isinstance(source_thing_id, ThingId) else ThingId(source_thing_id)
        source_port = source_port_id if isinstance(source_port_id, PortId) else PortId(source_port_id)
        target_thing = target_thing_id if isinstance(target_thing_id, ThingId) else ThingId(target_thing_id)
        target_port = target_port_id if isinstance(target_port_id, PortId) else PortId(target_port_id)
        connection = ConnectionId(connection_id or self.allocate_id("connection"))
        self._commit(
            AddConnection(
                ConnectionRecord(
                    connection,
                    ConnectionEndpoint(source_thing, source_port),
                    ConnectionEndpoint(target_thing, target_port),
                )
            )
        )
        return connection

    def _has_visual_fill_rule(self, thing: ThingRecord) -> bool:
        return any(
            behaviour.authored_config.get("projection") == "Rule"
            and behaviour.authored_config.get("author_kind") == VISUAL_FILL_RULE_KIND
            and behaviour.authored_config.get("event") == POINTER_CLICK_EVENT
            for behaviour in thing.behaviours.values()
        )

    def _require_named_connection_endpoints(
        self,
        source_thing: ThingId,
        source_port: PortId,
        target_thing: ThingId,
        target_port: PortId,
    ) -> None:
        source = self.document.things.get(source_thing)
        target = self.document.things.get(target_thing)
        if source is None or source.tombstoned or target is None or target.tombstoned:
            raise AuthoringError(
                "authoring.connection_thing_unavailable",
                "Choose source and target Things that are still available.",
            )
        source_record = source.ports.get(source_port)
        if (
            source_port != CLICKED_PORT_ID
            or source_record is None
            or source_record.kind is not PortKind.EVENT
            or source_record.direction is not PortDirection.OUT
        ):
            raise AuthoringError(
                "authoring.connection_event_unavailable",
                "Choose an available source event. Visible Things expose Clicked.",
            )
        target_record = target.ports.get(target_port)
        if (
            target_port not in VISUAL_COMMANDS
            or target_record is None
            or target_record.kind is not PortKind.COMMAND
            or target_record.direction is not PortDirection.IN
            or visual_rule_for_port(target, target_port) is None
        ):
            raise AuthoringError(
                "authoring.connection_action_unavailable",
                "Choose an available target action. Add a matching visual Rule to the target Thing first.",
            )

    def connect_named(
        self,
        *,
        source_thing_id: str | ThingId,
        source_port_id: str | PortId,
        target_thing_id: str | ThingId,
        target_port_id: str | PortId,
        connection_id: str | None = None,
    ) -> ConnectionId:
        """Create a beginner Connection from named, real canonical endpoint choices."""
        source_thing = source_thing_id if isinstance(source_thing_id, ThingId) else ThingId(source_thing_id)
        source_port = source_port_id if isinstance(source_port_id, PortId) else PortId(source_port_id)
        target_thing = target_thing_id if isinstance(target_thing_id, ThingId) else ThingId(target_thing_id)
        target_port = target_port_id if isinstance(target_port_id, PortId) else PortId(target_port_id)
        self._require_named_connection_endpoints(source_thing, source_port, target_thing, target_port)
        return self.connect(
            source_thing_id=source_thing,
            source_port_id=source_port,
            target_thing_id=target_thing,
            target_port_id=target_port,
            connection_id=connection_id,
        )

    def update_named_connection(
        self,
        connection_id: str | ConnectionId,
        *,
        source_thing_id: str | ThingId,
        source_port_id: str | PortId,
        target_thing_id: str | ThingId,
        target_port_id: str | PortId,
    ) -> ConnectionId:
        """Edit Connection endpoints without replacing its stable ConnectionId."""
        connection = connection_id if isinstance(connection_id, ConnectionId) else ConnectionId(connection_id)
        source_thing = source_thing_id if isinstance(source_thing_id, ThingId) else ThingId(source_thing_id)
        source_port = source_port_id if isinstance(source_port_id, PortId) else PortId(source_port_id)
        target_thing = target_thing_id if isinstance(target_thing_id, ThingId) else ThingId(target_thing_id)
        target_port = target_port_id if isinstance(target_port_id, PortId) else PortId(target_port_id)
        self._require_named_connection_endpoints(source_thing, source_port, target_thing, target_port)
        self._commit(
            ReplaceConnection(
                ConnectionRecord(
                    connection,
                    ConnectionEndpoint(source_thing, source_port),
                    ConnectionEndpoint(target_thing, target_port),
                )
            )
        )
        return connection

    def remove_connection(self, connection_id: str | ConnectionId) -> None:
        connection = connection_id if isinstance(connection_id, ConnectionId) else ConnectionId(connection_id)
        self._commit(TombstoneConnection(connection))

    def connection_authoring_projection(self) -> dict[str, Any]:
        """Project canonical endpoints into the bounded beginner Connection vocabulary."""
        sources: list[dict[str, Any]] = []
        targets: list[dict[str, Any]] = []
        for thing_id, thing in sorted(self.document.things.items(), key=lambda row: str(row[0])):
            if thing.tombstoned:
                continue
            visual = thing.authored_state.get("visual")
            clicked = thing.ports.get(CLICKED_PORT_ID)
            if (
                isinstance(visual, Mapping)
                and clicked is not None
                and clicked.kind is PortKind.EVENT
                and clicked.direction is PortDirection.OUT
            ):
                sources.append({
                    "thing_id": str(thing_id),
                    "thing_label": thing.label,
                    "events": [{"port_id": str(clicked.port_id), "label": clicked.name}],
                })
            actions = []
            if isinstance(visual, Mapping):
                for port_id in VISUAL_COMMANDS:
                    port = thing.ports.get(port_id)
                    if (port is not None and port.kind is PortKind.COMMAND
                        and port.direction is PortDirection.IN and visual_rule_for_port(thing, port_id) is not None):
                        actions.append({"port_id": str(port_id), "label": port.name})
            if actions:
                targets.append({"thing_id": str(thing_id), "thing_label": thing.label, "actions": actions})

        cards: list[dict[str, Any]] = []
        for connection in sorted(self.document.connections.values(), key=lambda row: str(row.connection_id)):
            if connection.tombstoned:
                continue
            source = self.document.things.get(connection.source.thing_id)
            target = self.document.things.get(connection.target.thing_id)
            source_port = None if source is None else source.ports.get(connection.source.port_id)
            target_port = None if target is None else target.ports.get(connection.target.port_id)
            supported = bool(
                source is not None
                and target is not None
                and connection.source.port_id == CLICKED_PORT_ID
                and connection.target.port_id in VISUAL_COMMANDS
                and source_port is not None
                and source_port.kind is PortKind.EVENT
                and source_port.direction is PortDirection.OUT
                and target_port is not None
                and target_port.kind is PortKind.COMMAND
                and target_port.direction is PortDirection.IN
                and visual_rule_for_port(target, connection.target.port_id) is not None
            )
            stale_message = None
            if connection.target.port_id in VISUAL_COMMANDS and target is not None and visual_rule_for_port(target, connection.target.port_id) is None:
                action_label = VISUAL_COMMANDS[connection.target.port_id][1]
                stale_message = (
                    f"{target.label} no longer has its {action_label} Rule. "
                    "Add that Rule again, edit this Connection, or delete it."
                )
            elif not supported:
                stale_message = "This advanced Connection is preserved, but its endpoint is not supported by ordinary visual Play."
            cards.append({
                "connection_id": str(connection.connection_id),
                "source_thing_id": str(connection.source.thing_id),
                "source_thing_label": source.label if source is not None else "Unavailable Thing",
                "source_port_id": str(connection.source.port_id),
                "source_event_label": source_port.name if source_port is not None else "Unavailable event",
                "target_thing_id": str(connection.target.thing_id),
                "target_thing_label": target.label if target is not None else "Unavailable Thing",
                "target_port_id": str(connection.target.port_id),
                "target_action_label": target_port.name if target_port is not None else "Unavailable action",
                "play_supported": supported,
                "recovery": stale_message,
            })
        return {"sources": sources, "targets": targets, "connections": cards}

    def add_timeline_track(
        self,
        thing_id: str | ThingId,
        *,
        property_name: str,
        keyframes: Sequence[Mapping[str, Any]],
        track_id: str | None = None,
    ) -> str:
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        if not property_name or any(word in property_name.lower() for word in ("nodepath", "resourceuid")):
            raise AuthoringError("authoring.invalid_timeline_target", "Timeline tracks must target an authored Thing property.")
        identifier = track_id or self.allocate_id("track")
        state = dict(thing.authored_state)
        tracks = [dict(row) for row in state.get("timeline_tracks", [])]
        if any(row.get("track_id") == identifier for row in tracks):
            raise AuthoringError("authoring.duplicate_timeline_track", "That Timeline track already exists.")
        clean_keyframes = [dict(row) for row in keyframes]
        tracks.append(
            {
                "track_id": identifier,
                "target_thing_id": str(tid),
                "property": str(property_name),
                "keyframes": clean_keyframes,
            }
        )
        state["timeline_tracks"] = tracks
        self._commit(SetAuthoredState(tid, state))
        return identifier

    def edit_visual_timeline(
        self, thing_id: str | ThingId, *, property_name: str | None = None,
        keyframes: Sequence[Mapping[str, Any]] | None = None,
        track_id: str | None = None, remove: bool = False,
        easing: str | None = None, cycles: int | None = None,
    ) -> str:
        """Publish a bounded ordinary visual track, preserving its identity on edit.

        The existing general Timeline API is retained for historical content.
        The ordinary vocabulary shares numeric visual properties and bounded interpolation
        semantics with editor preview and the real Godot target.
        """
        limits = {
            "visual.x": (-10000, 10000), "visual.y": (-10000, 10000),
            "visual.width": (12, 4096), "visual.height": (12, 4096),
            "visual.rotation": (-3600, 3600), "visual.opacity": (0, 1), "visual.fill": (0, 0),
        }
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned or not isinstance(thing.authored_state.get("visual"), Mapping):
            raise AuthoringError("authoring.invalid_timeline", "Select a concrete visible Thing.")
        state = deepcopy(dict(thing.authored_state))
        raw_tracks = state.get("timeline_tracks", ())
        if not isinstance(raw_tracks, (list, tuple)):
            raise AuthoringError("authoring.invalid_timeline", "This Thing has an invalid Timeline collection.")
        tracks = list(raw_tracks)
        index = None
        if track_id is not None:
            matches = [i for i, row in enumerate(tracks) if isinstance(row, Mapping) and row.get("track_id") == track_id]
            if len(matches) != 1:
                raise AuthoringError("authoring.invalid_timeline", "The animation track is no longer available.")
            index = matches[0]
            old = tracks[index]
            if old.get("property") not in limits or old.get("target_thing_id") != str(tid):
                raise AuthoringError("authoring.invalid_timeline", "This is not an ordinary visual animation track.")
            if not remove and (
                not set(old).issubset({"track_id", "target_thing_id", "property", "keyframes", "easing", "cycles"})
                or any(not isinstance(frame, Mapping) or set(frame) != {"tick", "value"} for frame in old.get("keyframes", ()))
            ):
                raise AuthoringError("authoring.invalid_timeline", "This track contains advanced data that cannot be edited here.")
            if property_name is not None and property_name != old["property"]:
                raise AuthoringError("authoring.invalid_timeline", "An existing track keeps its property.")
            property_name = old["property"]
            if easing is None:
                easing = old.get("easing", "linear")
            if cycles is None:
                cycles = old.get("cycles", 1)
        if remove:
            if index is None:
                raise AuthoringError("authoring.invalid_timeline", "Choose the track to remove.")
            tracks.pop(index)
        else:
            if property_name not in limits:
                raise AuthoringError("authoring.invalid_timeline", "Choose a supported visual animation property.")
            if index is None and any(isinstance(row, Mapping) and row.get("property") == property_name for row in tracks):
                raise AuthoringError("authoring.duplicate_timeline_track", "Edit the existing track for this property instead.")
            if not isinstance(keyframes, (list, tuple)) or not 2 <= len(keyframes) <= 64:
                raise AuthoringError("authoring.invalid_timeline", "Use 2 to 64 keyframes.")
            lower, upper = limits[property_name]
            clean = []
            previous = -1.0
            for frame in keyframes:
                if not isinstance(frame, Mapping) or set(frame) != {"tick", "value"}:
                    raise AuthoringError("authoring.invalid_timeline", "Each keyframe requires a tick and a value.")
                tick = _visual_number(frame["tick"], "Keyframe tick", minimum=0, maximum=3600)
                if not tick.is_integer() or tick <= previous:
                    raise AuthoringError("authoring.invalid_timeline", "Use distinct, increasing whole-number ticks.")
                if property_name == "visual.fill":
                    value = frame["value"]
                    if not isinstance(value, str) or _VISUAL_FILL.fullmatch(value) is None:
                        raise AuthoringError("authoring.invalid_timeline", "Colour keys must be six-digit RGB colours.")
                    value = value.lower()
                else:
                    value = _visual_number(frame["value"], "Keyframe value", minimum=lower, maximum=upper)
                clean.append({"tick": tick, "value": value})
                previous = tick
            easing = "linear" if easing is None else easing
            cycles = 1 if cycles is None else cycles
            if not isinstance(easing, str) or easing not in VISUAL_EASINGS:
                raise AuthoringError("authoring.invalid_timeline", "Choose a supported interpolation.")
            if isinstance(cycles, bool) or not isinstance(cycles, int) or not 1 <= cycles <= 8:
                raise AuthoringError("authoring.invalid_timeline", "Choose 1 to 8 animation cycles.")
            if clean[0]["tick"] + cycles * (clean[-1]["tick"] - clean[0]["tick"]) > 3600:
                raise AuthoringError("authoring.invalid_timeline", "Repeated animation must finish by tick 3600.")
            if index is None:
                if len(tracks) >= 4096:
                    raise AuthoringError("authoring.invalid_timeline", "This Thing has reached the supported track limit.")
                track_id = self.allocate_id("track")
            row = {"track_id": track_id, "target_thing_id": str(tid), "property": property_name, "keyframes": clean}
            if easing != "linear":
                row["easing"] = easing
            if cycles != 1:
                row["cycles"] = cycles
            if index is None:
                tracks.append(row)
            else:
                tracks[index] = row
        state["timeline_tracks"] = tracks
        operations: list[Any] = [SetAuthoredState(tid, state)]
        operations.extend(self._instance_override_operations(tid, {"timeline_tracks": tracks}))
        self._commit(*operations)
        return str(track_id)

    def update_visual_state(
        self,
        thing_id: str | ThingId,
        *,
        visual: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Transactionally update one concrete visual and its explicit instance overlay."""
        tid = thing_id if isinstance(thing_id, ThingId) else ThingId(thing_id)
        thing = self.document.things.get(tid)
        if thing is None or thing.tombstoned:
            raise AuthoringError("authoring.unknown_thing", "That Thing is no longer available to edit.")
        state = dict(thing.authored_state)
        previous = state.get("visual")
        state["visual"] = _normalise_visual_state(
            visual,
            base=previous if isinstance(previous, Mapping) else None,
        )
        operations: list[Any] = [SetAuthoredState(tid, state)]
        operations.extend(self._instance_override_operations(tid, {"visual": state["visual"]}))
        self._commit(*operations)
        return dict(state["visual"])

    def import_asset_thing(
        self,
        *,
        content: bytes,
        source_name: str,
        media_type: str,
        media_semantics: Mapping[str, Any],
        provenance: Mapping[str, Any],
        licence_attribution: Mapping[str, Any],
        derivation_lineage: Sequence[Mapping[str, Any]],
        asset_id: str | None = None,
        thing_id: str | None = None,
        label: str | None = None,
    ) -> tuple[ThingId, AssetId]:
        if not isinstance(content, (bytes, bytearray)) or not content:
            raise AuthoringError("authoring.empty_import", "Choose a non-empty source file to import.")
        required_maps = (media_semantics, provenance, licence_attribution)
        if any(not isinstance(value, Mapping) or not value for value in required_maps):
            raise AuthoringError(
                "authoring.incomplete_protected_asset",
                "Imported media needs complete media, provenance and licence information.",
            )
        if not derivation_lineage:
            raise AuthoringError(
                "authoring.incomplete_protected_asset",
                "Imported media needs explicit derivation lineage.",
            )
        aid = AssetId(asset_id or self.allocate_id("asset"))
        if aid in self.project.assets:
            raise AuthoringError("authoring.asset_exists", "That Asset already has an immutable revision in this project.")
        digest = "sha256:" + sha256(bytes(content)).hexdigest()
        try:
            asset = ProtectedAssetRevision.create(
                aid,
                source_digest=digest,
                source_identity={"name": str(source_name), "origin": "author-import"},
                source_metadata={"media_type": str(media_type), "byte_length": len(content)},
                media_semantics=dict(media_semantics),
                provenance=dict(provenance),
                licence_attribution=dict(licence_attribution),
                derivation_lineage=tuple(dict(row) for row in derivation_lineage),
            )
        except SerializationError as exc:
            raise AuthoringError(exc.code, str(exc)) from exc
        tid = ThingId(thing_id or self.allocate_id("thing"))
        state = {"asset_id": str(aid), "asset_revision_digest": asset.revision_digest}
        assets = dict(self.project.assets)
        assets[aid] = asset
        self._commit(AddThing(ThingRecord(tid, label or source_name, state)), assets=assets)
        return tid, aid

    def select(self, thing_ids: Sequence[str | ThingId]) -> None:
        selected = {value if isinstance(value, ThingId) else ThingId(value) for value in thing_ids}
        for thing_id in selected:
            thing = self.document.things.get(thing_id)
            if thing is None or thing.tombstoned:
                raise AuthoringError("authoring.unknown_thing", "Selection contains a Thing that is no longer available.")
        self.editor.selection = selected

    def set_inspect_open(self, value: bool) -> None:
        self.editor.inspect_open = bool(value)

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-ready projection, with transient editor state explicitly separate."""
        parent_by_child: dict[ThingId, ThingId] = {}
        for relation in self.document.relationships.values():
            if not relation.tombstoned and relation.kind is RelationshipKind.CONTAINS:
                parent_by_child[relation.target] = relation.source
        things = []
        for thing_id in sorted(self.document.things, key=str):
            thing = self.document.things[thing_id]
            if thing.tombstoned:
                continue
            things.append(
                {
                    "thing_id": str(thing_id),
                    "label": thing.label,
                    "authored_state": _json_value(dict(thing.authored_state)),
                    "parent_thing_id": None if thing_id not in parent_by_child else str(parent_by_child[thing_id]),
                    "ports": [
                        {
                            "port_id": str(port.port_id),
                            "name": port.name,
                            "kind": port.kind.value,
                            "direction": port.direction.value,
                        }
                        for port in sorted(thing.ports.values(), key=lambda row: str(row.port_id))
                    ],
                    "behaviours": [
                        {
                            "attachment_id": str(behaviour.attachment_id),
                            "behaviour_revision": behaviour.behaviour_revision,
                            "authored_config": _json_value(dict(behaviour.authored_config)),
                        }
                        for behaviour in sorted(thing.behaviours.values(), key=lambda row: str(row.attachment_id))
                    ],
                }
            )
        definitions = [
            {
                "definition_id": str(definition.definition_id),
                "revision": definition.revision,
                "root_thing_id": str(root_id),
                "element_count": len(definition.elements),
            }
            for root_id, instance in sorted(self.document.instances.items(), key=lambda row: str(row[0]))
            for definition in (self.document.definitions[instance.definition_id],)
        ]
        connections = [
            {
                "connection_id": str(connection.connection_id),
                "source": {"thing_id": str(connection.source.thing_id), "port_id": str(connection.source.port_id)},
                "target": {"thing_id": str(connection.target.thing_id), "port_id": str(connection.target.port_id)},
            }
            for connection in sorted(self.document.connections.values(), key=lambda row: str(row.connection_id))
            if not connection.tombstoned
        ]
        assets = [
            {
                "asset_id": str(asset.asset_id),
                "revision_digest": asset.revision_digest,
                "source_digest": asset.source_digest,
                "source_identity": _json_value(dict(asset.source_identity)),
                "source_metadata": _json_value(dict(asset.source_metadata)),
                "media_semantics": _json_value(dict(asset.media_semantics)),
                "provenance": _json_value(dict(asset.provenance)),
                "licence_attribution": _json_value(dict(asset.licence_attribution)),
                "derivation_lineage": _json_value(list(asset.derivation_lineage)),
            }
            for asset in sorted(self.project.assets.values(), key=lambda row: str(row.asset_id))
        ]
        return {
            "canonical": {
                "project_id": str(self.document.project_id),
                "project_revision_id": str(self.document.project_revision_id),
                "things": things,
                "definitions": definitions,
                "connections": connections,
                "assets": assets,
            },
            "editor": {
                "selection": sorted(map(str, self.editor.selection)),
                "inspect_open": self.editor.inspect_open,
            },
            "authoring": {
                "connections": self.connection_authoring_projection(),
            },
        }


def _json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _json_value(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(child) for child in value]
    if isinstance(value, (ThingId, AssetId, PortId, BehaviourAttachmentId, DefinitionId, ConnectionId, ElementId, RelationId)):
        return str(value)
    if isinstance(value, bytes):
        return {"byte_length": len(value)}
    return value


def assert_author_surface_vocabulary(text: str) -> None:
    """Fail a production UI contract if ordinary surface copy leaks substrate jargon."""
    lowered = text.lower()
    leaked = [term for term in _FORBIDDEN_AUTHOR_VOCABULARY if term in lowered]
    if leaked:
        raise AuthoringError(
            "authoring.substrate_vocabulary_leak",
            "Ordinary authoring copy contains implementation terminology: " + ", ".join(leaked),
        )
