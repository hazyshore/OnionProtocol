// The navigation tripod uses Z up, X toward the front and Y to the right.
// Transform its unit vectors into the same camera space as the preview.
(()=>{
  const pole=Math.PI/2-.001;
  const views={side:[Math.PI/2,0],left:[-Math.PI/2,0],top:[0,pole],bottom:[0,-pole],front:[0,0],back:[Math.PI,0]};
  const axes=[["X","front","back"],["Y","side","left"],["Z","top","bottom"]];
  function project(yaw,pitch){
    const c=Math.cos(yaw),s=Math.sin(yaw),u=Math.cos(pitch),v=Math.sin(pitch);
    return [
      {x:-s,y:c*v,depth:c*u},
      {x:c,y:s*v,depth:s*u},
      {x:0,y:-u,depth:v}
    ];
  }
  function create(root,rotate){
    const handle=id=>root.querySelector('[data-view="'+id+'"]');
    const tripod=axes.map(([axis,plus,minus])=>({
      line:root.querySelector('span[data-axis="'+axis+'"]'),
      ends:[handle(plus),handle(minus)]
    }));
    let yaw,pitch,drag;
    function orient(a,b){
      if(a===yaw&&b===pitch)return;
      yaw=a;pitch=b;
      const basis=project(a,b);
      tripod.forEach(({ends,line},i)=>{
        const {x,y,depth}=basis[i];
        // Never normalize the projected length. The axis pointing at the
        // viewer foreshortens, and the near end occludes the far end.
        line.style.transform="rotate("+Math.atan2(y,x)+"rad) scaleX("+Math.hypot(x,y)+")";
        ends.forEach((button,index)=>{
          const sign=index?-1:1,z=sign*depth;
          button.style.transform="translate("+(sign*x*170)+"%,"+(sign*y*170)+"%) scale("+(1+z*.08)+")";
          button.style.zIndex=String(101+Math.round(z*100));
          const other=ends[1-index];
          const aligned=z>.99;
          const target=aligned?other.dataset.view:button.dataset.view;
          if(button.dataset.target!==target){
            button.dataset.target=target;
            button.title=button.getAttribute("aria-label")+(aligned?" · 点击切换到"+other.getAttribute("aria-label"):"");
            button.toggleAttribute("data-near",aligned);
          }
        });
      });
    }
    root.onpointerdown=e=>{
      if(!e.isPrimary||e.button!==0)return;
      drag={id:e.pointerId,x:e.clientX,y:e.clientY,turned:false};
      e.target.setPointerCapture(e.pointerId);
    };
    root.onpointermove=e=>{
      if(!drag||e.pointerId!==drag.id||!(e.buttons&1))return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(!drag.turned&&Math.hypot(dx,dy)<4)return;
      drag.turned=true;
      drag.x=e.clientX;drag.y=e.clientY;
      rotate(-dx*.018,dy*.015);
    };
    root.onpointercancel=()=>{drag=null;};
    root.addEventListener("click",e=>{
      if(e.detail&&drag?.turned){e.stopPropagation();e.preventDefault();}
      drag=null;
    },true);
    orient(0,0);
    return orient;
  }
  window.onionViewAxis={create,views,pole,project};
})();
