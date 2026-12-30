// WebView2 colour-manages the canvas, unlike games which often present
// display-relative RGB. P3 and sRGB share a transfer curve. Keep the game
// values, change only the canvas primaries, never the texture colour space.
export function previewGamut(gl,mode,wide) {
  if (!gl || !("drawingBufferColorSpace" in gl)) return "srgb";
  const p3=mode==="display-p3" || (mode==="auto" && wide);
  const target=p3?"display-p3":"srgb";
  if (gl.drawingBufferColorSpace!==target) {
    try { gl.drawingBufferColorSpace=target; }
    catch { /* Some runtimes expose a read-only or sRGB-only property. */ }
  }
  return gl.drawingBufferColorSpace==="display-p3"?"display-p3":"srgb";
}

// Linear lighting multipliers. At noon the preview keeps its original light
// and background. Sunset and moonlight use a cooler fill than the key light.
const skies=[
  {key:[1,1,1],fill:[1,1,1],height:1.8,top:"var(--stage)",bottom:"var(--stage)"},
  {key:[1.16,.72,.45],fill:[.63,.46,.58],height:.62,top:"#ffdfbe",bottom:"#a59bb7"},
  {key:[.67,.76,.96],fill:[.255,.29,.38],height:1.35,top:"#182341",bottom:"#3b5373"}
];
export function environment(time=0,brightness=1,background="auto") {
  const phase=Math.min(1,Math.max(0,time))*2;
  const index=Math.min(1,Math.floor(phase)), t=phase-index;
  const a=skies[index], b=skies[index+1];
  const mix=(x,y)=>x+(y-x)*t;
  const rgb=key=>a[key].map((n,i)=>brightness*mix(n,b[key][i]));
  const sky=key=>"color-mix(in srgb, "+a[key]+", "+b[key]+" "+(t*100)+"%)";
  // Use the same transition for the CSS sky and the bloom compositor.
  // A fixed comparison background must leave all lighting untouched.
  const result={key:rgb("key"),fill:rgb("fill"),height:mix(a.height,b.height)};
  if(background?.css)return {...result,background:background.css,backdrop:background.backdrop};
  if (background==="scene") return {...result,background:"",backdrop:.5};
  if (background==="navy") return {...result,background:"#091732",backdrop:0};
  if (background==="gray") return {...result,background:"#808080",backdrop:.5};
  return {...result,backdrop:index===0?mix(1,.77):mix(.77,.15),
    background:phase ? "linear-gradient(180deg, "+sky("top")+", "+sky("bottom")+")" : ""};
}

const garmentSlots=["top","bottom","inner","shorts","gloves","tights","socks","shoes","shoes"];
export function garmentGroup(slot) {return garmentSlots[slot];}
export function convertedBra(part,renderer) {
  return part?.role==="accessory"&&part.categoryNo===107&&/^o_bra_[ab]$/i.test(renderer);
}
// Zero means no garment owns the mask. Only explicit layer toggles disable
// coverage. Missing groups (e.g. a top recovered inside Unity) stay intact.
export function garmentMaskBit(slot) {
  return Number.isInteger(slot)&&garmentSlots[slot] ? 1<<slot : 0;
}
export function hiddenGarments(parts) {
  let mask=0;
  garmentSlots.forEach((key,i)=>{if(parts.state(key)==="false")mask|=1<<i;});
  return mask;
}

export function partGroup(part) {
  if (part.role==="hair") return "hair";
  if (part.role==="clothesPart"||part.role==="accessory"&&
      [200,201,202,210,211,212].includes(part.categoryNo)) {
    if (part.categoryNo===211) return "jacket";
    if (part.categoryNo===212 || part.categoryNo===202) return "decoration";
    return "top";
  }
  if (part.role==="clothes") return garmentGroup(part.partIndex);
  if (part.role!=="accessory") return;
  if (part.categoryNo>=101 && part.categoryNo<=104) return "hair";
  if (part.categoryNo>=105 && part.categoryNo<=112) return garmentGroup(part.categoryNo-105);
  if (part.categoryNo===122 && /(?:^|[_ -])hair(?:$|[_ -])/i.test(part.asset)) return "hair";
  return "accessories";
}

// Keep the original visibility of every mesh, including trial outfits that
// supply a replacement hairstyle. A group toggle remembers individual choices.
export function createPartGroups() {
  const groups=new Map(), defaults=new Map(), remembered=new Map();
  function add(part,mesh) {
    const key=partGroup(part);
    if (!key) return;
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(mesh);
    defaults.set(mesh,mesh.visible);
  }
  function state(key) {
    const items=groups.get(key);
    if (!items) return null;
    if (!items.some(m=>m.visible)) return "false";
    return items.every(m=>m.visible)?"true":"mixed";
  }
  function toggle(key) {
    const items=groups.get(key);
    if (!items) return;
    const visible=items.filter(m=>m.visible);
    if (visible.length) {
      remembered.set(key,visible);
      for (const mesh of visible) mesh.visible=false;
    } else {
      for (const mesh of remembered.get(key)||items) mesh.visible=true;
      remembered.delete(key);
    }
  }
  function reset() {
    for (const [mesh,on] of defaults) mesh.visible=on;
    remembered.clear();
  }
  return {add,state,toggle,reset};
}
