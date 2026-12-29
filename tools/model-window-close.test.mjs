import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import {setImmediate as flush} from "node:timers/promises";

const shell=readFileSync(new URL("../frontend/shell.js",import.meta.url),"utf8");

function fixture(){
  const nodes=new Map(),events=new Map(),sync=[];
  let quit=0;
  const element=()=>Object.assign(new EventTarget(),{
    dataset:{},classList:{toggle(){}},getAttribute(){},setAttribute(){},querySelector(){return {}},append(){}
  });
  const get=id=>{
    if(!nodes.has(id))nodes.set(id,element());
    return nodes.get(id);
  };
  const dialog=get("unsaved-close");
  dialog.showModal=()=>{assert.ok(!dialog.open);dialog.open=true};
  function close(value){
    assert.equal(dialog.open,true);
    if(value)dialog.returnValue=value;
    dialog.open=false;
    dialog.dispatchEvent(new Event("close"));
  }
  const window=Object.assign(new EventTarget(),{
    runtime:{EventsOn:(name,fn)=>events.set(name,fn),WindowIsMaximised:async()=>false,Quit:()=>quit++},
    onionDesktopApp:{SetPendingEdits:async on=>sync.push(on),QuitAfterEditConfirmation:async()=>quit++}
  });
  runInNewContext(shell,{
    window,document:Object.assign(new EventTarget(),{createElement:element,getElementById:get,querySelectorAll:()=>[]}),
    ResizeObserver:class{observe(){}},matchMedia:element
  });
  return {dialog,close,sync,get,drafts:window.onionDrafts,quit:()=>quit,
    click:()=>get("window-close").dispatchEvent(new Event("click")),
    system:()=>events.get("onion:confirm-window-close")()};
}

test("window X and system close share a single prompt and cancellation never discards",async()=>{
  const f=fixture();
  f.drafts.set("model",true);
  f.drafts.set("materials",true);
  f.click();f.click();
  await f.system();
  assert.equal(f.quit(),0);
  assert.equal(f.dialog.returnValue,"cancel");
  f.close();
  await flush();
  assert.equal(f.quit(),0);
  const accepted=f.system();
  assert.match(f.get("unsaved-description").textContent,/角色预览/);
  f.close("discard");
  await accepted;
  assert.equal(f.quit(),1);
  // A blocked native close leaves all drafts in memory.
  f.click();
  f.close("cancel");
  await flush();
  assert.equal(f.quit(),1);
});

test("ending a preview ignores other pages, but the window protects every remaining draft",async()=>{
  const f=fixture();
  f.drafts.set("editor",true);
  assert.equal(await f.drafts.confirmPreview(),true);
  f.drafts.set("model",true);
  const preview=f.drafts.confirmPreview();
  assert.doesNotMatch(f.get("unsaved-description").textContent,/角色卡编辑/);
  assert.match(f.get("unsaved-discard").textContent,/结束预览/);
  f.close("cancel");
  assert.equal(await preview,false);
  f.click();
  assert.match(f.get("unsaved-description").textContent,/角色预览.*角色卡编辑/);
  f.close("cancel");
  f.drafts.set("model",false);
  f.click();
  f.close("cancel");
  f.drafts.set("editor",false);
  f.click();
  await flush();
  assert.equal(f.quit(),1);
  assert.deepEqual(f.sync,[true,false]);
});

test("cancelling an update exit never schedules a restart",async()=>{
  const f=fixture();
  let scheduled=false;
  f.drafts.set("materials",true);
  const attempt=f.drafts.requestExit(()=>{scheduled=true});
  f.close("cancel");
  await attempt;
  assert.equal(scheduled,false);
  assert.equal(f.quit(),0);
});
