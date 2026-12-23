// This module is loaded only for a focused card. All model assets are local.
import {env, InferenceSession, Tensor} from "./vendor/depth/ort.wasm.bundle.min.mjs";

env.wasm.numThreads = 1;
env.wasm.proxy = false;
let session;

async function loadModel() {
  const response = await fetch("./vendor/depth/depth-anything-v2-small-u8.onnx");
  if (!response.ok) throw new Error("Depth model HTTP " + response.status);
  return InferenceSession.create(await response.arrayBuffer(), {
    executionProviders:["wasm"], graphOptimizationLevel:"all",
    enableCpuMemArena:false, enableMemPattern:false
  });
}

function pixels(bitmap) {
  const {width:w, height:h} = bitmap;
  const ctx = new OffscreenCanvas(w,h).getContext("2d", {willReadFrequently:true});
  ctx.fillStyle = "#808080";
  ctx.fillRect(0,0,w,h);
  ctx.drawImage(bitmap,0,0);
  const rgba = ctx.getImageData(0,0,w,h).data;
  const n = w*h, input = new Float32Array(3*n);
  for (let i=0; i<n; i++) {
    input[i] = (rgba[4*i]/255-.485)/.229;
    input[n+i] = (rgba[4*i+1]/255-.456)/.224;
    input[2*n+i] = (rgba[4*i+2]/255-.406)/.225;
  }
  return new Tensor("float32",input,[1,3,h,w]);
}

function disparity(values,w,h) {
  // Larger Depth Anything values are nearer. Saturate isolated outliers,
  // preserving the discontinuity between the silhouette and the backdrop.
  const sorted = values.slice().sort();
  const far = sorted[Math.floor(values.length*.02)];
  const near = sorted[Math.floor(values.length*.98)];
  if (!Number.isFinite(near-far) || near-far < Math.max(1e-5,Math.abs(near)*.015)) return null;
  const map = new Uint8Array(w*h);
  for (let i=0; i<map.length; i++) {
    const center = values[i];
    let sum = center*3, count = 3;
    if (i>=w && i<map.length-w && i%w!==0 && i%w!==w-1) {
      for (let y=-w;y<=w;y+=w) for (let x=-1;x<=1;x++) {
        const v = values[i+x+y];
        if (Math.abs(v-center) < (near-far)*.12) { sum+=v; count++; }
      }
    }
    map[i] = Math.round(255*Math.max(0,Math.min(1,(sum/count-far)/(near-far))));
  }
  return map;
}

self.onmessage = async ({data:{bitmap}}) => {
  let input, output;
  try {
    const {width,height} = bitmap;
    input=pixels(bitmap);
    bitmap.close();
    session ||= await loadModel();
    output=(await session.run({pixel_values:input})).predicted_depth;
    if (output.data.length!==width*height) throw new Error("Unexpected depth size");
    const map=disparity(output.data,width,height);
    self.postMessage({map,width,height},map ? [map.buffer] : []);
  } catch (err) {
    self.postMessage({error:String(err)});
  } finally {
    input?.dispose();
    output?.dispose();
  }
};
