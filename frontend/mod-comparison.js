// Both the repository workspace and the card preview use the same evidence,
// deep fingerprint protocol and checked archive operations.
window.modComparison = (() => {
  function askWorker(worker, data, seconds, signal) {
    return new Promise((resolve, reject) => {
      if (signal?.aborted) { reject(signal.reason); return; }
      const abort = () => finish(reject, signal.reason);
      const finish = (callback, value) => {
        clearTimeout(timer);
        signal?.removeEventListener("abort",abort);
        callback(value);
      };
      const timer = setTimeout(() => finish(reject,new Error("Unity 处理超时")), seconds);
      signal?.addEventListener("abort",abort,{ once:true });
      worker.onmessage = ({data}) => finish(resolve,data);
      worker.onerror = () => finish(reject,new Error("Unity 处理失败"));
      worker.postMessage(data,data.bytes ? [data.bytes] : []);
    });
  }

  let running = false;
  const deepMatch=record=>({digest:record.logical,size:record.size,stamp:record.stamp,objects:record.objects,total:record.uncompressed});
  async function compareUnity(api,files,signal) {
    if (running) throw new Error("上一次深度分析尚未结束，请稍后重试");
    running = true;
    try { return await analyze(api,files,signal); }
    finally { running = false; }
  }

  async function analyze(api,files,signal) {
    const records = await api.ModRepositoryFingerprints(files);
    try {
      for (const file of records) {
        signal.throwIfAborted();
        if (file.error) continue;
        const results = (file.entries || []).map((entry)=>[entry.name,entry.kind,entry.digest]);
        let objects = 0;
        try {
          for (const entry of file.bundles || []) {
            if (!entry.url) throw new Error("资源包超过分析上限");
            const worker = new Worker("vendor/modthumb/worker.js", {type:"module"});
            try {
              const timeout = 30_000 + Math.ceil(entry.size/(8*1024*1024))*1000;
              const result = await askWorker(worker,{url:entry.url,size:entry.size,mode:"fingerprint"},timeout,signal);
              if (!result?.digest) throw new Error(result?.error || `无法解析 ${entry.name}`);
              results.push([entry.name,"unity",result.digest]);
              objects += result.objects;
            } finally {worker.terminate();}
          }
          results.sort((a,b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
          const digest = await crypto.subtle.digest("SHA-256",new TextEncoder().encode(JSON.stringify(results)));
          file.logical = Array.from(new Uint8Array(digest),(value) => value.toString(16).padStart(2,"0")).join("");
          file.deep = file.logical;
          file.objects = objects;
          file.deepEntries=results;
        } catch (error) {
          if (signal.aborted) throw signal.reason;
          file.deepError = String(error?.message || error);
        }
      }
      signal.throwIfAborted();
      if (records.length===2&&records.every((record)=>record.logical)) {
        await api.ModRepositorySaveDeepComparison(files,records.map(deepMatch));
      }
      return records;
    } finally { await api.ModRepositoryFinishDeepComparison(); }
  }

  function deepEntrySummary(left,right) {
    const a=new Map(left.map(([name,kind,digest])=>[name,`${kind}:${digest}`]));
    const b=new Map(right.map(([name,kind,digest])=>[name,`${kind}:${digest}`]));
    let same=0,diff=0,onlyLeft=0,onlyRight=0;
    for (const [name,value] of a) {
      if (!b.has(name)) onlyLeft++;
      else if (b.get(name)===value) same++;
      else diff++;
    }
    for (const name of b.keys()) if (!a.has(name)) onlyRight++;
    return ` 条目一致 ${same}，差异 ${diff}，左侧独有 ${onlyLeft}，右侧独有 ${onlyRight}。`;
  }

  function comparisonReason(value) {
    const reason={identical_contents:"ZIP 条目一致",older_chalist_subset:"旧版本的 ChaList 条目被新版本包含",same_chalist_content_differs:"ChaList 相同，ZIP 内容有差异",different_chalist:"ChaList 条目有差异",content_unavailable:"无法读取候选内容",deep_logically_identical:"已缓存的深度指纹一致",deep_fingerprint_differs:"已缓存的深度指纹有差异"};
    return reason[value.reason]||"证据不足";
  }
  function describe(value) {
    const text=comparisonReason(value);
    return value.side?`${text}。建议归档${value.side==="left"?"左侧":"右侧"} Mod。`:`${text}，请手动核对。`;
  }

  function deepAdvice(result, previous) {
    const lists={leftList:previous.leftList,rightList:previous.rightList};
    if (result.length!==2 || !result.every(entry=>entry.logical)) {
      const failed=result.find(entry=>entry.deepError || entry.error);
      return {advice:lists,message:"深度分析未完成，"+(failed?.deepError || failed?.error || "请手动核对。")};
    }
    const [left,right]=result;
    const counts=deepEntrySummary(left.deepEntries,right.deepEntries);
    if (left.logical!==right.logical) return {advice:lists,message:"深度指纹有差异，请手动核对。"+counts};
    const side=left.size>right.size || left.size===right.size && left.uncompressed>right.uncompressed?"left":"right";
    const matches=result.map(deepMatch);
    return {advice:{...lists,side},matches,message:`深度指纹一致。建议归档${side==="left"?"左侧":"右侧"} Mod。${counts}`};
  }

  function archive(api,guid,pair,chosen,recommended,matches) {
    if (!recommended) return api.ModRepositoryArchiveDuplicate(guid,chosen.path);
    if (matches) return api.ModRepositoryArchiveDeepMatch(guid,...pair,...matches,chosen.path);
    return api.ModRepositoryArchiveRecommended(guid,...pair,chosen.path);
  }

  return {askWorker,compareUnity,describe,reason:comparisonReason,deepAdvice,archive};
})();
