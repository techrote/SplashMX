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

Not implemented by this increment: authored text or rendered imported images; object duplication; easing/loop triggers; new Rules or event/command types; reusable Behaviour attachment inheritance or public component parameters; release-level Firefox/Windows evidence; undo/redo. Example and evaluator candidate source and evidence jobs follow below; generated archives, real captures and extracted startup remain unqualified until the exact-head jobs complete. No architecture amendment, second behaviour engine, public deployment or merge. The first increment is not the complete owner mission.

The authoring environment used the GitHub connector without a local checkout or Godot executable. Actual CI and runtime results must not be inferred from source changes.


## Example collection and evaluator candidate

Eight source-defined compositions are built by tools/build_renaissance_examples.py using only production authoring transactions, the existing visual Rule/Connection API, Timeline and Definition operations. Every example has its own ProjectId and independently validated recovery archive. No example-specific target script, parallel persistence format, audio, score, branching or physics claim.

| Example | Actual authored behaviour |
| --- | --- |
| Kinetic poster | Four staggered animated panels; gold control activates all colours |
| Orbit diagram | Piecewise keyframed path around a disc; colour activation |
| Kinetic sculpture | Three independently rotating beams with linked colour Rules |
| Chromatic triptych | Three animated accents and direct click Rules |
| Visual control board | Three lamps and two independent compatible controls |
| Reusable tile gallery | One Definition, three concrete instances, explicit per-instance Rules |
| Wave motion study | Six staggered vertical trajectories and fanout |
| Interactive target board | Click targets individually or activate all; no score engine |

The builder checks exact archive round trip, semantic dispatch, expected public colour state and Stop. The separate real-Godot campaign recovers every archive, presses Play, physically clicks the gold source in the exported Godot canvas, verifies named connection dispatch and Stop, and captures real editor/runtime PNGs. Evidence is only valid on a successful exact-source run.

The Windows candidate bundles the exact existing Godot Web export, repository source, generated example archives and runner-installed Python. The package is not an installer or production release. Extract, run Start-SplashMX.cmd, choose a blank project or example, then use the default browser on the printed loopback address. No network access is required at runtime. Each example has an independent local SQLite store and uses validated recovery for the first launch; subsequent launches preserve existing edits. The package build and extracted startup are separate from the actual Chromium/Godot example run. Windows Firefox rendering and clean-machine portability remain explicit owner qualification requirements. No public deployment.

Developer reproduction (from checkout with PYTHONPATH=src and the existing Godot Web export):
- python tools/build_renaissance_examples.py --output artifacts/renaissance-examples --source-sha <exact checked-out commit>
- python tools/launch_renaissance_evaluator.py --examples-root artifacts/renaissance-examples --godot-root build/web --example kinetic-poster
- node tests/production/renaissance_examples_godot_harness.mjs

CI generates the archives and ZIP rather than committing derived binary artefacts. The evaluator manifest records the checked-out source SHA and hashes for the exact exported Godot files and example manifest. Actual generated artifact availability must be checked in the Actions run. Windows extracted startup is not a real Firefox GPU witness.

## Continuation: richer authored animation and visual duplication

Ordinary opacity is a bounded numeric visual property (0 to 1; historical projects default to opaque). A zero-opacity Thing is not a pointer target during real Godot Play; its editor controls remain selectable. The Timeline now admits opacity, linear/ease-in/ease-out/smoothstep/hold interpolation, and 1–8 bounded cycles ending no later than tick 3600. Repeated tracks restart at intermediate cycle boundaries and hold their final value after the last cycle. Existing omitted metadata retains linear single-cycle meaning. Browser preview and the actual Godot target implement identical formulas. The SMX-051C campaign now requires a real Godot ease-in opacity witness at start/mid/end. Visual duplication creates fresh Thing and track identities, offsets geometry and position keys by 24 pixels, and deliberately does not copy Rules, Connections, hierarchy or Definition lineage. It is not reusable Behaviour inheritance. These changes remain pending exact-head qualification.

## Continuation: independent visual command Rules

