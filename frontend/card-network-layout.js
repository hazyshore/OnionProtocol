// The worker only receives compact GUID numbers and card positions in the
// current list. Keep the topology sparse even for ubiquitous dependencies.
self.onmessage=({data:{cards,token}})=>{
  const n=cards.length, lists=new Map();
  for(let i=0;i<n;i++){
    for(const key of cards[i].mods){
      if(!lists.has(key))lists.set(key,[]);
      lists.get(key).push(i);
    }
  }
  const edges=[], seen=new Set(), parent=Int32Array.from(cards,(_,i)=>i);
  function find(i){
    while(parent[i]!==i){parent[i]=parent[parent[i]];i=parent[i]}
    return i;
  }
  function join(a,b,weight){
    const key=Math.min(a,b)*n+Math.max(a,b);
    if(a===b || seen.has(key))return;
    seen.add(key);
    parent[find(a)]=find(b);
    edges.push({a,b,weight});
  }
  // Locally adjacent samples form strands through large Mod groups. Small
  // groups get all comparisons. Score overlap with inverse document frequency.
  const scores=new Float64Array(n), norm=new Float64Array(n);
  const offsets=new Map(), weights=new Map();
  for(const [m,ids] of lists){
    offsets.set(m,0);
    const w=.3+Math.log((n+1)/(1+ids.length));
    weights.set(m,w);
    for(const i of ids)norm[i]+=w;
  }
  for(let i=0;i<n;i++){
    const candidates=[];
    for(const m of cards[i].mods){
      const ids=lists.get(m),at=offsets.get(m),w=weights.get(m);
      offsets.set(m,at+1);
      const length=Math.min(20,ids.length-1);
      for(let k=1;k<=length;k++){
        const j=ids[(at+(k%2?1:-1)*Math.ceil(k/2)+ids.length)%ids.length];
        if(!scores[j])candidates.push(j);
        scores[j]+=w;
      }
    }
    for(const j of candidates)scores[j]/=Math.sqrt(norm[i]*norm[j]);
    candidates.sort((a,b)=>scores[b]-scores[a]);
    for(const j of candidates.slice(0,4))join(i,j,scores[j]);
    for(const j of candidates)scores[j]=0;
  }
  // Preserve every branch discovered by the breadth-first walk without
  // forcing all cards with a popular dependency to connect to one hub.
  for(let i=1;i<n;i++){
    const j=cards[i].parent;
    if(find(i)!==find(j))join(i,j,.22);
  }
  const points=relax(n,edges);
  self.postMessage({token,points,edges});
};

function relax(n,edges){
  // With only a few matches the center can eclipse an entire branch.
  // Start these cards on a shallow, staggered orbit with open sight lines.
  if(n<=11)return Array.from({length:n},(_,i)=>{
    if(!i)return {x:0,y:0,z:0};
    const angle=2*Math.PI*(i-1+(n%2 ? .5 : 0))/(n-1);
    return {x:.74*Math.cos(angle),y:.76*Math.sin(angle),z:.26*Math.sin(i*2.4)};
  });
  // Deterministic initial positions. Work entirely in three dimensions.
  let seed=317;
  const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
  const p=Array.from({length:n},()=>({x:rand()-.5,y:rand()-.5,z:rand()-.5,vx:0,vy:0,vz:0}));
  const samples=Math.min(n-1,240);
  const rest=.72/Math.cbrt(n);
  for(let t=0;t<110;t++){
    const speed=.9-.74*t/110;
    for(let i=0;i<n;i++){
      const a=p[i];
      let x=0,y=0,z=0;
      for(let k=1;k<=samples;k++){
        const b=p[(i+(samples===n-1?k:1+Math.floor(rand()*(n-1))))%n];
        const u=a.x-b.x,v=a.y-b.y,w=a.z-b.z;
        const d=u*u+v*v+w*w+.0008;
        const f=.0027/(samples*d*Math.sqrt(d));
        x+=u*f;y+=v*f;z+=w*f;
      }
      a.vx+=x-a.x*.003;a.vy+=y-a.y*.003;a.vz+=z-a.z*.003;
    }
    for(const edge of edges){
      const a=p[edge.a],b=p[edge.b],x=a.x-b.x,y=a.y-b.y,z=a.z-b.z;
      const d=Math.sqrt(x*x+y*y+z*z)+.0001;
      const f=(.014+edge.weight*.075)*(1-rest/d);
      a.vx-=x*f;a.vy-=y*f;a.vz-=z*f;
      b.vx+=x*f;b.vy+=y*f;b.vz+=z*f;
    }
    for(const a of p){
      const step=speed/Math.max(1,12*Math.hypot(a.vx,a.vy,a.vz));
      a.x+=step*a.vx;a.y+=step*a.vy;a.z+=step*a.vz;
      a.vx*=.65;a.vy*=.65;a.vz*=.65;
    }
  }
  // Ease long branches into view and anchor the starting card at the origin.
  const center=p[0];
  const lengths=p.map(a=>Math.hypot(a.x-center.x,a.y-center.y,a.z-center.z)).sort((a,b)=>a-b);
  const radius=lengths[Math.floor(n*.75)]||1;
  return p.map(a=>{
    const x=a.x-center.x,y=a.y-center.y,z=a.z-center.z;
    const d=Math.hypot(x,y,z)||1;
    const scale=Math.tanh(d/radius)/d;
    return {x:x*scale,y:y*scale,z:z*scale};
  });
}
