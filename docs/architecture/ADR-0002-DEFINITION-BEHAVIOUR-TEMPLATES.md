# ADR-0002 — Explicit Definition-owned Behaviour templates (proposed)

Status: Proposed / Experimental / Draft/HOLD. Not an accepted amendment or release decision.

## Context

Architecture v1 sections 3.4, 3.6, 4 and 5 require stable Definition/instance and Behaviour identity, one constrained IR, complete transactional validation, and fail-closed required-feature compatibility. SMX-051E's production DefinitionElementRecord contains authored state and ports only; the first instance retains its attached Rules but later instances cannot realize them. Browser-side inheritance or stuffing execution metadata into visual state would violate the single canonical authority.

## Proposed implementation extension

An element may carry explicit immutable BehaviourAttachmentRecord templates. Promotion selects actual existing Thing-owned attachments, preserving all first-instance IDs. Instantiation supplies exact fresh attachment allocations, creates independent concrete Thing-owned Behaviour attachments with the same immutable program revision/configuration, and validates the complete candidate. No runtime/private state is copied. Ordinary editor promotion admits only self-owned scalar colour/opacity Rules; movement, advanced reference-bearing actions and graph edges remain concrete-instance-only. Edits of a concrete attachment are instance-local; Definition-wide template replacement with existing instances must fail pending an explicit reconciliation contract.

The v1 physical record retains its historical encoding when templates are absent. When present, the root declares the new required feature definition-behaviour-templates-v1; unknown required features refuse in older readers. The companion visual-authoring-renaissance-v1 feature fences opacity, new interpolation/cycles and expanded visual Rules. Readers reject undeclared required semantics. The immutable revision catalog refuses conflicting programs bearing one revision identity.

## Alternatives rejected

DOM/component registry, hidden authored-state template DSL, hierarchy-owned behaviour, reusing concrete attachment IDs, broad cloning of foreign references, and silently changing the behaviour of already-materialized instances.

## Qualification required

Canonical identity allocation/rollback, historical encoding retention, exact recovery roundtrip, unsupported/undeclared feature refusal, independent concrete runtime state, edit isolation and real Godot projection of both instances; retain the complete existing canonical, serialization, package, collaboration, security, persistence and runtime gates. No source-level assertion substitutes for observed CI. No architecture admission until those gates pass.
