# Interactive Media Authoring Renaissance — first implementation increment

Refs #76. #77 stays open. Base: `99eef4e9a7220e9a9bc7e79566e4f12f0ade87c7`. Disposition: Draft/HOLD.

## Authoring guide

1. Add two or more rectangle/ellipse Things using the Stage. Select them using the existing selection controls.
2. In Arrange layout boxes, choose an edge or centre alignment and press Arrange. Select at least three concrete Things to distribute their centres. Distribution retains the first and last centres, breaking ties by stable ThingId. This is an unrotated authored layout-box operation, not painted-shape alignment.
3. Select a single Thing and add a visual animation using the existing Timeline form. Expand Edit keyframes, add a keyframe, adjust its tick and value, and Save keyframes. Existing tracks keep their track identity. Remove keyframe or Remove track to revise the animation. Use the existing Preview, scrubber and real Godot Play/Stop.
4. Save and download a recovery archive through the existing recovery surface.

## Canonical mapping and bounded scope

Layout uses one SetAuthoredState transaction plus existing instance overrides. It preserves the hierarchy, Thing IDs, and Rule/Connection ownership. A moved Thing's positional keyframes move by exactly the same delta. Selection must contain 2–128 distinct concrete visual Things (3–128 for distribution). Group translation remains the existing separate operation. No new schema or runtime adapter is introduced.

Ordinary Timeline authoring uses the existing canonical timeline_tracks record and existing Godot linear interpolation. The ordinary editor admits 2–64 keyframes at distinct increasing whole ticks 0–3600, with property-specific bounds, for x/y/width/height/rotation only. Edits retain the track ID and property; deletion explicitly removes that track. Existing advanced Timeline API and historical records are retained. Multiple tracks may target different supported properties. Ordinary authoring refuses a second track for the same property to avoid ambiguous application. Concrete instance edits write explicit overrides. Keyframe editing is not undo/redo.

## Evidence gates (not executed at authoring time)

- Existing SMX-051G production tests include layout, projection, instance overrides, bounded Timeline editing and invalid-edit rollback.
- SMX-051C browser/Godot campaign now edits a third keyframe using the visible editor and expects a non-collinear midpoint from the real Godot runtime.
- SMX-051G browser campaign exercises the new layout control before the retained group/reuse/connection/Play/Stop/save/recovery flow.
- Existing SMX-038 workflow carries the above campaigns. Exact run and source must be checked before admission.

## Residual capability ledger

Not implemented by this increment: authored text or rendered imported images; object duplication; easing/loop triggers; new Rules or event/command types; reusable Behaviour attachment inheritance or public component parameters; eight example archives; portable Windows offline evaluator; release-level Firefox/Windows evidence; undo/redo; capture gallery. No architecture amendment, second behaviour engine, public deployment or merge. The first increment is not the complete owner mission.

The authoring environment used the GitHub connector without a local checkout or Godot executable. Actual CI and runtime results must not be inferred from source changes.
