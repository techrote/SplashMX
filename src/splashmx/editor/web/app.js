import { applyTranslations, t, setLocale, currentLocale } from "./i18n.js";
let state = null;
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const status = $("#status");
function say(message, isError = false) { status.textContent = message; status.dataset.error = isError ? "true" : "false"; }
async function readJson(response) { const payload = await response.json(); if (!response.ok || !payload.ok) { const error = payload.error || {}; if (payload.state) { state = payload.state; render(); } const failure = new Error(error.message || "That change could not be applied."); failure.code = error.code || "browser.action_failed"; throw failure; } return payload; }
async function refresh() { const payload = await readJson(await fetch("/api/state", { cache: "no-store" })); state = payload.state; render(); }
async function act(action, data = {}, success = "Change applied.") { try { const payload = await readJson(await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, data }) })); state = payload.state; render(); say(success); return payload; } catch (error) { say(error.message, true); throw error; } }
function selectedIds() { return state ? state.editor.selection : []; }
function selectedOne() { const selected = selectedIds(); if (selected.length !== 1) throw new Error("Select exactly one Thing for this action."); return selected[0]; }

const VISUAL_DEFAULTS = { x: 64, y: 64, width: 160, height: 100, rotation: 0, layer: 0, opacity: 1, shape: "rectangle", fill: "#5b7cfa" };
let stageZoom = 1;
const DEFAULT_RULE_FILL = "#ff5a5f";
const TIMELINE_LABELS = {
  "visual.x": "Horizontal position",
  "visual.y": "Vertical position",
  "visual.rotation": "Rotation",
  "visual.width": "Width",
  "visual.height": "Height",
  "visual.opacity": "Opacity",
  "visual.fill": "Colour",
};
let timelinePreviewTick = null;
let timelinePreviewFrame = null;
const TIMELINE_PREVIEW_MS = 1200;

function thingById(thingId) { return state?.canonical.things.find((thing) => thing.thing_id === thingId) || null; }
function connectionProjection() {
  return state?.authoring?.connections || { sources: [], targets: [], connections: [] };
}
function visualFor(thing, index = 0) {
  const fallback = { ...VISUAL_DEFAULTS, x: 64 + (index % 4) * 190, y: 64 + Math.floor(index / 4) * 130 };
  return { ...fallback, ...(thing?.authored_state?.visual || {}) };
}
function directChildrenOf(thingId) {
  return (state?.canonical?.things || []).filter((thing) => thing.parent_thing_id === thingId);
}
function isGroupId(thingId) { return directChildrenOf(thingId).length > 0; }
function descendantThings(rootId) {
  const result = [];
  const pending = [...directChildrenOf(rootId)];
  const seen = new Set();
  while (pending.length) {
    const current = pending.pop();
    if (!current || seen.has(current.thing_id)) continue;
    seen.add(current.thing_id);
    result.push(current);
    pending.push(...directChildrenOf(current.thing_id));
  }
  return result;
}
function definitionForRoot(rootId) {
  return (state?.canonical?.definitions || []).find((row) => row.root_thing_id === rootId) || null;
}
function libraryEntries() {
  const entries = new Map();
  for (const row of state?.canonical?.definitions || []) {
    let entry = entries.get(row.definition_id);
    if (!entry) {
      const firstRoot = thingById(row.root_thing_id);
      entry = {
        definition_id: row.definition_id,
        label: firstRoot?.label || "Reusable group",
        element_count: Number(row.element_count || 0),
        root_ids: [],
      };
      entries.set(row.definition_id, entry);
    }
    entry.root_ids.push(row.root_thing_id);
  }
  for (const entry of entries.values()) entry.root_ids.sort();
  return Array.from(entries.values());
}
function groupBounds(rootId) {
  const visible = descendantThings(rootId).filter((thing) => thing?.authored_state?.visual);
  if (!visible.length) return null;
  const rows = visible.map((thing) => visualFor(thing, Math.max(0, state.canonical.things.findIndex((row) => row.thing_id === thing.thing_id))));
  return {
    left: Math.min(...rows.map((visual) => Number(visual.x))),
    top: Math.min(...rows.map((visual) => Number(visual.y))),
    right: Math.max(...rows.map((visual) => Number(visual.x) + Number(visual.width))),
    bottom: Math.max(...rows.map((visual) => Number(visual.y) + Number(visual.height))),
  };
}
let visualCommitQueue = Promise.resolve();
function commitVisual(thingId, patch, success = "Visual properties updated.") {
  const applyLatest = async () => {
    const thing = thingById(thingId);
    if (!thing) throw new Error("That Thing is no longer available.");
    const index = state.canonical.things.findIndex((row) => row.thing_id === thingId);
    const visual = { ...visualFor(thing, Math.max(0, index)), ...patch };
    return act("updateVisual", { thing_id: thingId, visual }, success);
  };
  const pending = visualCommitQueue.then(applyLatest, applyLatest);
  visualCommitQueue = pending.catch(() => undefined);
  return pending;
}

function timelineTracksFor(thing) {
  const rows = thing?.authored_state?.timeline_tracks;
  return Array.isArray(rows) ? rows : [];
}
function rulesFor(thing) {
  const rows = Array.isArray(thing?.behaviours) ? thing.behaviours : [];
  return rows.filter((row) => row?.authored_config?.projection === "Rule");
}
function beginnerRuleFill(rule) {
  const actions = Array.isArray(rule?.authored_config?.actions) ? rule.authored_config.actions : [];
  const action = actions.find((row) => row?.action === "set_public" && row?.key === "visual.fill");
  const fill = action?.value;
  return typeof fill === "string" && /^#[0-9a-fA-F]{6}$/.test(fill) ? fill.toLowerCase() : DEFAULT_RULE_FILL;
}
function timelineValueAt(track, tick) {
  const colour = track.property === "visual.fill";
  const validValue = value => colour ? typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) : Number.isFinite(Number(value));
  const keyframes = Array.isArray(track?.keyframes)
    ? track.keyframes.filter((row) => Number.isFinite(Number(row.tick)) && validValue(row.value)).map((row) => ({ tick: Number(row.tick), value: colour ? row.value.toLowerCase() : Number(row.value) })).sort((a, b) => a.tick - b.tick)
    : [];
  if (!keyframes.length) return null;
  const first = keyframes[0].tick, last = keyframes.at(-1).tick;
  const cycles = Number(track.cycles || 1), span = last - first;
  if (cycles > 1 && span > 0 && tick > first) {
    tick = tick >= first + span * cycles ? last : first + ((tick - first) % span);
  }
  if (tick <= keyframes[0].tick) return keyframes[0].value;
  if (tick >= keyframes[keyframes.length - 1].tick) return keyframes[keyframes.length - 1].value;
  for (let index = 1; index < keyframes.length; index += 1) {
    const right = keyframes[index];
    const left = keyframes[index - 1];
    if (tick <= right.tick) {
      if (right.tick === left.tick) return right.value;
      let ratio = (tick - left.tick) / (right.tick - left.tick);
      if (track.easing === "ease-in") ratio *= ratio;
      else if (track.easing === "ease-out") ratio = 1 - (1 - ratio) ** 2;
      else if (track.easing === "smoothstep") ratio = ratio * ratio * (3 - 2 * ratio);
      else if (track.easing === "hold") ratio = ratio < 1 ? 0 : 1;
      if (colour) return "#" + [1,3,5].map(offset => {
        const a = parseInt(left.value.slice(offset,offset+2),16), b = parseInt(right.value.slice(offset,offset+2),16);
        return Math.floor(a + (b-a)*ratio + 0.5).toString(16).padStart(2,"0");
      }).join("");
      return left.value + (right.value - left.value) * ratio;
    }
  }
  return keyframes[keyframes.length - 1].value;
}
function displayVisualFor(thing, index = 0) {
  const visual = { ...visualFor(thing, index) };
  if (timelinePreviewTick === null) return visual;
  for (const track of timelineTracksFor(thing)) {
    const property = String(track.property || "");
    if (!property.startsWith("visual.")) continue;
    const key = property.slice("visual.".length);
    if (!(key in visual) || (key !== "fill" && typeof visual[key] !== "number")) continue;
    const value = timelineValueAt(track, timelinePreviewTick);
    if (value !== null) visual[key] = value;
  }
  return visual;
}
function timelineMaxTick() {
  let maximum = 60;
  for (const thing of state?.canonical?.things || []) {
    for (const track of timelineTracksFor(thing)) {
      const ticks = (track.keyframes || []).map(frame => Number(frame.tick)).filter(Number.isFinite);
      if (ticks.length) {
        const first = Math.min(...ticks), last = Math.max(...ticks);
        maximum = Math.max(maximum, first + (last - first) * Number(track.cycles || 1));
      }
    }
  }
  return maximum;
}
function cancelTimelinePreview({ restore = true } = {}) {
  if (timelinePreviewFrame !== null) cancelAnimationFrame(timelinePreviewFrame);
  timelinePreviewFrame = null;
  if (restore) timelinePreviewTick = null;
}
function applyTimelinePlayhead(tick) {
  timelinePreviewTick = Number(tick);
  renderStage();
  const scrubber = $("#timeline-scrubber");
  const output = $("#timeline-tick");
  if (scrubber) scrubber.value = String(Math.round(timelinePreviewTick));
  if (output) output.textContent = `Tick ${Math.round(timelinePreviewTick)}`;
}
function startTimelinePreview() {
  cancelTimelinePreview({ restore: false });
  const maximum = timelineMaxTick();
  const started = performance.now();
  const frame = (now) => {
    const progress = Math.min(1, (now - started) / TIMELINE_PREVIEW_MS);
    applyTimelinePlayhead(maximum * progress);
    if (progress < 1) {
      timelinePreviewFrame = requestAnimationFrame(frame);
      return;
    }
    timelinePreviewFrame = null;
    timelinePreviewTick = null;
    renderStage();
    $("#timeline-scrubber").value = "0";
    $("#timeline-tick").textContent = "Base";
    say("Timeline preview finished. Back to authored state.");
  };
  timelinePreviewFrame = requestAnimationFrame(frame);
  say("Previewing authored Timeline keyframes.");
}

