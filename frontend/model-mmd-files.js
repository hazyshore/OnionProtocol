import {parseVmd} from "./model-vmd.js";

const media=/\.(vmd|mp3|wav|ogg|m4a|aac|flac)$/i;
const body=/^(?:上半身[23]?|下半身|首|頭|[左右](?:腕|肩|足|足IK|ひざ|ひじ|手首|足首))$/;
const morph=/^(?:あ|い|う|え|お|口開け|まばたき|瞬き|笑い|ウィンク|にやり|びっくり)$/;
const audioRank=["wav","flac","mp3","m4a","ogg","aac"];
const prop=/(?:扇子|雨伞|道具|小物|アクセサリ|prop\b)/i;
const limit=512;

// Capture entries during the drop event. Chromium returns directories in
// batches, so keep reading the same reader until it returns an empty batch.
export async function droppedFiles(entries,current){
  const files=[];
  let visited=0;
  async function visit(entry,path,depth){
    if(!current())return;
    if(++visited>20000||depth>32)throw Error("文件夹过大，请选择一首舞蹈所在的子文件夹");
    if(entry.isDirectory){
      const reader=entry.createReader();
      while(current()){
        const batch=await new Promise((ok,fail)=>reader.readEntries(ok,fail));
        if(!batch.length)break;
        for(const child of batch)await visit(child,path+entry.name+"/",depth+1);
      }
    }else if(entry.isFile&&media.test(entry.name)){
      if(files.length>=limit)throw Error("媒体文件过多，请选择单个舞蹈文件夹");
      const file=await new Promise((ok,fail)=>entry.file(ok,fail));
      files.push({file,path:path+file.name});
    }
  }
  for(const entry of entries)await visit(entry,"",0);
  return files;
}

function role(data,file){
  if(!data)return "music";
  const standard=[...data.bones.keys()].filter(name=>body.test(name));
  const facial=[...data.expressions.keys()].some(name=>morph.test(name));
  if(data.cameraCount&&!standard.length)return "shots";
  if(facial&&(!standard.length||standard.length<4&&/表情|口型|口形|lip|facial/i.test(file.name)))return "face";
  if(standard.length&&data.duration&&!prop.test(file.name))return "motion";
  if(data.cameraCount)return "shots";
  if(facial)return "face";
  return "";
}

export async function loadCandidate({file,path},slot,summary=false){
  const audio=!/\.vmd$/i.test(file.name);
  if(!media.test(file.name))throw Error("请选择 VMD 或音频文件");
  if(!file.size||file.size>(audio?256:64)*1024*1024)throw Error(audio?"音乐文件为空或超过 256 MB":"VMD 为空或超过 64 MB");
  const data=audio?null:parseVmd(await file.arrayBuffer(),summary);
  const kind=slot||role(data,file);
  if(kind==="motion"&&(!data?.duration||![...data.bones.keys()].some(n=>body.test(n))))throw Error("舞蹈 VMD 缺少标准人体骨骼或时长");
  if(kind==="shots"&&!data?.cameraCount)throw Error("所选 VMD 没有镜头轨道");
  if(kind==="face"&&!data?.expressions.size)throw Error("所选 VMD 没有表情轨道");
  if(kind==="music"&&!audio)throw Error("请选择音频文件");
  if(!kind)throw Error("没有识别到可用的人体动作、表情或镜头");
  return {file,path,data,kind,duration:kind==="shots"?data.cameraDuration:data?.duration||0};
}

const parent=item=>item.path.slice(0,item.path.lastIndexOf("/")+1);

function rank(item,motion,companions){
  const {file,path,kind,duration}=item;
  const parts=path.split("/");
  let score=-parts.length;
  if(kind==="motion")return score+(companions.get(parent(item))||0)+
    (/舞蹈|動作|动作|motion|dance/i.test(file.name)?5:0)+Math.min(duration/60,4);
  if(motion){
    if(parent(item)===parent(motion))score+=24;
    const peer=motion.path.split("/");
    for(let i=0;i<Math.min(parts.length,peer.length)-1&&parts[i]===peer[i];i++)score+=12;
    if(duration&&Math.abs(duration-motion.duration)<2)score+=10;
    const stem=motion.file.name.slice(0,-4).split(/[-_（(]/)[0];
    if(stem.length>1&&file.name.includes(stem))score+=6;
  }
  if(kind==="music")score-=audioRank.indexOf(file.name.split(".").pop().toLowerCase());
  return score;
}

export async function scanMmd(records,{slot,current=()=>true,progress=()=>{}}={}){
  const files=records.filter(r=>media.test(r.file.name));
  if(!files.length)throw Error("没有找到 VMD 或音乐文件");
  if(files.length>limit)throw Error("媒体文件过多，请选择单个舞蹈文件夹");
  const groups={},chosen={};
  let skipped=0,lastError;
  for(const [i,record] of files.entries()){
    if(!current())return null;
    progress(i+1,files.length);
    let item;
    try{item=await loadCandidate(record,files.length===1?slot:null,files.length>1);}
    catch(error){lastError=error;skipped++;continue;}
    if(!current())return null;
    const {data,...candidate}=item;
    (groups[item.kind]??=[]).push(candidate);
    if(files.length===1)chosen[item.kind]=item;
  }
  if(!Object.keys(groups).length)throw lastError||Error("没有可用的 MMD 文件");
  // When the selected root is a collection of songs, prefer a complete
  // set in one directory over an unrelated file simply named motion.vmd.
  const companions=new Map();
  for(const [kind,weight] of [["music",32],["shots",12]]){
    for(const dir of new Set((groups[kind]||[]).map(parent)))companions.set(dir,(companions.get(dir)||0)+weight);
  }
  for(const key of ["motion","shots","face","music"]){
    const options=groups[key];
    if(!options)continue;
    options.sort((a,b)=>rank(b,chosen.motion,companions)-rank(a,chosen.motion,companions)||a.path.localeCompare(b.path,"zh-CN",{numeric:true}));
    if(!chosen[key])chosen[key]=await loadCandidate(options[0],key);
    if(!current())return null;
  }
  return {groups,chosen,skipped};
}