Ordinary Clicked Rules now include Change colour, Set opacity (including zero-opacity hide), and Move to position. Each owns a separate canonical COMMAND/IN port and Behaviour attachment. Incoming named Connections resolve exactly their selected attachment, rather than re-dispatching all local click Rules; the existing common IR scheduler validates the whole fanout before enqueue. Physical local clicks still dispatch the Thing's own pointer event. Public visual overrides are reflected by the existing Godot adapter and take precedence over animated values for those properties until Stop. Authored data remains unchanged. The runtime and browser/target witnesses include exact command isolation, save/reload, stale repair and a physical opacity witness. No timer, keyboard, arbitrary code, alternate execution engine, or audio claim is made.

## Continuation: exact-source and extracted Windows Firefox qualification

The decisive SMX-038 workflow checks out the actual candidate head rather than a mutable or synthetic PR merge SHA. Examples and the evaluator manifest are bound to that checked-out commit. The Windows job now extracts the actual generated ZIP, verifies its source identity and Godot file hashes, launches its bundled Python, and executes the same eight physical input witnesses in pinned Firefox at a 1920×1080 browser viewport. The browser harness rejects non-loopback requests, compares actual dispatched colours to the example manifest, and performs two genuine Play/Stop cycles per example. The authored coordinates used for physical clicks follow the existing SMX-051F input witness, without an unjustified CSS viewport rescaling. The independent extracted startup gate remains. These jobs do not establish owner-GPU hardware or clean-machine support until exercised and reviewed; their results are not yet available.

## Continuation: explicit reusable Behaviour templates and required feature fencing

Definition elements now optionally retain explicit canonical Behaviour attachment templates. Ordinary promotion captures only self-contained click colour and opacity Rules with one bounded scalar write. No program, host authority, foreign Thing reference, movement target, or graph edge is silently cloned. Instantiation requires an exact per-element allocation of fresh concrete BehaviourAttachmentIds and copies the immutable program revision/configuration through the canonical InstantiateDefinition operation. The first instance is unchanged. Concrete Rule edits replace that attachment's program revision; future instances use the original template. Definition-wide template replacement with existing instances is refused until an explicit reconciliation policy exists. The modular tile example now exercises actual inherited local Rules and independent instance colour edits.

The optional canonical field is encoded only when nonempty. A project requiring template semantics declares definition-behaviour-templates-v1. Opacity/easing/cycles/expanded visual Rules require visual-authoring-renaissance-v1. Older records without these new semantics retain their original base feature declarations and encoding; older readers reject the new required features rather than silently discarding them. The proposed semantic implementation decision is recorded in docs/architecture/ADR-0002-DEFINITION-BEHAVIOUR-TEMPLATES.md. The frozen Architecture v1 invariants and constrained IR remain unchanged; this is a Draft/HOLD extension, not an accepted ADR or an admission claim.


## Continuation: text, RGB animation and retained validation repair

Text Things have bounded single-line canonical content and whole-number font size 8–96. Stage uses literal text content, and the generic Godot target materializes a target-private Label, not executable markup. Colour tracks hold validated six-digit RGB strings; preview and Godot interpolate each channel with the same half-up integer rounding and existing easing/cycle rules. New semantics are fenced by the required visual-authoring feature. The existing SMX-051C real-Godot campaign now exercises text and exact RGB midpoint alongside fractional opacity. The retained SMX-032 validator is reconciled with the ordinary bounded visual Timeline actions while explicitly verifying the legacy bridge action remains present; no fixture or adversarial test is removed. Fractional inputs use step=any. CI runs 47434883507 and 47434883296 on superseded head 5781e741 failed at the stale action-name assertion; this source correction is not a PASS until exact-head CI observes it.


## Continuation: deterministic independent command ordering

SMX-038 run 47436829732 on superseded head d3858d9d failed the new multi-Rule test because the existing execution core correctly requires explicit semantic attachment order. Browser Play now supplies colour, opacity, position order only when every attachment is a unique known ordinary click Rule with its exact disjoint set_public write fields. Reverse-authoring-order/save/reload witness checks this semantic order, exact command isolation and local click fanout. Mixed/advanced unordered combinations still fail closed through the existing execution gate. No scheduler safety check is removed or bypassed. Exact-head confirmation remains required.