function renderStage() {
  const stage = $("#stage");
  stage.replaceChildren();
  const canvas = document.createElement("div");
  canvas.className = "stage-canvas";
  canvas.dataset.testid = "stage-canvas";
  canvas.style.zoom = String(stageZoom);
  stage.append(canvas);
  const selected = new Set(selectedIds());

  function installMove(node, thing, visual) {
    node.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("input, .resize-handle")) return;
      event.preventDefault();
      const pointerId = event.pointerId;
      const startX = event.clientX;
      const startY = event.clientY;
      const originalX = Number(visual.x);
      const originalY = Number(visual.y);
      let nextX = originalX;
      let nextY = originalY;
      node.setPointerCapture(pointerId);
      const move = (moveEvent) => {
        if (moveEvent.pointerId !== pointerId) return;
        nextX = Math.round(originalX + (moveEvent.clientX - startX) / stageZoom);
        nextY = Math.round(originalY + (moveEvent.clientY - startY) / stageZoom);
        node.style.left = `${nextX}px`;
        node.style.top = `${nextY}px`;
      };
      const finish = async (upEvent) => {
        if (upEvent.pointerId !== pointerId) return;
        node.removeEventListener("pointermove", move);
        node.removeEventListener("pointerup", finish);
        node.removeEventListener("pointercancel", finish);
        if (node.hasPointerCapture(pointerId)) node.releasePointerCapture(pointerId);
        try { await commitVisual(thing.thing_id, { x: nextX, y: nextY }, `Moved ${thing.label}.`); }
        catch (error) { render(); say(error.message, true); }
      };
      node.addEventListener("pointermove", move);
      node.addEventListener("pointerup", finish);
      node.addEventListener("pointercancel", finish);
    });
  }

  function installResize(handle, node, thing, visual) {
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      const pointerId = event.pointerId;
      const startX = event.clientX;
      const startY = event.clientY;
      const originalWidth = Number(visual.width);
      const originalHeight = Number(visual.height);
      let width = originalWidth;
      let height = originalHeight;
      handle.setPointerCapture(pointerId);
      const move = (moveEvent) => {
        if (moveEvent.pointerId !== pointerId) return;
        width = Math.max(12, Math.round(originalWidth + (moveEvent.clientX - startX) / stageZoom));
        height = Math.max(12, Math.round(originalHeight + (moveEvent.clientY - startY) / stageZoom));
        node.style.width = `${width}px`;
        node.style.height = `${height}px`;
      };
      const finish = async (upEvent) => {
        if (upEvent.pointerId !== pointerId) return;
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", finish);
        handle.removeEventListener("pointercancel", finish);
        if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
        try { await commitVisual(thing.thing_id, { width, height }, `Resized ${thing.label}.`); }
        catch (error) { render(); say(error.message, true); }
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", finish);
      handle.addEventListener("pointercancel", finish);
    });
  }

  state.canonical.things.forEach((thing, index) => {
    if (isGroupId(thing.thing_id)) return;
    const visual = displayVisualFor(thing, index);
    const node = document.createElement("div");
    node.className = "visual-thing" + (selected.has(thing.thing_id) ? " is-selected" : "");
    node.dataset.thingId = thing.thing_id;
    node.dataset.shape = visual.shape;
    node.dataset.testid = `stage-thing-${thing.thing_id}`;
    node.tabIndex = 0;
    node.setAttribute("role", "button");
    node.setAttribute("aria-pressed", selected.has(thing.thing_id) ? "true" : "false");
    const thingRules = rulesFor(thing);
    node.setAttribute("aria-label", `${thing.label}. Position ${Math.round(visual.x)}, ${Math.round(visual.y)}. Size ${Math.round(visual.width)} by ${Math.round(visual.height)}.${thingRules.length ? " Has Rule." : ""}`);
    node.style.left = `${visual.x}px`;
    node.style.top = `${visual.y}px`;
    node.style.width = `${visual.width}px`;
    node.style.height = `${visual.height}px`;
    const rgb = /^#[0-9a-f]{6}$/i.test(visual.fill) ? visual.fill : "#5b7cfa";
    node.style.background = `rgba(${parseInt(rgb.slice(1,3),16)}, ${parseInt(rgb.slice(3,5),16)}, ${parseInt(rgb.slice(5,7),16)}, ${visual.opacity})`;
    node.style.zIndex = String(10000 + Number(visual.layer || 0));
    node.style.transform = `rotate(${visual.rotation}deg)`;

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "thing-select";
    checkbox.checked = selected.has(thing.thing_id);
    checkbox.dataset.testid = `select-${thing.thing_id}`;
    checkbox.setAttribute("aria-label", `Select ${thing.label}`);
    checkbox.addEventListener("change", async () => {
      const next = new Set(selectedIds());
      checkbox.checked ? next.add(thing.thing_id) : next.delete(thing.thing_id);
      await act("select", { thing_ids: Array.from(next) }, "Selection updated.");
    });

    const label = document.createElement("span");
    label.className = "visual-label";
    label.textContent = visual.shape === "text" ? (visual.text ?? "Text") : thing.label;
    if (visual.shape === "text") {
      node.style.background = "transparent";
      label.style.background = "transparent";
      label.style.padding = "0";
      label.style.color = `rgba(${parseInt(rgb.slice(1,3),16)}, ${parseInt(rgb.slice(3,5),16)}, ${parseInt(rgb.slice(5,7),16)}, ${visual.opacity})`;
      label.style.fontSize = `${visual.font_size || 24}px`;
      label.style.maxWidth = "100%";
    }

    const resize = document.createElement("span");
    resize.className = "resize-handle";
    resize.dataset.testid = `resize-${thing.thing_id}`;
    resize.setAttribute("role", "presentation");

    node.append(checkbox, label);
    if (thingRules.length) {
      const badge = document.createElement("span");
      badge.className = "rule-badge";
      badge.dataset.testid = `rule-badge-${thing.thing_id}`;
      badge.textContent = "Rule";
      node.append(badge);
    }
    node.append(resize);
    node.addEventListener("click", async (event) => {
      if (event.target.closest("input, .resize-handle")) return;
      await act("select", { thing_ids: [thing.thing_id] }, `Selected ${thing.label}.`);
    });
    node.addEventListener("keydown", async (event) => {
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Enter", " "].includes(event.key)) return;
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        await act("select", { thing_ids: [thing.thing_id] }, `Selected ${thing.label}.`);
        return;
      }
      event.preventDefault();
      const delta = event.altKey ? 1 : 5;
      const patch = {};
      if (event.shiftKey) {
        if (event.key === "ArrowLeft") patch.width = Math.max(12, Number(visual.width) - delta);
        if (event.key === "ArrowRight") patch.width = Number(visual.width) + delta;
        if (event.key === "ArrowUp") patch.height = Math.max(12, Number(visual.height) - delta);
        if (event.key === "ArrowDown") patch.height = Number(visual.height) + delta;
      } else {
        if (event.key === "ArrowLeft") patch.x = Number(visual.x) - delta;
        if (event.key === "ArrowRight") patch.x = Number(visual.x) + delta;
        if (event.key === "ArrowUp") patch.y = Number(visual.y) - delta;
        if (event.key === "ArrowDown") patch.y = Number(visual.y) + delta;
      }
      await commitVisual(thing.thing_id, patch, event.shiftKey ? `Resized ${thing.label}.` : `Moved ${thing.label}.`);
      if (!selectedIds().includes(thing.thing_id)) await act("select", { thing_ids: [thing.thing_id] }, `Selected ${thing.label}.`);
      document.querySelector(`[data-testid="stage-thing-${thing.thing_id}"]`)?.focus();
    });
    installMove(node, thing, visual);
    installResize(resize, node, thing, visual);
    canvas.append(node);
  });

  renderGroupOverlays(canvas, selected);

  if (!state.canonical.things.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Your Stage is empty. Name a Thing and add it to start creating.";
    canvas.append(empty);
  }
}

