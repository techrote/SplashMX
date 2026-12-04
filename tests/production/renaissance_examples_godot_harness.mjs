import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { spawn } from "node:child_process";
import { chromium, firefox } from "playwright";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";

const root=process.cwd();
const browserName=process.env.SMX_RENAISSANCE_BROWSER || "chromium";
assert(["chromium","firefox"].includes(browserName));
const bundle=process.env.SMX_RENAISSANCE_BUNDLE_ROOT ? path.resolve(process.env.SMX_RENAISSANCE_BUNDLE_ROOT) : null;
const appRoot=bundle || root;
const examples=bundle ? path.join(bundle,"examples") : path.resolve("artifacts/renaissance-examples");
const manifest=JSON.parse(await fs.readFile(path.join(examples,"manifest.json"),"utf8"));
const actualSHA=execFileSync("git",["rev-parse","HEAD"],{cwd:root,encoding:"utf8"}).trim();
assert.equal(manifest.source_sha,actualSHA,"example archives do not match checked-out source");
if(bundle) {
  const packageManifest=JSON.parse(await fs.readFile(path.join(bundle,"evaluator-manifest.json"),"utf8"));
  assert.equal(packageManifest.source_sha,actualSHA,"extracted evaluator does not match source");
  const hash=async filename=>createHash("sha256").update(await fs.readFile(filename)).digest("hex");
  assert.equal(await hash(path.join(examples,"manifest.json")),packageManifest.example_manifest_sha256);
  for(const [filename,digest] of Object.entries(packageManifest.godot_web_files)) {
    assert(filename.startsWith("build/web/"));
    assert.equal(await hash(path.join(bundle,filename)),digest,"Godot runtime digest mismatch");
  }
}
const suffix=bundle ? "-windows-"+browserName : "";
const evidence={schema:"splashmx.renaissance-examples-godot-evidence/1",source_sha:manifest.source_sha,
  platform:process.platform,browser:browserName,extracted_bundle:Boolean(bundle),examples:[]};
const output=path.resolve("artifacts/renaissance-example-captures"+suffix);
await fs.mkdir(output,{recursive:true});
const dataRoot=path.resolve("artifacts/renaissance-example-test-data"+suffix);
await fs.rm(dataRoot,{force:true,recursive:true});

