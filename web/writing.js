(function (root) {
  "use strict";
  const words = s => s.match(/[a-z]+(?:['’-][a-z]+)*/gi) || [];
  const label = {cet4:"四级",cet6:"六级",kaoyan:"考研",writing:"写作",translation:"翻译",small:"小作文"};
  function check(text, task, guide) {
    const tokens = words(text.toLowerCase()), n = tokens.length;
    const sentences = text.split(/[.!?。！？]+/).filter(s => s.trim());
    const sizes = sentences.map(s => words(s).length);
    const ref = words(task.reference || "").length;
    const target = task.type === "translation" ? ref ? [Math.floor(ref*.8),Math.ceil(ref*1.2)] : null :
      task.taskType === "small" ? [100,100] : task.exam === "kaoyan" ? [160,200] : task.exam === "cet4" ? [120,180] : [150,200];
    const notes = [], counts = new Map();
    for (const w of tokens) if (!guide.stop.includes(w)) counts.set(w,(counts.get(w)||0)+1);
    for (const [w,c] of counts) if (c>=3 && c*40>=n) notes.push(`${w} 重复 ${c} 次，试试 ${guide.replace[w] || "同义改写或代词"}`);
    if (sizes.filter(x=>x>0&&x<6).length*2>sizes.length) notes.push("短句偏多，可合并相关信息");
    if (sizes.filter(x=>x>30).length*3>sizes.length) notes.push("长句偏多，尝试拆分");
    if (/[a-z][,.!?;:][a-z]|\s+[,.;!?]/i.test(text)) notes.push("检查标点前后的空格");
    if (/(^|[.!?]\s*)\s*[a-z]/.test(text)) notes.push("句首请大写");
    const count=sentences.length;
    return {n,target,notes,summary:`${n} 词 · ${text.split(/\n+/).filter(s=>s.trim()).length} 段 · ${count} 句 · 平均 ${(n/Math.max(1,count)).toFixed(1)} 词/句`};
  }

  // Linear memory word diff. Split at the best common subsequence boundary.
  function diff(left,right) {
    function lengths(a,b) {
      const d=new Uint32Array(b.length+1);
      for(const w of a) {
        let last=0;
        b.forEach((x,i)=>{const v=d[i+1]; d[i+1]=x===w?last+1:Math.max(v,d[i]);last=v;});
      }
      return d;
    }
    function walk(a,b) {
      if (!a.length) return b.map(w=>["+",w]);
      if (!b.length) return a.map(w=>["-",w]);
      if(a.length===1) {
        const j=b.indexOf(a[0]);
        return j<0?[["-",a[0]],...walk([],b)]:b.map((w,i)=>[i===j?"":"+",w]);
      }
      const m=a.length>>1, l=lengths(a.slice(0,m),b), r=lengths(a.slice(m).reverse(),b.slice().reverse());
      let k=0;
      for(let i=1;i<=b.length;i++) if(l[i]+r[b.length-i]>l[k]+r[b.length-k]) k=i;
      return walk(a.slice(0,m),b.slice(0,k)).concat(walk(a.slice(m),b.slice(k)));
    }
    return walk(left.match(/\S+/g)||[],right.match(/\S+/g)||[]);
  }
  function stats(rows) {
    const drafts=rows.filter(r=>r.draft.trim()), scores=drafts.filter(r=>Number.isFinite(r.selfScore)).sort((a,b)=>b.updated_at-a.updated_at).slice(0,10);
    return `练习 ${drafts.length} 篇　近十篇均分 ${scores.length?(scores.reduce((n,r)=>n+r.selfScore,0)/scores.length).toFixed(1):"—"}　累计 ${drafts.reduce((n,r)=>n+words(r.draft).length,0)} 词`;
  }
  let interval, generation=0;
  function stop(){clearInterval(interval);generation++;}
  async function render(container, {state,saveState,scheduleSave,mergeSavedProgress,openAssistant,escapeHtml:e,showToast}) {
    const token=++generation;
    container.innerHTML='<section class="card">正在打开写译工坊…</section>';
    let guide, tasks;
    try {
      [guide,tasks]=await Promise.all(["guide","tasks"].map(s=>fetch("./writing-"+s+".json").then(r=>r.json())));
    } catch {
      if(token===generation) container.textContent="本地资源未就绪，请联网后重开写译专项。";
      return;
    }
    if(token!==generation)return;
    container.innerHTML='<div class="ws"></div>';
    const host=container.firstElementChild, find=id=>host.querySelector("#ws-"+id);
    const rows=()=>state.webRecords.compositions;
    const get=t=>rows().find(r=>r.uid===t.uid&&r.paper_key===t.paper_key);
    const opts=values=>values.map(v=>`<option value="${e(String(v))}">${e(label[v]||String(v))}</option>`).join("");
    const types=["writing","translation"], exams=["cet4","cet6","kaoyan"];
    const filters=["","","",""];
    const status=r=>r?.selfScore!=null?"已自评":r?.draft?"草稿":"未写";
    function catalog() {
      clearInterval(interval);
      saveState();
      const custom=rows().filter(r=>r.customPrompt).map(r=>({...r,title:"自拟题目",prompt:r.customPrompt,images:[],reference:""}));
      const all=custom.concat(tasks);
      host.innerHTML=`<h1>写译工坊</h1><p>${stats(rows())}</p>
        <section class="card"><div class="ws-bar">${[exams,types,[...new Set(tasks.map(t=>t.year))].sort().reverse(),["未写","草稿","已自评"]].map((v,i)=>`<select aria-label="${["考试","题型","年份","状态"][i]}"><option value="">${["全部考试","全部题型","全部年份","全部状态"][i]}</option>${opts(v)}</select>`).join("")}
        <button id="ws-random">随机抽一题</button><button id="ws-new">自定义题目</button></div>
        <form id="ws-form" hidden><p>按当前考试与题型创建，未选时默认四级写作。</p><textarea required placeholder="输入题目或待翻译原文"></textarea><button>开始练习</button></form></section>
        <p id="ws-count"></p><div class="ws-list"></div>`;
      let selected;
      function refresh() {
        selected=all.filter(t=>[t.exam,t.type,t.year,status(get(t))].every((v,i)=>!filters[i]||v===filters[i]));
        find("count").textContent=`共 ${selected.length} 题`;
        find("random").disabled=!selected.length;
        const list=host.querySelector(".ws-list");
        list.innerHTML=selected.map(t=>`<button class="card">${e(t.title)} · ${e(label[t.taskType]||label[t.type])}　${status(get(t))}<small>${e(t.prompt.slice(0,110))}</small></button>`).join("");
        [...list.children].forEach((b,i)=>b.onclick=()=>edit(selected[i]));
      }
      host.querySelectorAll("select").forEach((s,i)=>{s.value=filters[i];s.onchange=()=>{filters[i]=s.value;refresh();};});
      refresh();
      find("random").onclick=()=>edit(selected[Math.floor(Math.random()*selected.length)]);
      find("new").onclick=()=>find("form").hidden=!find("form").hidden;
      find("form").onsubmit=ev=>{
        ev.preventDefault();
        const prompt=ev.target.querySelector("textarea").value.trim();
        if(prompt)edit({title:"自拟题目",paper_key:"custom",uid:"custom-"+crypto.randomUUID(),exam:filters[0]||"cet4",type:filters[1]||"writing",prompt,customPrompt:prompt,reference:"",images:[]});
      };
    }
    function edit(t) {
      const {uid,paper_key,type,exam,customPrompt}=t;
      const initial={uid,paper_key,type,exam,taskType:t.taskType||type,...(customPrompt?{customPrompt}:{}),draft:"",ai_feedback:"",rubric_checks:[]};
      const read=()=>get(t)||initial;
      function save(patch, deferred=false) {
        mergeSavedProgress();
        const r=read(), index=rows().indexOf(r);
        const value={...r,...patch,updated_at:Math.max(Date.now()/1000,r.updated_at+.001||0)};
        if(index<0)rows().push(value);else rows()[index]=value;
        if(deferred)scheduleSave();else saveState();
      }
      if(customPrompt&&!get(t))save({});
      host.innerHTML=`<div class="ws-bar"><button id="ws-back">← 写译专项</button><strong>${e(t.title)} · ${label[type]}</strong>
        <span id="ws-time"></span><button id="ws-start">开始计时</button><button id="ws-reset">重置</button></div>
        <div class="ws-split"><section class="card"><h2>${type==="writing"?"写作题目":"翻译原文"}</h2><p class="ws-pre">${e(t.prompt)}</p>
        ${t.images.map(src=>`<img src="${e(src)}" alt="原卷题图">`).join("")}
        <details id="ws-bank"><summary>高分表达与句型</summary><div class="ws-bar"><input placeholder="搜索英文或中文"><select><option value="">全部分类</option>${opts([...new Set(guide.phrases.map(p=>p.group))])}</select></div><div id="ws-phrases"></div></details></section>
        <section class="card"><div class="ws-bar"><h2>我的习作</h2><span id="ws-count"></span></div><progress></progress>
        <textarea id="ws-editor" placeholder="写下第一句…" aria-label="我的习作"></textarea><div class="ws-bar"><button id="ws-finish">完成与复盘</button><button id="ws-version">保存稿件</button><button id="ws-ai">AI 精批</button></div></section></div>
        <section class="card" id="ws-review" hidden></section>`;
      host.scrollIntoView({block:"start"});
      find("back").onclick=catalog;
      host.querySelectorAll("img").forEach(img=>img.onclick=()=>{const d=document.createElement("dialog");d.append(img.cloneNode());host.append(d);d.onclick=()=>d.remove();d.showModal();});
      const draft=find("editor"), report=()=>check(draft.value,t,guide);
      draft.value=read().draft;
      function update(){
        const {n,target}=report(), bar=host.querySelector("progress");
        find("count").textContent=target?`${n} 词 · 目标 ${target.join("–")}${n>target[1]?" · 超出建议范围":""}`:`${n} 词 · 按原文完整表达`;
        bar.hidden=!target;
        if(target){bar.max=target[1];bar.value=n;}
      }
      draft.oninput=()=>{save({draft:draft.value,ai_feedback:""},true);update();find("review").hidden=true;};
      update();
      let duration=read().durationSec||0;
      function clock(){const v=Math.max(0,1800-duration);find("start").disabled=!v;find("time").textContent=Math.floor(v/60)+":"+String(v%60).padStart(2,"0");}
      function pause(){clearInterval(interval);interval=null;find("start").textContent="开始计时";}
      pause();clock();
      find("start").onclick=()=>{if(interval)return pause();find("start").textContent="暂停";interval=setInterval(()=>{save({durationSec:++duration});clock();if(duration>=1800)pause();},1000);};
      find("reset").onclick=()=>{pause();duration=0;save({durationSec:0});clock();};
      const query=host.querySelector("input"), group=host.querySelector("select");
      function phrases(){
        const list=guide.phrases.filter(p=>p.exams.includes(exam)&&(!group.value||p.group===group.value)&&(p.en+p.zh).toLowerCase().includes(query.value.toLowerCase()));
        find("phrases").innerHTML=list.map(p=>`<button>${e(p.en)} · ${e(p.zh)}<small>${e(p.example)}</small></button>`).join("");
        [...find("phrases").children].forEach((b,i)=>b.onclick=()=>{draft.setRangeText(list[i].en+" ",draft.selectionStart,draft.selectionEnd,"end");draft.focus();draft.oninput();});
      }
      query.oninput=group.onchange=phrases;phrases();
      find("ai").onclick=()=>{
        const text=draft.value;
        if(!text.trim())return showToast("请先写下习作");
        openAssistant("composition",paper_key,"请按审题、结构、词汇、句式、语法分项评分，给出逐句纠错、理由和润色全文。\n"+t.prompt+"\n"+text,{auto:true,feedback:reply=>{if(read().draft===text)save({ai_feedback:reply});}});
      };
      find("version").onclick=()=>{
        if(!draft.value.trim())return showToast("请先写下习作");
        const revisions=[...(read().revisions||[]),{text:draft.value,at:Date.now()/1000}];
        save({revisions});showToast("已保存 v"+revisions.length);
        if(!find("review").hidden)review();
      };
      find("finish").onclick=()=>{if(!draft.value.trim())return showToast("请先写下习作");pause();save({completed_at:Date.now()/1000});review();};
      function review(){
        const r=read(), box=find("review"), result=report(), rev=r.revisions||[];
        box.hidden=false;
        box.innerHTML=`<h2>离线自检</h2>${e(result.summary)}<p>${e(result.notes.join(" · ")||"未见明显格式问题")}</p>
        <div class="ws-split"><div><h3>当前稿</h3><p class="ws-pre">${e(r.draft)}</p></div><div><h3>参考作答</h3><p id="ws-ref" class="ws-pre">${e(t.reference||"暂无参考作答")}</p><button id="ws-collect">划词查义并收藏</button></div></div>
        <h3>五维自评</h3><div class="ws-bar">${guide.dimensions.map((d,i)=>`<label>${d} <select class="ws-score">${opts([0,1,2,3])}</select></label>`).join("")}<b id="ws-sum"></b><button id="ws-rate">记录自评</button></div>
        <p id="ws-history"></p><textarea id="ws-note" placeholder="复盘笔记">${e(r.reflection||"")}</textarea>
        <h3>修订对比</h3>${rev.length<2?"保存两稿后可比较增删":['from','to'].map(k=>`<select id="ws-${k}">${rev.map((_,i)=>`<option value="${i}">${i?"润色稿":"初稿"} v${i+1}</option>`).join("")}</select>`).join("")}<p id="ws-diff"></p><p class="ws-pre">${e(r.ai_feedback)}</p>`;
        const scores=[...box.querySelectorAll(".ws-score")], rubric=()=>scores.map(s=>+s.value), total=()=>rubric().reduce((a,b)=>a+b,0);
        const sum=()=>find("sum").textContent=total()+" / 15";
        scores.forEach((s,i)=>{s.value=r.rubric?.[i]||0;s.onchange=sum;});sum();
        const history=()=>find("history").textContent="历史趋势　"+(read().scoreHistory||[]).map(v=>"▁▂▃▄▅▆▇█"[v>>1]+v).join(" ");
        history();
        find("rate").onclick=()=>{save({rubric:rubric(),selfScore:total(),scoreHistory:[...(read().scoreHistory||[]),total()]});history();};
        find("note").oninput=ev=>save({reflection:ev.target.value},true);
        find("collect").onmousedown=ev=>ev.preventDefault();
        find("collect").onclick=async()=>{
          const selection=getSelection();
          const term=find("ref").contains(selection.anchorNode)?selection.toString().trim():"";
          if(!/^[A-Za-z' -]{1,160}$/.test(term))return showToast("先选中参考作答中的英文");
          const hit=await root.VerbaDicts.lookupLocalTerm(term,state.snapshot.vocabulary,()=>{});
          const meaning=prompt(term,hit?.meaning||"");
          if(meaning!==null){root.VerbaVocabPage.addWords(state.snapshot.vocabulary,[{term,meaning,contexts:[{paper_key,uid,title:t.title,sentence:t.reference.slice(0,500)}]}]);saveState();}
        };
        if(rev.length>=2){
          const a=find("from"),b=find("to");b.value=rev.length-1;
          a.onchange=b.onchange=()=>find("diff").innerHTML=diff(rev[a.value].text,rev[b.value].text).map(([op,w])=>op==="+"?`<ins>+${e(w)}</ins>`:op?`<del>−${e(w)}</del>`:e(w)).join(" ");
          a.onchange();
        }
        box.scrollIntoView();
      }
    }
    catalog();
  }
  root.Writing={check,diff,stats,render,stop};
})(globalThis);