function renderGroupOverlays(stage, selected) {
  for (const group of state.canonical.things.filter((thing) => isGroupId(thing.thing_id))) {
    const bounds = groupBounds(group.thing_id);
    if (!bounds) continue;
    const padding = 10;
    const outline = document.createElement("div");
    outline.className = "group-outline" + (selected.has(group.thing_id) ? " is-selected" : "");
    outline.dataset.testid = `group-outline-${group.thing_id}`;
    outline.style.left = `${bounds.left - padding}px`;
    outline.style.top = `${bounds.top - padding}px`;
    outline.style.width = `${Math.max(24, bounds.right - bounds.left + padding * 2)}px`;
    outline.style.height = `${Math.max(24, bounds.bottom - bounds.top + padding * 2)}px`;

    const caption = document.createElement("div");
    caption.className = "group-caption";
    caption.dataset.testid = `group-caption-${group.thing_id}`;
    caption.tabIndex = 0;
    caption.setAttribute("role", "button");
    caption.setAttribute("aria-keyshortcuts", "ArrowLeft ArrowRight ArrowUp ArrowDown");
    const definition = definitionForRoot(group.thing_id);
    let captionText = group.label;
    if (definition) {
      const peers = (state.canonical.definitions || [])
        .filter((row) => row.definition_id === definition.definition_id)
        .map((row) => row.root_thing_id)
        .sort();
      captionText += ` · instance ${peers.indexOf(group.thing_id) + 1}`;
      outline.dataset.reusable = "true";
    }
    caption.textContent = captionText;
    caption.setAttribute("aria-label", definition
      ? `${group.label}, reusable instance. Drag or use arrow keys to move the group.`
      : `${group.label}. Drag or use arrow keys to move the group.`);

    let dragged = false;
    caption.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const pointerId = event.pointerId;
      const startX = event.clientX;
      const startY = event.clientY;
      const originalLeft = bounds.left - padding;
      const originalTop = bounds.top - padding;
      let dx = 0;
      let dy = 0;
      dragged = false;
      caption.setPointerCapture(pointerId);
      const move = (moveEvent) => {
        if (moveEvent.pointerId !== pointerId) return;
        dx = Math.round(moveEvent.clientX - startX);
        dy = Math.round(moveEvent.clientY - startY);
        dragged = dragged || dx !== 0 || dy !== 0;
        outline.style.left = `${originalLeft + dx}px`;
        outline.style.top = `${originalTop + dy}px`;
      };
      const finish = async (upEvent) => {
        if (upEvent.pointerId !== pointerId) return;
        caption.removeEventListener("pointermove", move);
        caption.removeEventListener("pointerup", finish);
        caption.removeEventListener("pointercancel", finish);
        if (caption.hasPointerCapture(pointerId)) caption.releasePointerCapture(pointerId);
        try {
          if (dx || dy) await act("moveGroup", { root_id: group.thing_id, dx, dy }, `Moved ${group.label} as a group.`);
          else await act("select", { thing_ids: [group.thing_id] }, `Selected ${group.label}.`);
        } catch (error) {
          render();
          say(error.message, true);
        }
      };
      caption.addEventListener("pointermove", move);
      caption.addEventListener("pointerup", finish);
      caption.addEventListener("pointercancel", finish);
    });
    caption.addEventListener("click", async () => {
      if (dragged) { dragged = false; return; }
      if (!selectedIds().includes(group.thing_id)) await act("select", { thing_ids: [group.thing_id] }, `Selected ${group.label}.`);
    });
    caption.addEventListener("keydown", async (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        await act("select", { thing_ids: [group.thing_id] }, `Selected ${group.label}.`);
        return;
      }
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const delta = event.altKey ? 1 : 5;
      const dx = event.key === "ArrowLeft" ? -delta : event.key === "ArrowRight" ? delta : 0;
      const dy = event.key === "ArrowUp" ? -delta : event.key === "ArrowDown" ? delta : 0;
      await act("moveGroup", { root_id: group.thing_id, dx, dy }, `Moved ${group.label} as a group.`);
      document.querySelector(`[data-testid="group-caption-${group.thing_id}"]`)?.focus();
    });

    if (definition) {
      const badge = document.createElement("span");
      badge.className = "instance-badge";
      badge.textContent = "Reusable";
      caption.append(badge);
    }
    outline.append(caption);
    stage.append(outline);
  }
}

function renderProperties() {
  const form = $("#visual-properties");
  const empty = $("#properties-empty");
  if (selectedIds().length !== 1) {
    form.hidden = true;
    empty.hidden = false;
    empty.textContent = selectedIds().length ? "Select exactly one Thing to edit its visual properties." : "Select one visual Thing on the Stage.";
    return;
  }
  const thing = thingById(selectedIds()[0]);
  if (!thing) { form.hidden = true; empty.hidden = false; return; }
  if (isGroupId(thing.thing_id)) {
    form.hidden = true;
    empty.hidden = false;
    empty.textContent = definitionForRoot(thing.thing_id)
      ? "This is a reusable instance. Move it on the Stage, or edit its concrete Things individually."
      : "Move this group on the Stage, or select a contained Thing to edit its visual properties.";
    return;
  }
  const index = state.canonical.things.findIndex((row) => row.thing_id === thing.thing_id);
  const visual = visualFor(thing, Math.max(0, index));
  form.hidden = false;
  empty.hidden = true;
  $("#properties-selection").textContent = thing.label;
  for (const key of ["x", "y", "width", "height", "rotation", "layer", "opacity", "shape", "fill"]) form.elements[key].value = visual[key];
  form.elements.text.value = visual.text ?? thing.label;
  form.elements.font_size.value = String(visual.font_size ?? 24);
}

function renderLibrary() {
  const root = $("#library-list");
  const empty = $("#library-empty");
  root.replaceChildren();
  const entries = libraryEntries();
  empty.hidden = entries.length > 0;
  for (const entry of entries) {
    const card = document.createElement("article");
    card.className = "library-card";
    card.dataset.testid = "library-item";

    const preview = document.createElement("div");
    preview.className = "library-preview";
    preview.setAttribute("aria-hidden", "true");
    const firstRoot = entry.root_ids[0];
    const fills = descendantThings(firstRoot)
      .map((thing) => thing?.authored_state?.visual?.fill)
      .filter((fill) => typeof fill === "string")
      .slice(0, 4);
    for (const fill of fills.length ? fills : ["#5b7cfa"]) {
      const swatch = document.createElement("span");
      swatch.style.background = fill;
      preview.append(swatch);
    }

    const copy = document.createElement("div");
    copy.className = "library-copy";
    const title = document.createElement("strong");
    title.textContent = entry.label;
    const detail = document.createElement("span");
    detail.className = "muted";
    const visibleCount = descendantThings(firstRoot).filter((thing) => thing?.authored_state?.visual).length;
    detail.textContent = `${visibleCount || Math.max(1, entry.element_count - 1)} visible Thing${visibleCount === 1 ? "" : "s"} · ${entry.root_ids.length} instance${entry.root_ids.length === 1 ? "" : "s"}`;
    copy.append(title, detail);

    const add = document.createElement("button");
    add.type = "button";
    add.dataset.testid = "library-add-instance";
    add.textContent = "Add instance";
    add.setAttribute("aria-label", `Add another ${entry.label} instance to the Stage`);
    add.addEventListener("click", async () => {
      await act("instantiateReusable", { definition_id: entry.definition_id }, `Added another ${entry.label} instance to the Stage.`);
    });

    card.append(preview, copy, add);
    root.append(card);
  }
}

