// Only visible tiles own controls. The event handler reads the current slot
// at click time because virtual rows are recycled while scrolling.
window.createCardRatings = function({get,save,filter}) {
  const menu=get("rb-rating-menu"), trigger=get("rb-rating-filter");
  const preview=get("cf-rating-stars"), caption=get("cf-rating-label");
  let writes=Promise.resolve();
  function rate(card,value){
    // Serialize rapid edits, retaining the ID even if the arrow keys change cards.
    writes=writes.then(()=>save(card,value)).catch(error=>{
      const text=error?.message||String(error);
      if(get("rb-focus").open && preview.dataset.ratingCard===card.id){
        caption.textContent="保存失败";
        caption.title=text;
      }
      get("rb-feedback").textContent="评分保存失败 · "+text;
    });
  }
  function create(current,host=document.createElement("div")){
    host.className="rb-rating-stars";
    host.setAttribute("role","group");
    for(let n=1;n<=5;n++){
      const button=document.createElement("button");
      button.type="button";
      button.textContent="★";
      button.ariaLabel=n+" 星";
      button.onclick=event=>{
        event.stopPropagation();
        const card=current();
        if(card && event.detail<2)rate(card,card.rating===n?0:n);
      };
      host.append(button);
    }
    return host;
  }
  function paint(host,card){
    const value=card.rating||0;
    host.dataset.value=value;
    const label=value?value+" 星":"未评分";
    host.setAttribute("aria-label",card.name+" · "+label);
    if(host===preview){
      host.dataset.ratingCard=card.id;
      caption.textContent=label;
      caption.title="按 1–5 评分，再次点击当前星级可清除";
    }
    for(let i=0;i<5;i++){
      const star=host.children[i], selected=i+1===value;
      star.classList.toggle("filled",i<value);
      star.setAttribute("aria-pressed",String(selected));
      star.title=selected?"清除评分":"评为 "+(i+1)+" 星";
    }
  }

  const labels={"":"全部评分","0":"未评分","1+":"已评分"};
  const label=value=>labels[value] || (value.endsWith("+")?value[0]+" 星及以上":value+" 星");
  function option(container,value,display=label(value)){
    const button=document.createElement("button");
    button.type="button";
    button.dataset.rating=value;
    button.textContent=display;
    button.ariaLabel=button.title=label(value);
    button.onclick=()=>{
      menu.hidePopover();
      filter(value);
    };
    container.append(button);
  }
  for(const value of ["","0","1+"])option(menu,value);
  for(const [title,suffix] of [["指定星级",""],["至少","+"]]){
    const heading=document.createElement("div"), row=document.createElement("div");
    heading.className="rb-rating-heading";
    heading.textContent=title;
    row.className="rb-rating-levels";
    // 1+ and 5+ already appear as “已评分” and “5 星”.
    for(const n of suffix?[2,3,4]:[1,2,3,4,5]){
      const value=n+suffix;
      option(row,value,n+"★");
    }
    menu.append(heading,row);
  }
  function renderFilter(value){
    const title=get("rb-rating-label");
    trigger.setAttribute("aria-pressed",String(!!value));
    trigger.ariaLabel=trigger.title=value?"按评分筛选 · "+label(value):"按评分筛选";
    title.textContent=value?(labels[value]||value):"评分";
    for(const item of menu.querySelectorAll("button"))item.setAttribute("aria-pressed",String(item.dataset.rating===value));
  }
  return {rate,create,paint,renderFilter,label};
};
