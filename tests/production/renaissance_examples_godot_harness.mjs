import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { spawn } from "node:child_process";
import { chromium } from "playwright";

const root=process.cwd();
const examples=path.resolve("artifacts/renaissance-examples");
const manifest=JSON.parse(await fs.readFile(path.join(examples,"manifest.json"),"utf8"));
const evidence={schema:"splashmx.renaissance-examples-godot-evidence/1",source_sha:manifest.source_sha,examples:[]};
const output=path.resolve("artifacts/renaissance-example-captures");
await fs.mkdir(output,{recursive:true});
const dataRoot=path.resolve("artifacts/renaissance-example-test-data");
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
  const proc=spawn(process.env.PYTHON || "python",["tools/launch_renaissance_evaluator.py",
    "--examples-root",examples,"--godot-root",path.resolve("build/web"),"--data-root",dataRoot,
    "--example",entry.slug,"--no-browser"],{env:{...process.env,PYTHONPATH:path.join(root,"src")},stdio:["ignore","pipe","pipe"]});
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
const browser=await chromium.launch({headless:true});
try {
  assert.equal(manifest.examples.length,8);
  for(const entry of manifest.examples) {
    const {proc,url}=await start(entry);
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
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
      await canvas.click({position:{
        x:(source.visual.x+source.visual.width/2)/640*metrics.width,
        y:(source.visual.y+source.visual.height/2)/360*metrics.height,
      }});
      await waitFor(()=>{if(runtimeError)throw new Error(runtimeError);return pointers.length>0;},"physical click");
      assert.equal(pointers.at(-1).hit_thing_id,entry.source_thing_id);
      await waitFor(()=>{
        if(runtimeError)throw new Error(runtimeError);
        return Object.keys(entry.expected_targets).every(id=>interactions.some(row=>row.source_thing_id===entry.source_thing_id && row.thing_id===id));
      },"real Godot connection fanout");
      result.checks.physical_click_and_named_connections=true;
      result.pointer=pointers.at(-1);
      result.interactions=interactions;
      await canvas.screenshot({path:path.join(output,entry.slug+"-godot.png")});
      await page.getByTestId("stop").click();
      const stopped=await waitFor(async()=>{const value=await page.evaluate(()=>window.splashmxState?.());return value?.runtime.mode==="edit"&&value;},"Stop");
      assert.deepEqual(stopped.canonical,state.canonical);
      result.checks.stop_preserves_authored_state=true;
      result.passed=true;
    } catch(error) {
      result.passed=false;result.error=String(error?.stack || error);throw error;
    } finally {await page.close();await close(proc);}
  }
  evidence.passed=true;
} catch(error) { evidence.passed=false;evidence.error=String(error?.stack || error);throw error; }
finally {
  await fs.writeFile(path.resolve("artifacts/renaissance-examples-godot-evidence.json"),JSON.stringify(evidence,null,2)+"\n");
  await browser.close();
}