const RULE_ACTIONS = {
  "visual-fill": {action: "change_colour", label: "change its colour"},
  "visual-opacity": {action: "set_opacity", label: "set its opacity"},
  "visual-position": {action: "move_to", label: "move to position"},
};
function syncRuleFields() {
  const form = $("#rule-form"), action = form.elements.action.value;
  for (const [id, field, show] of [
    ["rule-colour-field", "fill", action === "change_colour"],
    ["rule-opacity-field", "opacity", action === "set_opacity"],
    ["rule-x-field", "x", action === "move_to"], ["rule-y-field", "y", action === "move_to"],
  ]) {
    $("#" + id).hidden = !show;
    form.elements[field].disabled = !show;
  }
}
function ruleValue(rule, name, fallback) {
  const rows = Array.isArray(rule.authored_config?.actions) ? rule.authored_config.actions : [];
  return rows.find(row => row.action === "set_public" && row.key === "visual." + name)?.value ?? fallback;
}
function renderRules() {
  const form = $("#rule-form");
  const fields = $("#rule-fields");
  const empty = $("#rules-empty");
  const list = $("#rules-list");
  list.replaceChildren();

  if (selectedIds().length !== 1) {
    form.hidden = true;
    fields.disabled = true;
    form.elements.attachment_id.value = "";
    empty.hidden = false;
    empty.textContent = selectedIds().length ? "Select exactly one Thing to edit its Rules." : "Select one visual Thing to add or edit a Rule.";
    return;
  }

  const thing = thingById(selectedIds()[0]);
  if (!thing) {
    form.hidden = true;
    fields.disabled = true;
    empty.hidden = false;
    return;
  }

  const rules = rulesFor(thing);
  const editingId = String(form.elements.attachment_id.value || "");
  if (editingId && !rules.some((row) => row.attachment_id === editingId)) {
    form.elements.attachment_id.value = "";
  }
  form.hidden = false;
  fields.disabled = false;
  empty.hidden = true;
  $("#rules-selection").textContent = thing.label;

  if (!form.contains(document.activeElement) && !form.elements.attachment_id.value) {
    form.elements.event.value = "pointer_click";
    form.elements.action.value = "change_colour";
    form.elements.fill.value = DEFAULT_RULE_FILL;
  }

  syncRuleFields();
  if (!rules.length) {
    const message = document.createElement("p");
    message.className = "muted";
    message.textContent = `${thing.label} has no Rules yet.`;
    list.append(message);
    return;
  }

  for (const rule of rules) {
    const card = document.createElement("article");
    card.className = "rule-card";
    card.dataset.testid = "rule-card";
    const text = document.createElement("div");
    const title = document.createElement("strong");
    const spec = RULE_ACTIONS[rule.authored_config?.author_kind];
    const supported = Boolean(spec && rule.authored_config?.event === "pointer_click");
    const fill = beginnerRuleFill(rule);
    title.textContent = supported ? "When this Thing is clicked → " + spec.label : "Advanced Rule";
    const detail = document.createElement("span");
    detail.className = "rule-detail";
    detail.textContent = !supported ? "Open Inspect for advanced details." : spec.action === "change_colour" ? fill :
      spec.action === "set_opacity" ? String(ruleValue(rule, "opacity", 1)) :
      "X " + ruleValue(rule, "x", 0) + " · Y " + ruleValue(rule, "y", 0);
    text.append(title, detail);

    const controls = document.createElement("div");
    controls.className = "toolbar";
    const edit = document.createElement("button");
    edit.type = "button";
    edit.dataset.testid = `edit-rule-${rule.attachment_id}`;
    edit.textContent = "Edit";
    edit.disabled = !supported;
    edit.addEventListener("click", () => {
      form.elements.attachment_id.value = rule.attachment_id;
      form.elements.event.value = "pointer_click";
      form.elements.action.value = spec.action;
      form.elements.fill.value = fill;
      form.elements.opacity.value = String(ruleValue(rule, "opacity", 1));
      form.elements.x.value = String(ruleValue(rule, "x", 0));
      form.elements.y.value = String(ruleValue(rule, "y", 0));
      syncRuleFields();
      form.elements[spec.action === "change_colour" ? "fill" : spec.action === "set_opacity" ? "opacity" : "x"].focus();
      say("Editing Rule.");
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.dataset.testid = `delete-rule-${rule.attachment_id}`;
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      await act("removeRule", { thing_id: thing.thing_id, attachment_id: rule.attachment_id }, "Rule deleted.");
    });
    controls.append(edit, remove);
    card.append(text, controls);
    list.append(card);
  }
}

function visualKeyframeEditor(thing, track) {
  const details = document.createElement("details");
  details.className = "timeline-keyframe-editor";
  const summary = document.createElement("summary");
  summary.textContent = "Edit keyframes";
  summary.dataset.testid = "edit-keyframes";
  details.append(summary);
  const form = document.createElement("form");
  form.className = "stack-form";
  const rows = document.createElement("div");
  rows.className = "timeline-keyframe-rows";
  function button(label, testid) {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = label;
    element.dataset.testid = testid;
    return element;
  }
  const add = button("Add keyframe", "add-keyframe");
  const save = button("Save keyframes", "save-keyframes");
  save.type = "submit";
  const remove = button("Remove track", "remove-timeline-track");
  const easingLabel = document.createElement("label");
  easingLabel.textContent = "Interpolation";
  const easing = document.createElement("select");
  easing.name = "easing";
  for (const [value,label] of [["linear","Linear"],["ease-in","Ease in"],["ease-out","Ease out"],["smoothstep","Ease in/out"],["hold","Hold / step"]]) {
    const option = document.createElement("option"); option.value = value; option.textContent = label; easing.append(option);
  }
  easing.value = track.easing || "linear";
  easingLabel.append(easing);
  const cyclesLabel = document.createElement("label");
  cyclesLabel.textContent = "Cycles";
  const cycles = document.createElement("input");
  cycles.type = "number"; cycles.name = "cycles"; cycles.min = "1"; cycles.max = "8"; cycles.step = "1"; cycles.required = true;
  cycles.value = String(track.cycles || 1);
  cyclesLabel.append(cycles);
  function updateButtons() {
    add.disabled = rows.children.length >= 64;
    for (const control of rows.querySelectorAll('button[data-testid="remove-keyframe"]')) {
      control.disabled = rows.children.length <= 2;
    }
  }
  function appendFrame(frame) {
    const row = document.createElement("div");
    row.className = "timeline-keyframe-row";
    const tickLabel = document.createElement("label");
    tickLabel.textContent = "Tick";
    const tick = document.createElement("input");
    tick.name = "tick"; tick.type = "number"; tick.min = "0"; tick.max = "3600";
    tick.step = "1"; tick.required = true; tick.value = String(frame.tick);
    tickLabel.append(tick);
    const valueLabel = document.createElement("label");
    valueLabel.textContent = "Value";
    const value = document.createElement("input");
    value.name = "value"; value.type = track.property === "visual.fill" ? "color" : "number"; value.step = "any";
    value.required = true; value.value = String(frame.value);
    valueLabel.append(value);
    const erase = button("Remove keyframe", "remove-keyframe");
    erase.addEventListener("click", () => { row.remove(); updateButtons(); });
    row.append(tickLabel, valueLabel, erase);
    rows.append(row);
    updateButtons();
  }
  function readFrames() {
    return Array.from(rows.children, (row) => ({
      tick: row.querySelector('[name="tick"]').valueAsNumber,
      value: track.property === "visual.fill" ? row.querySelector('[name="value"]').value : row.querySelector('[name="value"]').valueAsNumber,
    }));
  }
  for (const frame of track.keyframes) appendFrame(frame);
  add.addEventListener("click", () => {
    const frames = readFrames().sort((a, b) => a.tick - b.tick);
    if (frames.some((frame) => !Number.isFinite(frame.tick) || (track.property !== "visual.fill" && !Number.isFinite(frame.value)))) {
      return say("Complete the existing keyframes before adding another.", true);
    }
    const last = frames.at(-1);
    let nextTick = Math.min(3600, last.tick + 30);
    if (nextTick === last.tick) {
      const used = new Set(frames.map((frame) => frame.tick));
      nextTick = Array.from({ length: 3601 }, (_, i) => i).find((tick) => !used.has(tick));
    }
    appendFrame({ tick: nextTick, value: last.value });
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    try {
      cancelTimelinePreview();
      await act("updateVisualTimeline", { thing_id: thing.thing_id, track_id: track.track_id,
        keyframes: readFrames().sort((a, b) => a.tick - b.tick), easing: easing.value, cycles: cycles.valueAsNumber }, "Animation keyframes saved.");
    } catch (error) { say(error.message, true); }
  });
  remove.addEventListener("click", async () => {
    try {
      cancelTimelinePreview();
      await act("removeVisualTimeline", { thing_id: thing.thing_id, track_id: track.track_id }, "Animation track removed.");
    } catch (error) { say(error.message, true); }
  });
  const toolbar = document.createElement("div");
  toolbar.className = "toolbar";
  toolbar.append(add, save, remove);
  form.append(rows, easingLabel, cyclesLabel, toolbar);
  details.append(form);
  return details;
}

