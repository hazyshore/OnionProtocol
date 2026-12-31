// Recover a failed load without taking ownership of an active viewer or
// drafts. The caller also checks its card ticket before retrying.
window.onionPreviewRecovery=(api,get,page)=>{
  const panel=get("root-repair"),issues=get("root-issues"),result=get("root-result");
  const actions=panel.querySelector(".model-root-actions");
  let retry=null,revision=0,changed=false;
  function resume(){
    if(!retry||page.hidden)return;
    const run=retry;
    clear();
    return run();
  }
  const finder=window.onionGameSearch(get("root-finder"),"model",resume);
  function clear(){
    revision++;
    retry=null;changed=false;
    finder.hide();
    panel.hidden=true;
    actions.inert=false;
    issues.replaceChildren();
    result.textContent="";
  }
  async function choose(exe){
    const request=++revision;
    finder.hide();
    actions.inert=true;
    result.textContent="";
    try{
      const path=await api.ChooseGamePath("",exe);
      if(!path||request!==revision||page.hidden)return;
      const item=await api.InspectGamePath("",path);
      if(request!==revision||page.hidden)return;
      if(item.adjusted){
        finder.suggest([item],"所选文件夹位于游戏目录内。请确认是否使用下方的上级目录。");
      }else{
        await finder.use(item);
      }
    }catch(e){
      if(request===revision)result.textContent=String(e?.message||e);
    }finally{if(request===revision)actions.inert=false}
  }
  function show(error,run){
    clear();
    retry=run;
    panel.hidden=false;
    const configured=error.roots.length>0;
    get("heading").textContent=configured?"游戏目录不可用":"请先选择游戏目录";
    get("hint").textContent="配置 KK 或 KKS 中的任意一个即可。目录可用后会继续载入这张角色卡。";
    get("root-select").textContent=configured?"重新选择目录":"选择游戏目录";
    for(const item of error.roots){
      const row=document.createElement("div"),name=document.createElement("strong");
      const path=document.createElement("code"),problem=document.createElement("span");
      name.textContent=item.game.toUpperCase();
      path.dataset.onionLiteral="";
      path.textContent=item.path;
      problem.textContent=item.problem;
      row.append(name,path,problem);issues.append(row);
    }
    const request=revision;
    api.GamePathSuggestions?.().then(matches=>{
      if(request===revision&&!page.hidden)finder.suggest(matches,"根据已保存的游戏、Mod 或角色卡路径找到以下目录。请确认后使用。");
    }).catch(()=>{}); // Manual selection remains available on disconnected drives.
  }
  get("root-select").onclick=()=>choose(false);
  get("root-exe").onclick=()=>choose(true);
  get("root-find").onclick=()=>{revision++;result.textContent="";finder.show(true)};
  get("root-retry").onclick=resume;
  window.addEventListener("onion:game-installed",({detail})=>{
    if(retry&&detail!=="model")changed=true;
  });
  window.addEventListener("onion:page",()=>{
    if(!page.hidden&&changed)void resume();
  });
  return {clear,show};
};
