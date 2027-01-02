import {fields,programs,versions} from "./model-kklt-data.js";

// An older host has no version field. Keep its original 1.6.4 contract.
// A current host explicitly sends "" if no compatible pack was verified.
const legacy="1.6.4",compiled=new Map();
export const kkltVersions=Object.keys(versions);
function indices(version){
  return Object.hasOwn(versions,version)?versions[version]:[];
}
export function kkltNamesFor(version=legacy){
  return indices(version).map(index=>programs[index][0]);
}
export const kkltNames=kkltNamesFor();

export function kkltProfile(name,game,version=legacy){
  if(game==="kks"||!name?.startsWith("KKLT/"))return;
  const index=indices(version).find(i=>programs[i][0]===name);
  if(index===undefined)return;
  if(compiled.has(index))return compiled.get(index);
  const [,queue,kind,keys]=programs[index];
  const defaults={},ranges={},textures=[],cubemaps=[],inherited=[],controls={};
  for(const id of keys){
    const [key,value,min,max,control]=fields[id];
    if(value===undefined)textures.push(key);
    else if(value==="cube")cubemaps.push(key);
    else if(Array.isArray(value)){
      defaults[key]=value;
      if(min===true)inherited.push(key);
    }else{
      defaults[key]=value;
      if(Number.isFinite(min)&&Number.isFinite(max))ranges[key]=[min,max];
      if(control)controls[key]=control;
    }
  }
  const profile={queue,kind,defaults,ranges,textures,cubemaps,inherited,controls};
  compiled.set(index,profile);
  return profile;
}