function renderTimeline() {
  const tracksRoot = $("#timeline-tracks");
  const fields = $("#timeline-fields");
  const scrubber = $("#timeline-scrubber");
  const output = $("#timeline-tick");
  const maximum = timelineMaxTick();
  scrubber.max = String(maximum);
  if (timelinePreviewTick === null) {
    scrubber.value = "0";
    output.textContent = "Base";
  } else {
    const clamped = Math.max(0, Math.min(maximum, timelinePreviewTick));
    timelinePreviewTick = clamped;
    scrubber.value = String(Math.round(clamped));
    output.textContent = `Tick ${Math.round(clamped)}`;
  }

  tracksRoot.replaceChildren();
  fields.disabled = selectedIds().length !== 1;
  if (selectedIds().length !== 1) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = selectedIds().length ? "Select exactly one Thing to author an animation." : "Select a Thing to author an animation.";
    tracksRoot.append(empty);
    return;
  }

  const thing = thingById(selectedIds()[0]);
  const tracks = timelineTracksFor(thing);
  const form = $("#timeline-form");
  if (thing && (!form.contains(document.activeElement) || document.activeElement === form.elements.property)) {
    const property = String(form.elements.property.value || "visual.x");
    const key = property.replace(/^visual\./, "");
    const index = state.canonical.things.findIndex((row) => row.thing_id === thing.thing_id);
    const base = visualFor(thing, Math.max(index, 0));
    const type = key === "fill" ? "color" : "number";
    form.elements.start.type = type; form.elements.end.type = type;
    if (key === "fill") {
      form.elements.start.value = base.fill;
      form.elements.end.value = "#ff5a5f";
    } else if (typeof base[key] === "number") {
      form.elements.start.value = String(Math.round(base[key] * 100) / 100);
      form.elements.end.value = String(key === "opacity" ? (base[key] > 0.5 ? 0 : 1) : Math.round((base[key] + (key === "rotation" ? 90 : 100)) * 100) / 100);
    }
  }

  if (!tracks.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = `${thing.label} has no animation tracks yet.`;
    tracksRoot.append(empty);
    return;
  }

  for (const track of tracks) {
    const row = document.createElement("article");
    row.className = "timeline-track";
    row.dataset.testid = "timeline-track";
    const info = document.createElement("div");
    const property = String(track.property || "");
    const keyframes = Array.isArray(track.keyframes) ? track.keyframes : [];
    const first = keyframes[0];
    const last = keyframes[keyframes.length - 1];
    const title = document.createElement("strong");
    title.textContent = TIMELINE_LABELS[property] || "Animation";
    const values = document.createElement("div");
    values.className = "timeline-track-values";
    values.textContent = first && last ? `${first.value} → ${last.value} · ${last.tick} ticks` : "No keyframes";
    info.append(title, values);

    const line = document.createElement("div");
    line.className = "timeline-track-line";
    line.setAttribute("aria-label", `${title.textContent} keyframes`);
    for (const keyframe of keyframes) {
      const tick = Number(keyframe.tick);
      if (!Number.isFinite(tick)) continue;
      const marker = document.createElement("span");
      marker.className = "timeline-keyframe";
      marker.style.left = `${maximum ? Math.max(0, Math.min(100, tick / maximum * 100)) : 0}%`;
      marker.title = `Tick ${tick}: ${keyframe.value}`;
      line.append(marker);
    }
    row.append(info, line);
    if (Object.hasOwn(TIMELINE_LABELS, property) && typeof track.track_id === "string" &&
        keyframes.length >= 2 && keyframes.length <= 64 &&
        keyframes.every((frame) => Number.isInteger(frame.tick) && frame.tick >= 0 && frame.tick <= 3600 && (property === "visual.fill" ? typeof frame.value === "string" && /^#[0-9a-f]{6}$/i.test(frame.value) : Number.isFinite(frame.value)))) {
      row.append(visualKeyframeEditor(thing, track));
    }
    tracksRoot.append(row);
  }
}

function replaceSelectOptions(select, rows, valueKey, labelKey, preferred = "") {
  const chosen = preferred || select.value;
  select.replaceChildren();
  for (const row of rows) {
    const option = document.createElement("option");
    option.value = String(row[valueKey]);
    option.textContent = String(row[labelKey]);
    select.append(option);
  }
  if (rows.some((row) => String(row[valueKey]) === chosen)) select.value = chosen;
  select.disabled = rows.length === 0;
}

function renderConnectionEndpointChoices() {
  const projection = connectionProjection();
  const form = $("#visual-connection-form");
  const sourceThing = form.elements.source_thing_id;
  const sourcePort = form.elements.source_port_id;
  const targetThing = form.elements.target_thing_id;
  const targetPort = form.elements.target_port_id;
  replaceSelectOptions(sourceThing, projection.sources, "thing_id", "thing_label", sourceThing.value);
  const source = projection.sources.find((row) => row.thing_id === sourceThing.value);
  replaceSelectOptions(sourcePort, source?.events || [], "port_id", "label", sourcePort.value);

  replaceSelectOptions(targetThing, projection.targets, "thing_id", "thing_label", targetThing.value);
  const target = projection.targets.find((row) => row.thing_id === targetThing.value);
  replaceSelectOptions(targetPort, target?.actions || [], "port_id", "label", targetPort.value);

  const usable = Boolean(source?.events?.length && target?.actions?.length);
  form.querySelector('button[type="submit"]').disabled = !usable;
  const help = $("#connections-help");
  if (!projection.sources.length) {
    help.textContent = "Add a visible Thing to get a Clicked source event.";
  } else if (!projection.targets.length) {
    help.textContent = "No compatible target action yet. Select the target Thing and add a Change colour Rule or another visual Rule first.";
  } else {
    help.textContent = "Only compatible named event/action endpoints are offered here. Canonical validation runs again when you create the Connection.";
  }
}

function renderConnections() {
  const projection = connectionProjection();
  const form = $("#visual-connection-form");
  const editingId = String(form.elements.connection_id.value || "");
  renderConnectionEndpointChoices();

  const list = $("#connections-list");
  list.replaceChildren();
  if (!projection.connections.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No Connections yet.";
    list.append(empty);
  }
  for (const connection of projection.connections) {
    const card = document.createElement("article");
    card.className = "connection-card";
    card.dataset.testid = "connection-card";
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `${connection.source_thing_label} — ${connection.source_event_label} → ${connection.target_thing_label} — ${connection.target_action_label}`;
    copy.append(title);
    if (connection.recovery) {
      const recovery = document.createElement("p");
      recovery.className = "connection-recovery";
      recovery.textContent = connection.recovery;
      copy.append(recovery);
    } else {
      const ready = document.createElement("span");
      ready.className = "connection-ready";
      ready.textContent = "Ready for Play";
      copy.append(ready);
    }
    const controls = document.createElement("div");
    controls.className = "toolbar";
    const edit = document.createElement("button");
    edit.type = "button";
    edit.dataset.testid = `edit-connection-${connection.connection_id}`;
    edit.textContent = "Edit";
    edit.addEventListener("click", () => {
      form.elements.connection_id.value = connection.connection_id;
      form.elements.source_thing_id.value = connection.source_thing_id;
      form.elements.target_thing_id.value = connection.target_thing_id;
      form.querySelector("legend").textContent = "Edit Connection";
      form.querySelector('button[type="submit"]').textContent = "Update Connection";
      $("#cancel-connection-edit").hidden = false;
      renderConnectionEndpointChoices();
      form.elements.source_port_id.value = connection.source_port_id;
      form.elements.target_port_id.value = connection.target_port_id;
      form.scrollIntoView({ block: "nearest" });
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.dataset.testid = `delete-connection-${connection.connection_id}`;
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      await act("removeConnection", { connection_id: connection.connection_id }, "Connection deleted.");
      if (String(form.elements.connection_id.value || "") === connection.connection_id) form.elements.connection_id.value = "";
    });
    controls.append(edit, remove);
    card.append(copy, controls);
    list.append(card);
  }
  if (editingId && !projection.connections.some((row) => row.connection_id === editingId)) {
    form.elements.connection_id.value = "";
    form.querySelector("legend").textContent = "Create a Connection";
    form.querySelector('button[type="submit"]').textContent = "Create Connection";
    $("#cancel-connection-edit").hidden = true;
  }
}

function renderGodotPlayer(playing) {
  const stagePanel = $("#stage-panel");
  const runtimePanel = $("#runtime-panel");
  const frame = $("#godot-player");
  const playerStatus = $("#godot-player-status");
  const available = Boolean(state?.godot_player?.available);

  if (!playing) {
    stagePanel.hidden = false;
    runtimePanel.hidden = true;
    frame.hidden = true;
    if (frame.dataset.revision) {
      frame.src = "about:blank";
      delete frame.dataset.revision;
    }
    playerStatus.textContent = available ? "Godot runtime ready." : "Godot Play runtime is not installed for this editor.";
    return;
  }

  stagePanel.hidden = true;
  runtimePanel.hidden = false;
  if (!available) {
    frame.hidden = true;
    playerStatus.textContent = "Godot Play runtime unavailable. Stop Play and install a qualified runtime.";
    return;
  }

  const revision = String(state.canonical.project_revision_id);
  const desired = `${state.godot_player.url}&revision=${encodeURIComponent(revision)}`;
  frame.hidden = false;
  if (frame.dataset.revision !== revision) {
    frame.dataset.revision = revision;
    frame.src = desired;
    playerStatus.textContent = `Starting ${state.godot_player.runtime} for revision ${revision}…`;
  }
}

async function startPlay() {
  cancelTimelinePreview();
  if (!state?.godot_player?.available) {
    say("Godot Play runtime is not available. Supply the qualified Godot Web runtime before Play.", true);
    return false;
  }
  await act("play", {}, "Playing through the Godot runtime.");
  return true;
}
async function stopPlay() {
  await act("stop", {}, "Stopped. Authored project is unchanged.");
}

function renderThingSelects() { for (const select of $$('[data-role="thing-select"]')) { const previous = select.value; select.replaceChildren(); for (const thing of state.canonical.things) { const option = document.createElement("option"); option.value = thing.thing_id; option.textContent = thing.label; select.append(option); } if (state.canonical.things.some((thing) => thing.thing_id === previous)) select.value = previous; } }
function renderInspect() {
  const panel = $("#inspect");
  panel.hidden = !state.editor.inspect_open;
  if (panel.hidden) return;
  const chosen = new Set(selectedIds());
  const selectedThings = state.canonical.things.filter((thing) => chosen.has(thing.thing_id));
  const summary = $("#inspect-summary");
  summary.replaceChildren();
  const addSummary = (label, value) => {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = String(value);
    summary.append(term, detail);
  };
  if (selectedThings.length === 1) {
    const thing = selectedThings[0];
    addSummary("Thing", thing.label);
    addSummary("Stable identity", thing.thing_id);
    addSummary("Rules", thing.behaviours?.length || 0);
    addSummary("Connections", state.canonical.connections.filter((row) =>
      row.source?.thing_id === thing.thing_id || row.target?.thing_id === thing.thing_id
    ).length);
    const definition = definitionForRoot(thing.thing_id);
    if (definition) addSummary("Reusable content", "Instance of a Library definition");
  } else {
    addSummary("Selection", selectedThings.length ? `${selectedThings.length} Things` : "Nothing selected");
  }
  $("#inspect-data").textContent = JSON.stringify({
    selection: selectedThings,
    definitions: state.canonical.definitions,
    connections: state.canonical.connections,
    assets: state.canonical.assets,
  }, null, 2);
  const log = $("#diagnostics");
  log.replaceChildren();
  for (const diagnostic of state.diagnostics || []) {
    const article = document.createElement("article");
    article.className = "diagnostic";
    article.dataset.code = diagnostic.code;
    const heading = document.createElement("strong");
    heading.textContent = diagnostic.title;
    const message = document.createElement("p");
    message.textContent = diagnostic.message;
    article.append(heading, message);
    log.append(article);
  }
  if (!(state.diagnostics || []).length) log.textContent = t("app.no_diagnostics");
}

function renderPeople() {
  const people = state.people || { conflicts: [], presence: [] };
  const parts = [people.relay_online === false ? "Relay offline" : "Local-first collaboration ready"];
  if (people.unsynced_local_work) parts.push("local work waiting for history storage");
  if ((people.conflicts || []).length) parts.push(`${people.conflicts.length} unresolved conflict${people.conflicts.length === 1 ? "" : "s"}`);
  $("#people-status").textContent = parts.join(" · ");
  $("#people-retry-local").hidden = !people.unsynced_local_work;
  const presence = $("#people-presence"); presence.replaceChildren();
  for (const row of people.presence || []) { const item = document.createElement("p"); item.textContent = `${row.principal_id}${row.cursor ? ` — ${row.cursor}` : ""}`; presence.append(item); }
  if (!(people.presence || []).length) presence.textContent = "No transient presence is currently visible.";
  const conflicts = $("#people-conflicts"); conflicts.replaceChildren();
  for (const conflict of people.conflicts || []) {
    const article = document.createElement("article"); article.className = "diagnostic collaboration-conflict"; article.dataset.conflictId = conflict.conflict_id;
    const heading = document.createElement("strong"); heading.textContent = `${conflict.kind} · ${conflict.locus}`;
    const detail = document.createElement("pre"); detail.textContent = JSON.stringify({ conflict_id: conflict.conflict_id, alternatives: conflict.alternatives }, null, 2); article.append(heading, detail);
    const controls = document.createElement("div"); controls.className = "toolbar";
    for (const choice of conflict.choices || ["current"]) { const button = document.createElement("button"); button.type = "button"; button.dataset.testid = `people-resolve-${choice}`; button.textContent = choice === "current" ? "Keep current" : choice === "alternative-a" ? "Use alternative A" : "Use alternative B"; button.addEventListener("click", async () => { await act("peopleResolveConflict", { conflict_id: conflict.conflict_id, choice }, "Conflict resolved as a new collaboration transaction."); }); controls.append(button); }
    article.append(controls); conflicts.append(article);
  }
  if (!(people.conflicts || []).length) conflicts.textContent = "No unresolved semantic conflicts.";
}
function render() {
  if (!state) return;
  $("#revision").textContent = `Revision ${state.canonical.project_revision_id}`;
  const storageState = state.storage?.state || "never-saved";
  const saveState = $("#save-state");
  saveState.dataset.state = storageState;
  saveState.textContent = storageState === "saved" ? t("app.saved") : storageState === "dirty" ? t("app.dirty") : t("app.never_saved");
  const reload = $("#reload");
  reload.disabled = !state.storage?.saved_revision_id;
  reload.textContent = state.storage?.dirty && state.storage?.saved_revision_id ? "Reload saved — discard unsaved changes" : t("app.reload");
  reload.title = state.storage?.dirty ? "Reload restores the verified saved revision and discards current unsaved edits." : "";
  const playing = state.runtime && state.runtime.mode === "play";
  $("#mode").textContent = playing ? "Play mode · Godot" : "Edit mode";
  $("#play").disabled = playing;
  $("#stop").disabled = !playing;
  $("#inspect-toggle").setAttribute("aria-pressed", state.editor.inspect_open ? "true" : "false");
  renderStage();
  const layoutForm = $("#layout-form");
  const layoutIds = selectedIds();
  $("#duplicate-visual").disabled = playing || layoutIds.length !== 1 || isGroupId(layoutIds[0]) || !thingById(layoutIds[0])?.authored_state?.visual;
  layoutForm.querySelector('button[type="submit"]').disabled = playing || layoutIds.length < 2 ||
    layoutIds.length > 128 || layoutIds.some((id) => isGroupId(id) || !thingById(id)?.authored_state?.visual);
  renderProperties();
  renderLibrary();
  renderRules();
  renderConnections();
  renderTimeline();
  renderGodotPlayer(playing);
  renderThingSelects();
  renderInspect();
  renderPeople();
}

$("#create-form").addEventListener("submit", async (event) => { event.preventDefault(); const data = new FormData(event.currentTarget); const index = state?.canonical.things.length || 0; const visual = { ...VISUAL_DEFAULTS, x: 64 + (index % 4) * 190, y: 64 + Math.floor(index / 4) * 130, shape: String(data.get("shape") || "rectangle") }; if (visual.shape === "text") { visual.text = String(data.get("label") || "Text").slice(0,256); visual.font_size = 24; } const payload = await act("createThing", { label: data.get("label") || "Thing", authored_state: { visual } }, "Added a visible Thing to the Stage."); if (payload.result) await act("select", { thing_ids: [payload.result] }, "Thing created and selected."); });
$("#visual-properties").addEventListener("submit", async (event) => { event.preventDefault(); try { const thingId = selectedOne(); const form = new FormData(event.currentTarget); await commitVisual(thingId, { x: Number(form.get("x")), y: Number(form.get("y")), width: Number(form.get("width")), height: Number(form.get("height")), rotation: Number(form.get("rotation")), layer: Number(form.get("layer")), opacity: Number(form.get("opacity")), shape: String(form.get("shape")), fill: String(form.get("fill")), ...(form.get("shape") === "text" ? {text: String(form.get("text")), font_size: Number(form.get("font_size"))} : {}) }, "Visual properties applied."); } catch (error) { if (!error.message.includes("Select exactly")) throw error; say(error.message, true); } });
$("#layout-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    cancelTimelinePreview();
    const mode = String(new FormData(event.currentTarget).get("mode"));
    await act("layoutVisual", { thing_ids: selectedIds(), mode }, "Arranged selected Things.");
  } catch (error) { say(error.message, true); }
});
$("#duplicate-visual").addEventListener("click", async () => {
  try { cancelTimelinePreview(); await act("duplicateVisual", {thing_id: selectedOne()}, "Copied appearance and animation; Rules and Connections were not copied."); }
  catch (error) { say(error.message, true); }
});
async function groupSelected() {
  if (selectedIds().length < 2) return say("Select at least two Things to group.", true);
  await act("group", { members: selectedIds(), label: "Group" }, "Grouped the selected Things.");
}
async function ungroupSelected() {
  try {
    const rootId = selectedOne();
    await act("ungroup", { root_id: rootId }, "Ungrouped. The contained Things kept their identities.");
  } catch (error) {
    if (!error.message.includes("Select exactly") && !error.code?.startsWith("authoring.")) throw error;
    say(error.message, true);
  }
}