async function waitFor(predicate, label, ms=60000) {
  const end=Date.now()+ms;
  while(Date.now()<end) {
    const result=await predicate();
    if(result) return result;
    await new Promise(resolve=>setTimeout(resolve,80));
  }
  throw new Error("Timeout: "+label);
}
async function start(entry) {
  const python=bundle ? path.join(bundle,"python","python.exe") : (process.env.PYTHON || "python");
  const env={...process.env,PYTHONPATH:path.join(appRoot,"src"),PYTHONNOUSERSITE:"1"};
  if(bundle) env.PYTHONHOME=path.join(bundle,"python");
  const proc=spawn(python,["-B","-s",path.join(appRoot,"tools","launch_renaissance_evaluator.py"),
    "--examples-root",examples,"--godot-root",path.join(appRoot,"build","web"),"--data-root",dataRoot,
    "--example",entry.slug,"--no-browser"],{cwd:appRoot,env,stdio:["ignore","pipe","pipe"]});
  let stdout="",stderr="";
  proc.stdout.on("data",chunk=>stdout+=chunk);
  proc.stderr.on("data",chunk=>stderr+=chunk);
  try {
    const url=await waitFor(()=>{
      if(proc.exitCode!==null) throw new Error("Evaluator failed: "+stderr);
      return stdout.match(/SMX032 READY (http:\/\/[^\s]+)/)?.[1];
    },"example server "+entry.slug,20000);
    return {proc,url};
  } catch(error) { proc.kill(); throw error; }
}
async function close(proc) {
  if(proc.exitCode!==null)return;
  await new Promise(resolve=>{proc.once("exit",resolve);proc.kill();setTimeout(resolve,2000);});
}
const browser=await (browserName==="firefox" ? firefox : chromium).launch({headless:true});
evidence.browser_version=browser.version();
try {
  assert.equal(manifest.examples.length,8);
  for(const entry of manifest.examples) {
    const {proc,url}=await start(entry);
    const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
    await page.route("**/*",route=>new URL(route.request().url()).origin===new URL(url).origin ? route.continue() : route.abort());
    const result={slug:entry.slug,checks:{}};
    evidence.examples.push(result);
    const interactions=[],pointers=[];
    let ready=null, runtimeError=null;
    page.on("console",message=>{
      const text=message.text();
      if(text.startsWith("SMX051C_PLAY_READY="))ready=JSON.parse(text.slice("SMX051C_PLAY_READY=".length));
      if(text.startsWith("SMX051D_INTERACTION="))interactions.push(JSON.parse(text.slice("SMX051D_INTERACTION=".length)));
      if(text.startsWith("SMX_EDITOR_POINTER="))pointers.push(JSON.parse(text.slice("SMX_EDITOR_POINTER=".length)));
      if(text.startsWith("SMX038_ERROR="))runtimeError=text;
    });
    try {
      await page.goto(url,{waitUntil:"networkidle"});
      const state=await waitFor(()=>page.evaluate(()=>window.splashmxState?.()),"authoring state");
      assert.equal(state.canonical.project_id,entry.project_id);
      assert.equal(state.canonical.project_revision_id,entry.project_revision_id);
      assert.equal(state.storage.state,"saved");
      result.checks.recovery_archive_opened=true;
      await page.screenshot({path:path.join(output,entry.slug+"-editor.png"),fullPage:true});
      await page.getByTestId("play").click();
      const canvas=page.frameLocator("#godot-player").locator("canvas");
      await canvas.waitFor({state:"visible",timeout:60000});
      await waitFor(()=>{if(runtimeError)throw new Error(runtimeError);return ready;},"real Godot ready");
      assert.equal(ready.project_revision_id,entry.project_revision_id);
      assert.equal(ready.thing_ids.length,entry.visible_things);
      result.checks.real_godot_ready=true;
      const projected=(await (await page.request.get(url+"/api/godot-play-projection")).json()).projection;
      const source=projected.things.find(t=>t.thing_id===entry.source_thing_id);
      assert(source);
      const metrics=await canvas.evaluate(el=>({width:el.clientWidth,height:el.clientHeight}));
      // The retained SMX-051F real input contract uses authored canvas
      // coordinates in CSS pixels, not a scale by the initial viewport size.
      const centreX=source.visual.x+source.visual.width/2;
      const centreY=source.visual.y+source.visual.height/2;
      assert(centreX>0&&centreX<metrics.width&&centreY>0&&centreY<metrics.height,"gold control outside visible canvas");
      await canvas.click({position:{x:centreX,y:centreY}});
      await waitFor(()=>{if(runtimeError)throw new Error(runtimeError);return pointers.length>0;},"physical click");
      assert.equal(pointers.at(-1).hit_thing_id,entry.source_thing_id);
      await waitFor(()=>{
        if(runtimeError)throw new Error(runtimeError);
        return Object.entries(entry.expected_targets).every(([id,fill])=>interactions.some(row=>row.source_thing_id===entry.source_thing_id && row.thing_id===id && row.visual?.fill===fill));
      },"real Godot connection fanout");
      result.checks.physical_click_and_named_connections=true;
      result.pointer=pointers.at(-1);
      result.interactions=interactions;
      await canvas.screenshot({path:path.join(output,entry.slug+"-godot.png")});
      await page.getByTestId("stop").click();
      const stopped=await waitFor(async()=>{const value=await page.evaluate(()=>window.splashmxState?.());return value?.runtime.mode==="edit"&&value;},"Stop");
      assert.deepEqual(stopped.canonical,state.canonical);
      result.checks.stop_preserves_authored_state=true;
      ready=null;
      await page.getByTestId("play").click();
      await waitFor(()=>{if(runtimeError)throw new Error(runtimeError);return ready;},"second real Godot Play");
      assert.equal(ready.project_revision_id,entry.project_revision_id);
      await page.getByTestId("stop").click();
      const restarted=await waitFor(async()=>{const value=await page.evaluate(()=>window.splashmxState?.());return value?.runtime.mode==="edit"&&value;},"second Stop");
      assert.deepEqual(restarted.canonical,state.canonical);
      result.checks.repeat_play_stop=true;
      result.passed=true;
    } catch(error) {
      result.passed=false;result.error=String(error?.stack || error);throw error;
    } finally {await page.close();await close(proc);}
  }
  evidence.passed=true;
} catch(error) { evidence.passed=false;evidence.error=String(error?.stack || error);throw error; }
finally {
  await fs.writeFile(path.resolve("artifacts/renaissance-examples-godot-evidence"+suffix+".json"),JSON.stringify(evidence,null,2)+"\n");
  await browser.close();
}
