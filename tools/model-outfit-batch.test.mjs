import {test} from "node:test";
import assert from "node:assert/strict";
import {variantName,batchTexture,batchColour,mergeVariant,folderVariants,folderFiles,tintChoices,tintPixels} from "../frontend/model-outfit-batch.js";
import {batchRenderer} from "../frontend/model-batch-render.js";

test("batch filenames cannot expand names into paths, reserved devices or extra tokens",()=>{
  assert.equal(variantName("{index}-{outfit}_{name}", "雪/{index}.PNG",2,"A:B"),"03-A_B_雪_{index}.png");
  assert.equal(variantName("{name}", "a\\b?*<>",0,""),"a_b____.png");
  for(const name of ["","  ...","NUL","cOn.txt","lpt1","...","a".repeat(252)])
    assert.equal(variantName("{name}",name,0,""),"");
});

test("non-dye shaders can bake main-map tint without changing alpha",()=>{
  const options=[["_Color","base"],["_Color3","trim"],["_EmissionColor","light"]];
  assert.deepEqual(tintChoices("xukmi/MainOpaquePlusTess",options,"tint"),[options[2],["@tint","tint"]]);
  assert.equal(tintChoices("KKLT/Item",options,"tint")[0][0],"_Color");
  const bytes=new Uint8ClampedArray([255,128,190,18,0,0,0,255]);
  tintPixels(bytes,"#ff8000");
  assert.deepEqual([...bytes],[255,64,0,18,0,0,0,255]);
});

test("folder variants map case-insensitive basenames across paged subfolders without inventing missing files",async()=>{
  const file=name=>({isFile:true,name,file:ok=>ok({name})});
  const dir=(name,...pages)=>({isDirectory:true,name,createReader:()=>({readEntries:ok=>ok(pages.shift()||[])})});
  const sources=await folderFiles([dir("palette",
    [dir("10",[file("jacket.png")])],
    [dir("2",[file("Jacket.PNG"),file("notes.txt")],[file("sleeve.png")])])],()=>true);
  const {rows,keys}=folderVariants(sources);
  assert.deepEqual(rows.map(r=>r.name),["2","10"]);
  assert.equal(keys.size,2);
  assert.equal(rows[0].files.get("jacket.png").source.name,"Jacket.PNG");
  assert.equal(rows[1].files.has("sleeve.png"),false);
  assert.throws(()=>folderVariants([sources[0],sources[0]]),/duplicate/);
  assert.deepEqual(await folderFiles([dir("x",[file("top.png")])],()=>false),[]);
});

test("replacement inherits UV and alpha drafts without altering existing changes",()=>{
  const g={object:1,name:"Ribbon",slot:3,source:{textures:[{property:"_MainTex",scale:[2,1]}]}};
  const base=[
    {kind:"texture",property:"_MainTex",removeTexture:true,offset:[0.4,0.5]},
    {kind:"color",property:"_Color",value:[1,0,0,.65],original:[1,1,1,.5]},
    {kind:"float",property:"_Gloss",value:[.23]}];
  const original=structuredClone(base);
  const color=batchColour(g,"_Color","#00ff00",[0,0,0,1],base);
  const tex=batchTexture(g,"_MainTex","image","bitmap",base);
  const rows=mergeVariant(base,[color,tex]);
  assert.equal(rows.length,3);
  assert.equal(rows[0].removeTexture,false);
  assert.deepEqual(rows[0].scaleOriginal,[2,1]);
  assert.deepEqual(rows[0].offset,[.4,.5]);
  assert.deepEqual(rows[1].value,[0,1,0,.65]);
  assert.deepEqual(rows[1].original,[1,1,1,.5]);
  assert.deepEqual(base,original);
});

test("render failures restore the editor snapshot before a retry, preserving unrelated drafts",async()=>{
  const active={object:2,key:"2/4/cloth",name:"cloth",slot:4};
  const base={kind:"float",property:"_Gloss",value:[.5]};
  const extra={kind:"renderer",property:"0",value:[0]};
  const drafts=new Map([[active.key,new Map([["float_Gloss",base]])],["another",new Map([["renderer0",extra]])]]);
  const seen=[];
  let fail=true;
  const viewer={renderMaterials:async(groups,capture)=>{
    seen.push(groups.get(active).slice());
    return capture&&fail?null:"cover";
  }};
  const renderer=batchRenderer({viewer,active,drafts,valid:()=>true,original:()=>[1,1,1,1],records:async rows=>rows},key=>key);
  const inputs=[{group:active,hex:"#123456",property:"_Color"}];
  await assert.rejects(renderer.render(inputs,true),/frame/);
  assert.deepEqual(seen[1],[base]);
  fail=false;
  const {changes}=await renderer.render(inputs,true);
  assert.equal(changes.length,3);
  assert.equal(changes[0],extra);
  assert.equal(changes[2].object,2);
  assert.equal(changes[2].slot,4);
  await renderer.restore();
  assert.deepEqual(seen.at(-1),[base]);
  assert.equal(drafts.get(active.key).size,1);
});