function setStageZoom(next) {
  stageZoom = Math.max(0.25, Math.min(4, Math.round(Number(next) * 100) / 100));
  renderStage();
  say(t("status.zoom", { percent: Math.round(stageZoom * 100) }));
}
async function adjustSelectedLayer(delta) {
  try {
    const thingId = selectedOne();
    if (isGroupId(thingId)) return say("Select a concrete visual Thing to change its stacking order.", true);
    const thing = thingById(thingId);
    const visual = visualFor(thing, Math.max(0, state.canonical.things.findIndex((row) => row.thing_id === thingId)));
    const layer = Math.max(-1000, Math.min(1000, Number(visual.layer || 0) + delta));
    await commitVisual(thingId, { layer }, delta < 0 ? t("status.layer_back", { label: thing.label }) : t("status.layer_forward", { label: thing.label }));
  } catch (error) {
    if (!error.message.includes("Select exactly")) throw error;
    say(error.message, true);
  }
}
async function downloadBackup() {
  const response = await fetch("/api/recovery-export", { cache: "no-store" });
  if (!response.ok) {
    const payload = await response.json();
    const error = new Error(payload?.error?.message || "Backup export failed.");
    error.code = payload?.error?.code;
    throw error;
  }
  const blob = await response.blob();
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = `SplashMX-${state.canonical.project_id}.smxbackup`;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(href);
  say(t("status.backup_downloaded"));
}
async function restoreBackup(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  await act("restoreBackup", { content_base64: btoa(binary) }, t("status.restore_complete"));
}
$("#group-selected").addEventListener("click", groupSelected);
$("#layer-back").addEventListener("click", () => adjustSelectedLayer(-1));
$("#layer-forward").addEventListener("click", () => adjustSelectedLayer(1));
$("#zoom-out").addEventListener("click", () => setStageZoom(stageZoom / 1.25));
$("#zoom-reset").addEventListener("click", () => setStageZoom(1));
$("#zoom-in").addEventListener("click", () => setStageZoom(stageZoom * 1.25));
$("#stage").addEventListener("keydown", (event) => {
  if (event.target !== event.currentTarget || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const amount = event.altKey ? 10 : 40;
  event.currentTarget.scrollBy({
    left: event.key === "ArrowLeft" ? -amount : event.key === "ArrowRight" ? amount : 0,
    top: event.key === "ArrowUp" ? -amount : event.key === "ArrowDown" ? amount : 0,
    behavior: "auto",
  });
});
$("#ungroup-selected").addEventListener("click", ungroupSelected);
$("#make-reusable").addEventListener("click", async () => {
  try {
    const rootId = selectedOne();
    if (!isGroupId(rootId)) return say("Select a group to make reusable.", true);
    const group = thingById(rootId);
    await act("makeReusable", { root_id: rootId }, `${group?.label || "Group"} is now reusable. Local colour/opacity Rules are captured; other Rules and Connections remain instance-local.`);
  } catch (error) {
    if (!error.message.includes("Select exactly") && !error.code?.startsWith("authoring.")) throw error;
    say(error.message, true);
  }
});
$("#add-rule").addEventListener("click", async () => { try { await act("attachRule", { thing_id: selectedOne(), author_kind: "visual-fill", fill: DEFAULT_RULE_FILL }, "Rule added: when this Thing is clicked, change its colour."); } catch (error) { if (!error.message.includes("Select exactly") && error.code !== "authoring.rule_exists") throw error; say(error.message, true); } });
$("#add-behaviour").addEventListener("click", async () => { try { await act("attachBehaviour", { thing_id: selectedOne(), event: "activate", actions: [{ action: "emit", event: "activated", payload: true }] }); } catch (error) { if (!error.message.includes("Select exactly")) throw error; say(error.message, true); } });
$("#rule-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formElement = event.currentTarget;
  try {
    const thingId = selectedOne();
    const form = new FormData(formElement);
    if (String(form.get("event")) !== "pointer_click") return say("Choose a supported Rule event.", true);
    const attachmentId = String(form.get("attachment_id") || "");
    const action = String(form.get("action"));
    if (action === "change_colour") {
      const data = { thing_id: thingId, author_kind: "visual-fill", fill: String(form.get("fill") || DEFAULT_RULE_FILL) };
      if (attachmentId) data.attachment_id = attachmentId;
      await act(attachmentId ? "updateVisualRule" : "attachRule", data, "Colour Rule saved.");
    } else if (action === "set_opacity" || action === "move_to") {
      const values = action === "set_opacity" ? {opacity: Number(form.get("opacity"))} :
        {x: Number(form.get("x")), y: Number(form.get("y"))};
      const data = {thing_id: thingId, kind: action === "set_opacity" ? "visual-opacity" : "visual-position", values};
      if (attachmentId) data.attachment_id = attachmentId;
      await act("setVisualActionRule", data, "Visual Rule saved.");
    } else return say("Choose a supported Rule action.", true);
    formElement.elements.attachment_id.value = "";
  } catch (error) {
    if (!error.message.includes("Select exactly") && error.code !== "authoring.rule_exists") throw error;
    say(error.message, true);
  }
});
$("#rule-form select[name=\"action\"]").addEventListener("change", syncRuleFields);
$("#cancel-rule-edit").addEventListener("click", () => {
  const form = $("#rule-form");
  form.elements.attachment_id.value = "";
  form.elements.fill.value = DEFAULT_RULE_FILL;
  say("Rule edit cancelled.");
  renderRules();
});
$("#port-form").addEventListener("submit", async (event) => { event.preventDefault(); try { const form = new FormData(event.currentTarget); await act("addPort", { thing_id: selectedOne(), port_id: form.get("port_id"), name: form.get("name"), kind: form.get("kind"), direction: form.get("direction") }); } catch (error) { if (!error.message.includes("Select exactly")) throw error; say(error.message, true); } });
$("#connection-form").addEventListener("submit", async (event) => { event.preventDefault(); const form = new FormData(event.currentTarget); await act("connect", { source_thing_id: form.get("source_thing_id"), source_port_id: form.get("source_port_id"), target_thing_id: form.get("target_thing_id"), target_port_id: form.get("target_port_id"), connection_id: form.get("connection_id") || undefined }); });
$("#visual-connection-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  if (!data.get("source_thing_id") || !data.get("source_port_id") || !data.get("target_thing_id") || !data.get("target_port_id")) return say("Choose a source event and compatible target action first.", true);
  const connectionId = String(data.get("connection_id") || "");
  const payload = {
    source_thing_id: data.get("source_thing_id"),
    source_port_id: data.get("source_port_id"),
    target_thing_id: data.get("target_thing_id"),
    target_port_id: data.get("target_port_id"),
  };
  if (connectionId) {
    payload.connection_id = connectionId;
    await act("updateConnection", payload, "Connection updated.");
  } else {
    await act("connectNamed", payload, "Connection created.");
  }
  form.elements.connection_id.value = "";
  form.querySelector("legend").textContent = "Create a Connection";
  form.querySelector('button[type="submit"]').textContent = "Create Connection";
  $("#cancel-connection-edit").hidden = true;
});
$("#visual-connection-form select[name=\"source_thing_id\"]").addEventListener("change", renderConnectionEndpointChoices);
$("#visual-connection-form select[name=\"target_thing_id\"]").addEventListener("change", renderConnectionEndpointChoices);
$("#cancel-connection-edit").addEventListener("click", () => {
  const form = $("#visual-connection-form");
  form.elements.connection_id.value = "";
  form.querySelector("legend").textContent = "Create a Connection";
  form.querySelector('button[type="submit"]').textContent = "Create Connection";
  $("#cancel-connection-edit").hidden = true;
  renderConnectionEndpointChoices();
  say("Connection edit cancelled.");
});
$("#timeline-form").addEventListener("submit", async (event) => { event.preventDefault(); try { cancelTimelinePreview(); const form = new FormData(event.currentTarget); const duration = Math.max(1, Math.min(3600, Number(form.get("duration")) || 60)); await act("addVisualTimeline", { thing_id: selectedOne(), property: String(form.get("property")), keyframes: [{ tick: 0, value: form.get("property") === "visual.fill" ? String(form.get("start")) : Number(form.get("start")) }, { tick: duration, value: form.get("property") === "visual.fill" ? String(form.get("end")) : Number(form.get("end")) }], easing: String(form.get("easing")), cycles: Number(form.get("cycles")) }, "Animation track added to the Timeline."); } catch (error) { if (!error.message.includes("Select exactly")) throw error; say(error.message, true); } });
$("#timeline-form select[name=\"property\"]").addEventListener("change", () => renderTimeline());
$("#timeline-scrubber").addEventListener("input", (event) => { cancelTimelinePreview({ restore: false }); applyTimelinePlayhead(Number(event.currentTarget.value)); });
$("#timeline-preview").addEventListener("click", () => { if (!(state?.canonical?.things || []).some((thing) => timelineTracksFor(thing).length)) return say("Add an animation track before previewing.", true); startTimelinePreview(); });
$("#timeline-reset").addEventListener("click", () => { cancelTimelinePreview(); renderStage(); $("#timeline-scrubber").value = "0"; $("#timeline-tick").textContent = "Base"; say("Timeline preview reset to authored state."); });
$("#inspect-toggle").addEventListener("click", async () => { await act("inspect", { open: !state.editor.inspect_open }, state.editor.inspect_open ? "Inspect closed." : "Inspect opened."); });
$("#clear-diagnostics").addEventListener("click", async () => { await act("clearDiagnostics", {}, "Diagnostics cleared."); });
$("#play").addEventListener("click", startPlay);
$("#stop").addEventListener("click", stopPlay);
$("#godot-player").addEventListener("load", () => { if (state?.runtime?.mode === "play" && state?.godot_player?.available) $("#godot-player-status").textContent = "Godot runtime loaded. Running the active canonical revision."; });
$("#save").addEventListener("click", async () => { await act("save", {}, t("status.saved")); });
$("#reload").addEventListener("click", async () => { await act("reload", {}, t("status.reloaded")); });
$("#backup-export").addEventListener("click", async () => { try { await downloadBackup(); } catch (error) { say(error.message, true); } });
$("#backup-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const file = input.files?.[0];
  if (!file) return;
  try { await restoreBackup(file); }
  catch (error) { say(error.message, true); }
  finally { input.value = ""; }
});
$("#presence-form").addEventListener("submit", async (event) => { event.preventDefault(); const form = new FormData(event.currentTarget); await act("peoplePresence", { cursor: String(form.get("cursor") || ""), selections: selectedIds() }, "Presence updated without changing authored state."); });
$("#people-retry-local").addEventListener("click", async () => { await act("peopleRetryLocal", {}, "Local collaboration history retry completed."); });
$("#import-form").addEventListener("submit", async (event) => { event.preventDefault(); const form = new FormData(event.currentTarget); const file = form.get("file"); if (!(file instanceof File) || !file.size) return say("Choose a non-empty source file to import.", true); const bytes = new Uint8Array(await file.arrayBuffer()); let binary = ""; for (const byte of bytes) binary += String.fromCharCode(byte); await act("importAsset", { content_base64: btoa(binary), source_name: file.name, media_type: file.type || String(form.get("media_kind")), media_semantics: { kind: String(form.get("media_kind")) }, provenance: { origin: String(form.get("provenance")) }, licence_attribution: { licence: String(form.get("licence")), attribution: "author supplied" }, derivation_lineage: [{ operation: "source", parent: null }], label: file.name }); });
document.addEventListener("keydown", async (event) => {
  const typing = event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.target instanceof HTMLTextAreaElement;
  const command = event.ctrlKey || event.metaKey;
  if (!typing && command && event.key.toLowerCase() === "g") {
    event.preventDefault();
    if (event.shiftKey) await ungroupSelected();
    else await groupSelected();
  } else if (command && event.key === "Enter") {
    event.preventDefault();
    if (!state.runtime || state.runtime.mode !== "play") await startPlay();
  } else if (event.key === "Escape" && state.runtime && state.runtime.mode === "play") {
    event.preventDefault();
    await stopPlay();
  } else if (command && event.key.toLowerCase() === "s") {
    event.preventDefault();
    await act("save", {}, "Saved locally.");
  } else if (event.altKey && event.key.toLowerCase() === "i") {
    event.preventDefault();
    await act("inspect", { open: !state.editor.inspect_open }, "Inspect toggled.");
  } else if (!typing && command && event.key === "0") {
    event.preventDefault();
    setStageZoom(1);
  } else if (!typing && command && (event.key === "-" || event.key === "_")) {
    event.preventDefault();
    setStageZoom(stageZoom / 1.25);
  } else if (!typing && command && (event.key === "=" || event.key === "+")) {
    event.preventDefault();
    setStageZoom(stageZoom * 1.25);
  } else if (!typing && event.altKey && event.key === "[") {
    event.preventDefault();
    await adjustSelectedLayer(-1);
  } else if (!typing && event.altKey && event.key === "]") {
    event.preventDefault();
    await adjustSelectedLayer(1);
  }
});
applyTranslations(document);
window.splashmxState = () => structuredClone(state);
window.splashmxAct = (action, data = {}) => act(action, data);
window.splashmxI18n = { setLocale, currentLocale, t };
refresh().catch((error) => say(error.message, true));
