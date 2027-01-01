// Interpolate the final camera framing, after the drawer and portrait fit
// rules have run. The input orbit remains editable throughout the transition.
export function createFraming(){
  let current,goal,offset,last,elapsed,duration,dirty=false;
  // Pointer events can outnumber display refreshes. Only the last camera
  // position matters for the next render. Keep the lens and drawer fit.
  function drag({yaw,pitch,lift}){
    if(!goal)return;
    goal={...goal,yaw,pitch,lift};
    dirty=true;
  }
  function set(next,now,ms=0){
    dirty=false;
    if(!current||ms===0){
      offset=null;
      return current=goal=next;
    }
    if(ms>0&&Object.keys(next).some(key=>goal[key]!==next[key])){
      const angle=current.yaw-next.yaw;
      offset={
        yaw:Math.atan2(Math.sin(angle),Math.cos(angle)),
        pitch:current.pitch-next.pitch,lift:current.lift-next.lift,
        focus:current.focus-next.focus,fov:current.fov-next.fov,
        shift:current.shift-next.shift,zoom:Math.log(current.distance/next.distance)
      };
      last=now;
      elapsed=0;
      duration=ms;
    }
    // A direct drag, wheel or slider update changes the destination without
    // restarting the remaining displacement from the last menu interaction.
    goal=next;
    return sample(now);
  }
  function sample(now){
    dirty=false;
    if(!offset)return current=goal;
    // A large plugin list can consume several animation frames on first open.
    // Limit the catch-up step, but settle immediately after a background pause.
    const dt=Math.max(0,now-last);
    last=now;
    elapsed+=dt>500?dt:Math.min(dt,36);
    if(elapsed>=duration){
      offset=null;
      return current=goal;
    }
    const t=elapsed/duration;
    const remaining=(1-t)**3*(1+3*t);
    const value=k=>goal[k]+offset[k]*remaining;
    return current={
      yaw:value("yaw"),pitch:value("pitch"),lift:value("lift"),
      focus:value("focus"),fov:value("fov"),shift:value("shift"),
      distance:goal.distance*Math.exp(offset.zoom*remaining)
    };
  }
  return {set,sample,drag,get moving(){return dirty||!!offset;}};
}

// Deadlines follow the display timestamp. Carry fractional remainders
// across refreshes (90 FPS on a 144 Hz display) but never repay a stall
// with a burst of new frames. The caller advances motion by real elapsed time.
export function previewPacer(){
  let next,rate;
  return {
    reset(){next=undefined;},
    due(now,limit=0){
      if(!limit){next=undefined;return true;}
      const period=1000/limit;
      if(next===undefined||limit!==rate||now-next>=period)next=now;
      rate=limit;
      if(now+.2<next)return false;
      next+=period;
      return true;
    }
  };
}
