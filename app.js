const $=id=>document.getElementById(id);let P=null,selected=null,chosen=new Set(),dirty=false,globalTime=0,playing=false,lastJob=false,drag=null,pendingMutations=0,activeJob=null,startingJob=false;let timelineZoom=1,pixelsPerSecond=30,dismissedJob=null;
let activeVideo=$('video'),standbyVideo=$('videoStandby'),studioHealth=null,lastStatusSnapshot=null,previewRafId=0,lastCaptionRenderKey='';
const proxyFailed=new Set(),layerNodeMap=new Map(),loadedFontFamilies=new Set(['Hacen Beirut','Alexandria']);
let dynamicFontCatalog=[];
const STRUCTURED_CARD_TYPES=new Set(['calloutFrame','glassStat','rtlChecklist','lowerThird','stackTag','progressBar','depthTitle','glassArch','paperQuote','hairlineFrame','deviceMockup']);
const ARABIC_CHAR_RE=/[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/;
const LTR_ATOM_SRC='(?:(?:(?<![A-Za-z0-9/])[<>]=?|[~≈±+\\-$€£¥])?\\d+(?:[.,:/@xX\\-]\\d+)*(?:[A-Za-z](?:[A-Za-z0-9./+-]*[A-Za-z0-9])?|[%$€£¥×°+])?|[A-Za-z][A-Za-z0-9]*(?:[._/\'’+@\\-][A-Za-z0-9]+)*\\+*)';
const LTR_BIDI_RE=new RegExp(`(?<![A-Za-z0-9])(${LTR_ATOM_SRC}(?:(?:[ \\t]+|[ \\t]*[→←\\-–—/×@][ \\t]*)${LTR_ATOM_SRC})*)(?![A-Za-z0-9])`,'g');
const SAFE_CSS_COLOR_RE=/^(?:#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+|1\.0+))?\s*\)|transparent)$/i;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function safeCssColor(val,fallback){
 if(typeof val!=='string')return fallback;
 const s=val.trim();
 return SAFE_CSS_COLOR_RE.test(s)?s:fallback;
}
function clampCardNum(val,min,max,fallback){
 const n=Number(val);
 return Number.isFinite(n)?Math.max(min,Math.min(max,n)):fallback;
}
function makeCardEl(tag,cls){
 const el=document.createElement(tag);
 if(cls)el.className=cls;
 return el;
}
function appendTextLines(parent,text){
 const lines=String(text??'').split('\n');
 lines.forEach((line,idx)=>{
  if(idx>0)parent.append(document.createElement('br'));
  if(line){
   if(typeof document.createTextNode==='function')parent.append(document.createTextNode(line));
   else{const sp=document.createElement('span');sp.textContent=line;parent.append(sp);}
  }
 });
}
function appendBidiNodes(parent,raw){
 const str=String(raw??'');
 if(!str)return;
 for(const part of str.split(/(<bdi\b[^>]*>.*?<\/bdi>)/gi)){
  if(!part)continue;
  const m=part.match(/^<bdi\b[^>]*>(.*?)<\/bdi>$/i);
  if(m){
   const bdi=makeCardEl('bdi','bdi-ltr');bdi.dir='ltr';bdi.textContent=m[1];parent.append(bdi);
   continue;
  }
  let last=0;
  LTR_BIDI_RE.lastIndex=0;
  for(const hit of part.matchAll(LTR_BIDI_RE)){
   appendTextLines(parent,part.slice(last,hit.index));
   const bdi=makeCardEl('bdi','bdi-ltr');bdi.dir='ltr';bdi.textContent=hit[0];parent.append(bdi);
   last=hit.index+hit[0].length;
  }
  appendTextLines(parent,part.slice(last));
 }
}
function resolveDeviceImageUrl(l){
 if(l?.asset&&P?.id&&/^[A-Za-z0-9_-]{1,64}$/.test(String(l.asset))){
  return `/overlay-media/${encodeURIComponent(P.id)}/${encodeURIComponent(l.asset)}`;
 }
 const raw=typeof l?.imagePath==='string'?l.imagePath.trim():'';
 if(!raw)return '';
 const matched=(P?.overlay_assets||[]).find(a=>a&&(a.path===raw||a.name===raw||raw.endsWith('/'+a.name)));
 if(matched&&P?.id)return `/overlay-media/${encodeURIComponent(P.id)}/${encodeURIComponent(matched.id)}`;
 if(/^\/(?:overlay-media|style-extract|preflight)\/[A-Za-z0-9._/%-]+$/.test(raw))return raw;
 if(/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(raw))return raw;
 return '';
}
function wrapBidiRtlHtml(raw){
 const str=String(raw??'');
 if(!str)return '';
 return str.split(/(<bdi\b[^>]*>.*?<\/bdi>)/gi).map(part=>{
  const m=part.match(/^<bdi\b[^>]*>(.*?)<\/bdi>$/i);
  if(m)return `<bdi dir="ltr" class="bdi-ltr">${esc(m[1])}</bdi>`;
  let out='',last=0;
  LTR_BIDI_RE.lastIndex=0;
  for(const hit of part.matchAll(LTR_BIDI_RE)){
   out+=esc(part.slice(last,hit.index)).replace(/\n/g,'<br>');
   out+=`<bdi dir="ltr" class="bdi-ltr">${esc(hit[0])}</bdi>`;
   last=hit.index+hit[0].length;
  }
  out+=esc(part.slice(last)).replace(/\n/g,'<br>');
  return out;
 }).join('');
}
function mediaUrlForAsset(pid,aid){return proxyFailed.has(`${pid}/${aid}`)?`/media/${pid}/${aid}`:`/api/proxy/${pid}/${aid}`}
function pauseAllPreviewVideos(){activeVideo?.pause();standbyVideo?.pause();$('voicePreview')?.pause()}
function resetPreviewVideos(){
 pauseAllPreviewVideos();
 for(const v of [activeVideo,standbyVideo].filter(Boolean)){
  v.removeAttribute('src');v.load?.();
  delete v.dataset.clip;delete v.dataset.seek;delete v.dataset.asset;delete v.dataset.pid;delete v.dataset.fallbackUrl;delete v.dataset.speechEnd;delete v.dataset.speechPlay;delete v.dataset.resumePlay;
  v.style.transform='';v.style.transformOrigin='50% 50%';v.playbackRate=1;v.controls=false;
 }
 if(activeVideo&&standbyVideo){
  activeVideo.id='video';activeVideo.classList.add('video-active');activeVideo.classList.remove('video-standby');activeVideo.removeAttribute('aria-hidden');
  standbyVideo.id='videoStandby';standbyVideo.classList.add('video-standby');standbyVideo.classList.remove('video-active');standbyVideo.setAttribute('aria-hidden','true');
 }
 lastCaptionRenderKey='';
 const cap=$('captionTrackPreview');if(cap){cap.hidden=true;cap.textContent='';}
}
function swapPreviewVideos(){
 if(!activeVideo||!standbyVideo)return;
 const prev=activeVideo,next=standbyVideo;
 prev.pause();prev.controls=false;prev.classList.remove('video-active');prev.classList.add('video-standby');prev.setAttribute('aria-hidden','true');prev.style.transform='';
 next.classList.remove('video-standby');next.classList.add('video-active');next.removeAttribute('aria-hidden');
 prev.id='videoStandby';next.id='video';
 activeVideo=next;standbyVideo=prev;
}
function preloadNextClip(clipIndex){
 if(!P||!standbyVideo||clipIndex<0||clipIndex+1>=P.timeline.length)return;
 const next=P.timeline[clipIndex+1],url=mediaUrlForAsset(P.id,next.asset);
 if(standbyVideo.dataset.clip===next.id&&standbyVideo.getAttribute('src')===url&&Math.abs(Number(standbyVideo.dataset.seek)-next.start)<.02)return;
 standbyVideo.pause();standbyVideo.muted=true;standbyVideo.controls=false;
 standbyVideo.dataset.clip=next.id;standbyVideo.dataset.asset=next.asset;standbyVideo.dataset.pid=P.id;
 standbyVideo.dataset.fallbackUrl=`/media/${P.id}/${next.asset}`;standbyVideo.dataset.seek=String(next.start);
 standbyVideo.style.transform='';
 if(standbyVideo.getAttribute('src')!==url){standbyVideo.src=url;standbyVideo.load?.();}
 else if(standbyVideo.readyState>=1){standbyVideo.currentTime=next.start;}
}
function applyClipCamera(videoEl,clip,localTime,clipIdx=0){
 if(!videoEl)return;
 const cam=clip?.camera;
 if(!cam||!cam.mode||cam.mode==='static'||cam.mode==='none'){
  if(videoEl.style.transform){videoEl.style.transform='';videoEl.style.transformOrigin='50% 50%';}
  return;
 }
 const mode=cam.mode;
 const rawAx=Number.isFinite(Number(cam.anchorX))?Number(cam.anchorX):50;
 const rawAy=Number.isFinite(Number(cam.anchorY))?Number(cam.anchorY):38;
 const normFrac=rawAx>=0&&rawAx<=1&&rawAy>=0&&rawAy<=1;
 const ax=Math.max(0,Math.min(100,normFrac?rawAx*100:rawAx));
 const ay=Math.max(0,Math.min(100,normFrac?rawAy*100:rawAy));
 const dur=Math.max(.25,(clip.end-clip.start));
 const t=Math.max(0,Number(localTime)||0);
 const u=Math.max(0,Math.min(1,t/dur));
 const easeOut=1-Math.pow(1-u,3);
 let scale=1,txPct=0,tyPct=0;
 if(mode==='punchIn'){
  const targetScale=Math.max(1.01,Math.min(1.6,Number(cam.scale)||1.12));
  if(cam.at!=null){
   const startAt=Math.max(0,Number(cam.at)||0);
   const hold=cam.hold!=null?Math.max(.1,Number(cam.hold)):dur;
   const inWindow=t>=startAt&&t<=startAt+hold;
   if(inWindow){
    const k=Math.max(0,Math.min(1,(t-startAt)/.12));
    scale=1+(targetScale-1)*(1-Math.pow(1-k,3));
   }else scale=1;
  }else scale=targetScale;
 }else if(mode==='pushIn'){
  const s0=1.02,s1=Math.max(1.04,Math.min(1.35,Number(cam.scale)||1.08));
  scale=s0+(s1-s0)*easeOut;
 }else if(mode==='pullOut'){
  const s0=Math.max(1.04,Math.min(1.35,Number(cam.scale)||1.08)),s1=1.02;
  scale=s0-(s0-s1)*easeOut;
 }else if(mode==='handheld'){
  scale=Math.max(1.03,Math.min(1.25,Number(cam.scale)||1.04));
 }
 const rawAmp=Number(cam.driftAmp??(mode==='handheld'?.35:0));
 if(rawAmp>0){
  const ampPct=rawAmp>.05?rawAmp:rawAmp*100;
  const hz=Number(cam.driftHz)||.28;
  const seed=(clipIdx||0)+1;
  const f1=Math.PI*2*hz,f2=Math.PI*2*(hz*3.0357);
  const p1=(seed*1.37+.4)%(Math.PI*2),p2=(seed*2.19+1.1)%(Math.PI*2),p3=(seed*3.07+2.3)%(Math.PI*2);
  txPct=ampPct*(.78*Math.sin(f1*t+p1)+.22*Math.sin(f2*t+p2));
  tyPct=ampPct*(.78*Math.sin(f1*.873*t+p2)+.22*Math.cos(f2*1.117*t+p3));
 }
 const origin=`${ax.toFixed(1)}% ${ay.toFixed(1)}%`;
 const tf=`scale(${scale.toFixed(4)}) translate(${txPct.toFixed(3)}%, ${tyPct.toFixed(3)}%)`;
 if(videoEl.style.transformOrigin!==origin)videoEl.style.transformOrigin=origin;
 if(videoEl.style.transform!==tf)videoEl.style.transform=tf;
}
function ensureDynamicFontSheet(){
 let el=$('dynamic-fonts');
 if(!el){el=document.createElement('style');el.id='dynamic-fonts';document.head.append(el);}
 return el;
}
function buildFontFaceRules(entry){
 if(!entry?.family)return '';
 const fam=String(entry.family).replace(/['"\\]/g,'');
 const enc=encodeURIComponent(entry.family);
 if(entry.variable||(Array.isArray(entry.weight_range)&&entry.weight_range[0]!==entry.weight_range[1])){
  const lo=entry.weight_range?.[0]||100,hi=entry.weight_range?.[1]||900;
  return `@font-face{font-family:'${fam}';src:url('/api/font-file?name=${enc}&weight=400');font-weight:${lo} ${hi};font-style:normal;font-display:swap;}`;
 }
 const weights=(Array.isArray(entry.weights)&&entry.weights.length)?entry.weights:[400,700];
 return [...new Set(weights)].map(w=>`@font-face{font-family:'${fam}';src:url('/api/font-file?name=${enc}&weight=${w}');font-weight:${w};font-style:normal;font-display:swap;}`).join('\n');
}
function ensureDynamicFont(family){
 const clean=String(family||'').trim();
 if(!clean||loadedFontFamilies.has(clean))return;
 const entry=dynamicFontCatalog.find(f=>String(f.family||'').toLowerCase()===clean.toLowerCase())||{family:clean,variable:false,weights:[400,700]};
 loadedFontFamilies.add(clean);
 if(entry.family)loadedFontFamilies.add(entry.family);
 const sheet=ensureDynamicFontSheet();
 sheet.textContent+=(sheet.textContent?'\n':'')+buildFontFaceRules(entry);
}
function buildPreviewFontStack(fontName,fallback){
 const parts=[];
 if(fontName){
  const f=String(fontName).trim();
  if(f==='Alexandria')parts.push("'Alexandria'","'LayerAlexandria'");
  else if(f==='Hacen Beirut')parts.push("'Hacen Beirut'","'LayerHacen'","'Brand'");
  else{ensureDynamicFont(f);parts.push(`'${f.replace(/['"\\]/g,'')}'`);}
 }
 if(fallback){ensureDynamicFont(fallback);parts.push(`'${String(fallback).replace(/['"\\]/g,'')}'`);}
 parts.push("'Alexandria'","'LayerAlexandria'","'LayerHacen'","-apple-system","sans-serif");
 return parts.join(', ');
}
function populateFontSelects(){
 const arabicFonts=dynamicFontCatalog.filter(f=>f.arabic&&!['Hacen Beirut','Alexandria'].includes(f.family));
 if(!arabicFonts.length)return;
 for(const id of ['layerFont','editFont','captionFont']){
  const sel=$(id);if(!sel)continue;
  const cur=sel.value;
  let grp=sel.querySelector('optgroup[data-dynamic-fonts]');
  if(!grp){grp=document.createElement('optgroup');grp.label='خطوط جهازك العربية';grp.dataset.dynamicFonts='1';sel.append(grp);}
  grp.replaceChildren(...arabicFonts.map(f=>{const o=document.createElement('option');o.value=f.family;o.textContent=f.family;return o;}));
  if(cur&&[...sel.options].some(o=>o.value===cur))sel.value=cur;
 }
}
async function loadDynamicFonts(){
 try{
  const res=await api('/api/fonts');
  const rows=Array.isArray(res)?res:(Array.isArray(res?.fonts)?res.fonts:[]);
  dynamicFontCatalog=rows;
  const sheet=ensureDynamicFontSheet();
  if(typeof res?.css==='string'&&res.css.trim()){
   sheet.textContent=res.css;
   rows.forEach(f=>f?.family&&loadedFontFamilies.add(f.family));
  }else{
   const coreLatin=new Set(['Montserrat','Poppins','Gilda Display','Golos Text']);
   const rules=[];
   for(const f of rows){
    if(!f?.family)continue;
    if(f.arabic||coreLatin.has(f.family)){
     if(!loadedFontFamilies.has(f.family)){
      loadedFontFamilies.add(f.family);
      rules.push(buildFontFaceRules(f));
     }
    }
   }
   if(rules.length)sheet.textContent+=(sheet.textContent?'\n':'')+rules.join('\n');
  }
  populateFontSelects();
 }catch{}
}
function syncStatusSnapshot(p,job=activeJob){
 if(!p)return;
 lastStatusSnapshot={pid:p.id,revision:p.project_memory?.revision??0,active_work_id:p.active_work_id??null,updated_at:p.updated??null,work_count:p.work_list?.length??null,export_count:p.exports?.length??null,running:!!job?.running};
}
async function api(path,data){const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});const j=await r.json();if(!r.ok)throw Error(j.error||'العملية ما نجحت');return j}
function toast(s){$('toast').textContent=s;$('toast').hidden=false;setTimeout(()=>$('toast').hidden=true,5000)}
function task(fn){return async(...args)=>{try{await fn(...args)}catch(e){toast(e.message)}}}
const duration=()=>P?.timeline.reduce((n,c)=>n+c.end-c.start,0)||0;
const fmt=s=>`${String(Math.floor(s/60)).padStart(2,'0')}:${String(Math.floor(s%60)).padStart(2,'0')}`;
async function list(){const ps=await api('/api/projects');$('projects').innerHTML=ps.map(p=>`<button class="project-btn ${P?.id===p.id?'active':''}" data-id="${p.id}">◈ ${esc(p.name)}<small>${p.analysis_at?'الهوية محفوظة':'بانتظار التحليل'}</small></button>`).join('');document.querySelectorAll('.project-btn').forEach(b=>b.onclick=task(()=>load(b.dataset.id)));if(!P){const requested=new URLSearchParams(location.search).get('project');if(requested&&!ps.some(p=>p.id===requested))throw Error('المشروع بهذا الرابط مو موجود');if(ps.length)await load(requested||ps.find(p=>p.id===localStorage.getItem('sadeq-studio-project'))?.id||ps[0].id,new URLSearchParams(location.search).get('work'))}}
async function load(id,workId=null){localStorage.setItem('sadeq-studio-project',id);if(dirty)await save();const r=await api('/api/project/'+id);P=r.project;if(workId&&workId!==P.active_work_id)P=await api('/api/work-open',{id,work_id:workId,base_fingerprint:r.edit_fingerprint});selectedLayer=null;layerSelection.clear();groupScaleBase=null;selected=null;chosen.clear();dirty=false;playing=false;globalTime=0;resetPreviewVideos();$('emptyPreview').style.display='flex';syncStatusSnapshot(P,r.job);render();if(P.timeline.length)select(P.timeline[0].id);else switchTab(false);showJob(r.job);await list()}
function render(){if(!P)return;if(!dirty)editHistory.sync(editorScope(),editorState());$('projectName').textContent=P.name;$('projectName').title=P.name;$('source').textContent=P.source;$('ratio').value=P.ratio||'9:16';$('renderer').value=P.renderer||'basic';$('exportResolution').value=P.export_settings?.resolution||'1080';$('exportResolution').options[0].textContent=P.renderer==='basic'?'720p · بسيط':'1080p';$('exportFps').value=P.export_settings?.fps||30;$('motionStyle').value=P.motion_style||'plain';$('frame').classList.toggle('landscape',P.ratio==='16:9');window.updateExportSummary?.();window.refreshStylePackBadge?.(P);window.refreshStudioToolbar?.(P);renderAssets();renderProfile();renderMemory();renderAnalysisState();renderTimeline();renderMarket();renderReview();renderResults();renderVoiceover();renderWorks();updateSaveState();$('exports').innerHTML=P.exports.filter(e=>!P.active_work_id||e.work_id===P.active_work_id).slice(-2).map(e=>`<a href="/export/${P.id}/${e.version}/final.mp4" target="_blank" rel="noopener">↗ فيديو مصدّر · ${fmt(e.duration)} · ${e.width}×${e.height}</a>`).join(' · ')}
function renderAssets(){const q=$('search').value.toLowerCase();const assets=P.assets.filter(a=>a.name.toLowerCase().includes(q));$('assets').innerHTML=assets.map(a=>`<div class="asset"><input type="checkbox" data-check="${a.id}" ${chosen.has(a.id)?'checked':''}><div class="asset-name" data-preview="${a.id}">${esc(a.name)}<small>${a.reference?'مرجع سابق · ':''}${a.duration?fmt(a.duration):'اضغط للمعاينة'} · ${esc(analysisLabel(a.analysis_status))}</small></div><button data-reference="${a.id}" class="reference-star ${(P.approved_reference_ids||[]).includes(a.id)?'approved':''}" title="${(P.approved_reference_ids||[]).includes(a.id)?'إلغاء اعتماد مرجع الستايل':'اعتمد كمرجع ستايل'}">${(P.approved_reference_ids||[]).includes(a.id)?'★':'☆'}</button><button data-transcript="${a.id}" title="التحليل وتفريغ الكلام">≡</button><button data-add="${a.id}" title="ضيف للتايم لاين">＋</button></div>`).join('')||'<div class="empty">ماكو مقاطع بهالمصدر. اختار مجلد المشروع حتى تنربط المقاطع.</div>';document.querySelectorAll('[data-check]').forEach(b=>b.onchange=()=>{b.checked?chosen.add(b.dataset.check):chosen.delete(b.dataset.check);renderAnalysisState()});document.querySelectorAll('[data-reference]').forEach(b=>b.onclick=task(()=>toggleReference(b.dataset.reference)));renderReferences();document.querySelectorAll('[data-transcript]').forEach(b=>b.onclick=task(()=>showTranscript(b.dataset.transcript)));renderAnalysisState();document.querySelectorAll('[data-preview]').forEach(b=>b.onclick=task(()=>previewAsset(b.dataset.preview)));document.querySelectorAll('[data-add]').forEach(b=>b.onclick=task(()=>add(b.dataset.add)))}
function renderProfile(){const f=P.profile;const colors=f.colors||['#ffffff','#d2a368'];$('profile').innerHTML=`<div class="profile-summary">${esc(f.summary)}</div><div class="profile-label">ألوان النص والهوية</div><div class="swatches">${colors.slice(0,2).map((c,i)=>`<input type="color" data-color="${i}" value="${/^#[a-f0-9]{6}$/i.test(c)?c:'#ffffff'}">`).join('')}<select id="captionFont"><option value="Hacen Beirut">Hacen Beirut</option><option value="Alexandria">Alexandria عريض</option></select></div><label>ستايل الكتابة<select id="captionStyle"><option value="classic">بسيط</option><option value="academy">دخلة الأكاديمية</option></select></label><div></div><div class="profile-label">الجمهور · النبرة · الإيقاع</div><div class="chips">${[f.audience,f.voice,f.pace].map(s=>`<span class="chip">${esc(s)}</span>`).join('')}</div><div class="profile-label">قواعد الستايل</div><div class="muted">${(f.visual_rules||[]).map(s=>`• ${esc(s)}`).join('<br>')}</div><div class="profile-label">أفكار الإيجنت</div>${(f.ideas||[]).map(s=>`<p class="muted">${esc(s)}</p>`).join('')}${f.uncertainties?.length?`<details><summary class="muted">معلومات تحتاج تأكيد</summary><p class="muted">${f.uncertainties.map(esc).join('<br>')}</p></details>`:''}`;populateFontSelects();$('captionFont').value=P.typography?.font||'Hacen Beirut';$('captionStyle').value=P.typography?.style||'classic';for(const id of ['captionFont','captionStyle'])$(id).onchange=()=>{P.typography={font:$('captionFont').value,style:$('captionStyle').value};if(!['remotion','hybrid','hyperframes'].includes(P.renderer))P.renderer=studioHealth?.hybrid?'hybrid':'hyperframes';$('renderer').value=P.renderer;markDirty();updateOverlay()};document.querySelectorAll('[data-color]').forEach(b=>b.oninput=()=>{P.profile.colors[+b.dataset.color]=b.value;markDirty();updateOverlay()})}
function updatePlayhead(){positionPlayhead()}
function renderTimeline(){
 syncTimelineView();const total=duration(),available=Math.max(100,$('timelineBody').clientWidth-TL_LABEL-24);pixelsPerSecond=Math.max(.01,available/Math.max(.01,total))*timelineZoom;const width=Math.max(available,total*pixelsPerSecond);
 $('timelineCanvas').style.width=(width+TL_LABEL)+'px';for(const id of ['clips','textTrack','audioTrack','voiceTrack','ruler'])$(id).style.width=width+'px';
 $('total').textContent=fmt(total);$('clipCount').textContent=`· ${P.timeline.length} مقطع`;$('zoomLabel').textContent=timelineZoom.toFixed(1)+'×';$('timelineZoomRange').value=Math.log2(timelineZoom);$('timelineSnap').setAttribute('aria-pressed',TUI.snap);$('followPlayhead').setAttribute('aria-pressed',TUI.follow);
 const step=[.25,.5,1,2,5,10,15,30,60,120,300].find(x=>x*pixelsPerSecond>=60)||300;const ticks=Array.from({length:Math.floor(total/step)+1},(_,i)=>i*step);if(total-(ticks.at(-1)||0)>.01){if(ticks.length>1&&(total-ticks.at(-1))*pixelsPerSecond<48)ticks.pop();ticks.push(total)}$('ruler').innerHTML=ticks.map(t=>`<span style="left:${t*pixelsPerSecond}px">${fmt(t)}${(step<1||t%1>.001)?'.'+Math.round((t%1)*100).toString().padStart(2,'0'):''}</span>`).join('');
 $('clips').innerHTML=P.timeline.map(c=>{const a=P.assets.find(a=>a.id===c.asset),d=c.end-c.start;return `<button type="button" draggable="true" class="clip ${c.id===selected?'selected':''}" data-clip="${c.id}" aria-pressed="${c.id===selected}" title="${esc(a.name)} · ${d.toFixed(2)} ثانية" style="width:${d*pixelsPerSecond}px"><span class="clip-name">${esc(a.name)} · ${d.toFixed(1)}s</span></button>`}).join('')||'<div class="empty">ضيف مقاطع أو اطلب مسودة من الإيجنت</div>';
 $('textTrack').innerHTML=P.timeline.map(c=>{const d=c.end-c.start,ts=c.textStart??0,te=c.textEnd??d;if(!c.text)return `<div class="text-cell" style="width:${d*pixelsPerSecond}px"></div>`;return `<div class="text-cell" style="width:${d*pixelsPerSecond}px"><button class="clip text-clip" data-text-clip="${c.id}" title="${esc(c.text||'بدون نص')} · ${ts.toFixed(2)} إلى ${te.toFixed(2)} ثانية" style="margin-left:${ts*pixelsPerSecond}px;width:${(te-ts)*pixelsPerSecond}px">${esc(c.text||'بدون نص')}</button></div>`}).join('');
 document.querySelectorAll('[data-text-clip]').forEach(b=>b.onclick=()=>select(b.dataset.textClip));
 $('audioTrack').innerHTML=P.timeline.map(c=>`<div class="clip audio-clip ${c.mute?'muted':''}" style="width:${(c.end-c.start)*pixelsPerSecond}px" title="${c.mute?'صوت مكتوم':'صوت المصدر'}"></div>`).join('');
 document.querySelectorAll('[data-clip]').forEach(b=>{b.onclick=()=>select(b.dataset.clip);b.ondragstart=e=>{drag=b.dataset.clip;e.dataTransfer.setData('text/plain',drag)};b.ondragover=e=>e.preventDefault();b.ondrop=e=>{e.preventDefault();if(lastJob)return;const from=P.timeline.findIndex(c=>c.id===drag),to=P.timeline.findIndex(c=>c.id===b.dataset.clip);if(from>=0&&to>=0){const [c]=P.timeline.splice(from,1);P.timeline.splice(to,0,c);markDirty();select(c.id)}}});renderVoiceTrack();updatePlayhead();updatePresets();renderLayersUI();scheduleTimelineMedia();
}
function switchTab(edit){$('layerEdit').hidden=true;$('editTab').textContent='تعديل المقطع';$('identity').hidden=edit;$('edit').hidden=!edit;$('identityTab').classList.toggle('active',!edit);$('editTab').classList.toggle('active',edit)}
function select(id,preview=true){selectedLayer=null;layerSelection.clear();groupScaleBase=null;if(playing){playing=false;pauseAllPreviewVideos();$('play').textContent='▶'}selected=id;const c=P.timeline.find(c=>c.id===id);if(!c)return;switchTab(true);$('clipName').textContent=P.assets.find(a=>a.id===c.asset).name;$('caption').value=c.text;$('editFont').value=P.typography?.font||'Hacen Beirut';$('clipMotion').value=c.motion||'inherit';$('textStart').value=c.textStart??0;$('textEnd').value=c.textEnd??(c.end-c.start);$('trimStart').value=c.start;$('trimEnd').value=c.end;$('mute').checked=c.mute;$('textY').value=String(c.textY||63);renderTimeline();if(preview)seek(P.timeline.slice(0,P.timeline.indexOf(c)).reduce((n,c)=>n+c.end-c.start,0)+(c.text?Math.min((c.textEnd??(c.end-c.start))-.001,(c.textStart??0)+.5):0))}
function renderCaptionTrackPreview(t,fw,fh,timelineMode){
 const el=$('captionTrackPreview');if(!el)return;
 const ct=P?.caption_track;
 if(!timelineMode||!ct||ct.enabled===false||!Array.isArray(ct.phrases)||!ct.phrases.length){
  if(!el.hidden){el.hidden=true;el.textContent='';lastCaptionRenderKey='';}
  return;
 }
 const phrase=ct.phrases.find(p=>t>=p.start&&t<p.end);
 if(!phrase){
  if(!el.hidden){el.hidden=true;el.textContent='';lastCaptionRenderKey='';}
  return;
 }
 const words=Array.isArray(phrase.words)&&phrase.words.length?phrase.words:String(phrase.text||'').split(/\s+/).filter(Boolean).map(w=>({text:w}));
 let activeIdx=-1;
 for(let i=0;i<words.length;i++){
  if(words[i].start!=null&&words[i].end!=null&&t>=words[i].start&&t<words[i].end){activeIdx=i;break;}
 }
 const safeY=Math.max(56,Math.min(70,Number(ct.y??63)));
 const xPct=Math.max(5,Math.min(95,Number(ct.x??46)));
 const maxW=Math.max(20,Math.min(95,Number(ct.maxWidthPct??78)));
 const theme=ct.theme||'one_loud_word';
 const key=`${phrase.id}|${activeIdx}|${theme}|${ct.font}|${ct.emphasisFont}|${ct.fontSize}|${safeY}|${xPct}|${fw}x${fh}`;
 if(key===lastCaptionRenderKey&&!el.hidden)return;
 lastCaptionRenderKey=key;
 const scale=Math.min(fw,fh)/1080;
 const isRtl=(ct.dir||'rtl')!=='ltr';
 const baseFontSize=Math.max(10,Math.round(Number(ct.fontSize||56)*scale*(isRtl?1.06:1)));
 const baseFont=buildPreviewFontStack(ct.font||'Alexandria');
 const emphFont=buildPreviewFontStack(ct.emphasisFont||ct.font||'Alexandria');
 const baseWeight=Number(ct.fontWeight||(theme==='one_loud_word'?400:500));
 const emphWeight=Number(ct.emphasisWeight||800);
 const color=ct.color||'#F5F3EE';
 const emphasisColor=ct.emphasisColor||'#FFFFFF';
 const accentBg=ct.accentBg||'rgba(18,18,20,0.58)';
 const lineHeight=Number(ct.lineHeight||1.42);
 const pad=Math.max(2,Math.round(4*scale));
 const spans=words.map((w,idx)=>{
  const isAct=idx===activeIdx;
  const isEmph=Boolean(w.emphasis||w.accent);
  const wHtml=wrapBidiRtlHtml(w.bidiText||w.text||'');
  const st=[`padding:0 ${pad}px`,`border-radius:${Math.max(4,Math.round(10*scale))}px`];
  const cls=['cap-word'];
  if(isAct)cls.push('cap-word-active');
  if(isEmph)cls.push('cap-word-emphasis');
  if(theme==='one_loud_word'){
   if(isEmph){st.push(`font-family:${emphFont}`,`font-weight:${emphWeight}`,`font-size:${Math.round(baseFontSize*1.18)}px`,`color:${emphasisColor}`);}
   else{st.push(`color:${isAct?'#FFFFFF':'rgba(245,243,238,0.92)'}`);}
   if(isAct)st.push('transform:scale(1.04)');
  }else if(theme==='soft_glow'){
   if(isAct){st.push('color:#FFFFFF',`background:${accentBg}`,`box-shadow:0 0 ${Math.max(8,Math.round(18*scale))}px ${accentBg}`,`padding:${Math.max(1,Math.round(2*scale))}px ${Math.max(4,Math.round(9*scale))}px`);}
   else if(isEmph){st.push(`color:${emphasisColor}`,`font-weight:${emphWeight}`);}
  }else if(theme==='frosted_pill'){
   if(isAct){st.push(`color:${emphasisColor}`,`font-weight:${Math.max(baseWeight,800)}`,'transform:scale(1.03)');}
   else if(isEmph){st.push(`color:${emphasisColor}`,`font-weight:${emphWeight}`);}
  }else if(theme==='two_tone_stack'){
   if(idx>=Math.ceil(words.length/2)||isEmph){st.push(`color:${emphasisColor}`,`font-weight:${emphWeight}`);}
   if(isAct)st.push('transform:scale(1.04)');
  }else if(theme==='chest_whisper'){
   if(isAct){st.push(`color:${emphasisColor}`,'transform:scale(1.03)');}
   else if(isEmph){st.push(`color:${emphasisColor}`,`font-weight:${emphWeight}`);}
  }else{
   if(isAct){st.push(`color:${emphasisColor}`,'transform:scale(1.04)');}
   else if(isEmph){st.push(`color:${emphasisColor}`,`font-weight:${emphWeight}`);}
  }
  return `<span class="${cls.join(' ')}" style="${st.join(';')}">${wHtml}</span>`;
 });
 const subHtml=phrase.subline?`<div class="cap-subline" style="font-size:${Math.max(9,Math.round(baseFontSize*.68))}px;margin-top:${Math.max(2,Math.round(4*scale))}px">${wrapBidiRtlHtml(phrase.bidiSubline||phrase.subline)}</div>`:'';
 el.className=`caption-track-preview cap-theme-${theme}`;
 el.dir=ct.dir||'rtl';
 el.style.left=xPct+'%';
 el.style.top=safeY+'%';
 el.style.maxWidth=maxW+'%';
 el.style.fontFamily=baseFont;
 el.style.fontSize=baseFontSize+'px';
 el.style.fontWeight=String(baseWeight);
 el.style.lineHeight=String(lineHeight);
 el.style.color=color;
 el.style.setProperty('--cap-accent-bg',accentBg);
 el.innerHTML=`<div class="cap-phrase-box">${spans.join(' ')}${subHtml}</div>`;
 el.hidden=false;
}
function renderStructuredCardNode(node,l,t,scaleRef,fw){
 const localT=Math.max(0,t-l.start),dur=Math.max(.05,l.end-l.start);
 const isAnimated=(l.type==='glassStat'&&l.fromValue!=null&&l.toValue!=null)||l.type==='progressBar'||(l.type==='rtlChecklist'&&Array.isArray(l.items)&&l.items.some(it=>it&&typeof it==='object'&&it.revealAt!=null));
 const stepBucket=isAnimated?Math.floor(localT*24):0;
 const bgKey=typeof l.background==='object'&&l.background?`${l.background.color||''}:${l.background.borderColor||''}:${l.background.borderRadius??''}:${l.background.borderWidth??''}`:(l.background||'');
 const sig=`${l.type}|${stepBucket}|${fw}|${l.text||''}|${l.title||''}|${l.headline||''}|${l.kicker||''}|${l.subtitle||''}|${l.value??l.metric??''}|${l.delta||''}|${l.unit||''}|${l.label||''}|${l.speakerName||''}|${l.color||''}|${l.accentColor||''}|${l.borderColor||''}|${l.font||''}|${l.fontSize||''}|${l.frameStyle||''}|${l.cornerTicks??''}|${l.lineWidth??l.borderWidth??''}|${l.device||l.deviceType||''}|${l.rotateX??l.tiltX??''}|${l.rotateY??l.tiltY??''}|${l.perspective??''}|${l.sheen??l.glare??''}|${l.theme||''}|${l.imagePath||''}|${l.asset||''}|${bgKey}|${(l.items||l.bullets||l.metrics||[]).length}`;
 if(node.dataset.cardSig===sig)return;
 node.dataset.cardSig=sig;
 const s=Math.max(.14,scaleRef);
 const px=n=>Math.max(1,Math.round(n*s))+'px';
 const accent=safeCssColor(l.accentColor||P?.profile?.colors?.[1],'#D4A359');
 const ink=safeCssColor(l.color,'#F5F3EE');
 const dir=(l.dir==='ltr'||l.dir==='auto')?l.dir:'rtl';
 const titleFont=buildPreviewFontStack(l.font||'Alexandria');
 const glassOn=l.glass!==false&&(l.glass===true||typeof l.glass==='object'||['glassStat','calloutFrame','rtlChecklist','lowerThird','stackTag','progressBar','glassArch'].includes(l.type));
 const rad=px(l.borderRadius??(l.type==='stackTag'?999:l.type==='calloutFrame'?16:22));
 const bgTint=safeCssColor(typeof l.glass==='object'&&l.glass?.tint?l.glass.tint:(typeof l.background==='string'?l.background:(typeof l.background==='object'&&l.background?.color?l.background.color:'rgba(18,19,24,0.56)')),'rgba(18,19,24,0.56)');
 const borderCol=safeCssColor(l.borderColor||(typeof l.background==='object'&&l.background?.borderColor)||(typeof l.glass==='object'&&l.glass?.borderColor),'rgba(255,255,255,0.20)');
 if(l.type==='glassStat'){
  let displayVal=l.bidiValue||l.value||'';
  if(l.fromValue!=null&&l.toValue!=null){
   const k=Math.max(0,Math.min(1,localT/Math.min(.8,dur*.6)));
   const e=1-Math.pow(1-k,3);
   const v=Number(l.fromValue)+(Number(l.toValue)-Number(l.fromValue))*e;
   const dec=(String(l.toValue).split('.')[1]||'').length;
   displayVal=v.toFixed(Math.min(2,dec))+(l.unit||'');
  }
  const delta=l.delta?`<span class="v2-pill" style="font-size:${px(22)};color:${accent}">${wrapBidiRtlHtml(l.delta)}</span>`:'';
  const lbl=l.label?`<div class="v2-stat-label" style="font-size:${px(l.fontSize||32)}">${wrapBidiRtlHtml(l.bidiLabel||l.label)}</div>`:'';
  node.innerHTML=`<div class="v2-card v2-glass v2-glass-stat" dir="${dir}" style="border-radius:${rad};padding:${px(24)} ${px(28)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}"><div class="v2-stat-top"><bdi dir="ltr" class="bdi-ltr v2-stat-val" style="font-size:${px(76)}">${esc(displayVal)}</bdi>${delta}</div>${lbl}<div class="v2-accent-bar" style="background:${accent};height:${px(4)};width:${px(56)};margin-top:${px(12)}"></div></div>`;
 }else if(l.type==='calloutFrame'){
  const fStyle=l.frameStyle||'hairline';
  const kicker=l.kicker?`<div class="v2-kicker" style="font-size:${px(22)};color:${accent}">${wrapBidiRtlHtml(l.bidiKicker||l.kicker)}</div>`:'';
  const title=l.title?`<div class="v2-title" style="font-size:${px(l.fontSize||40)}">${wrapBidiRtlHtml(l.bidiTitle||l.title)}</div>`:'';
  const sub=l.subtitle||l.text?`<div class="v2-sub" style="font-size:${px(26)}">${wrapBidiRtlHtml(l.bidiText||l.subtitle||l.text)}</div>`:'';
  const bullets=Array.isArray(l.bullets)&&l.bullets.length?`<ul class="v2-bullets" style="font-size:${px(25)}">${l.bullets.map((b,bi)=>`<li><span class="v2-dot" style="background:${accent}"></span><span>${wrapBidiRtlHtml(l.bidiBullets?.[bi]||b)}</span></li>`).join('')}</ul>`:'';
  node.innerHTML=`<div class="v2-card ${glassOn?'v2-glass':''} v2-callout v2-frame-${fStyle}" dir="${dir}" style="--v2-accent:${accent};border-radius:${rad};padding:${px(22)} ${px(26)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}">${kicker}${title}${sub}${bullets}</div>`;
 }else if(l.type==='rtlChecklist'){
  const title=l.title?`<div class="v2-title" style="font-size:${px(l.fontSize||34)};margin-bottom:${px(10)}">${wrapBidiRtlHtml(l.bidiTitle||l.title)}</div>`:'';
  const items=(l.items||[]).map(it=>{
   const obj=typeof it==='string'?{text:it,checked:true}:it;
   const shown=obj.revealAt==null||localT>=obj.revealAt;
   return `<div class="v2-check-row ${shown?'is-shown':'is-dim'}" style="font-size:${px(27)}"><span class="v2-check-icon" style="border-color:${accent};color:${ink};background:${obj.checked!==false?accent+'33':'transparent'}">${obj.checked!==false?'✓':''}</span><span>${wrapBidiRtlHtml(obj.bidiText||obj.text||'')}</span></div>`;
  }).join('');
  node.innerHTML=`<div class="v2-card ${glassOn?'v2-glass':''} v2-checklist" dir="${dir}" style="border-radius:${rad};padding:${px(22)} ${px(24)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}">${title}<div class="v2-check-list">${items}</div></div>`;
 }else if(l.type==='lowerThird'){
  const align=l.align==='left'?'left':'right';
  const badge=l.badge==='verified'?`<span class="v2-verified" style="color:${accent}">✓</span>`:l.badge==='dot'?`<span class="v2-dot" style="background:${accent}"></span>`:'';
  const role=l.role?`<div class="v2-role" style="font-size:${px(23)}">${wrapBidiRtlHtml(l.bidiRole||l.role)}</div>`:'';
  node.innerHTML=`<div class="v2-card ${glassOn?'v2-glass':''} v2-lower-third v2-align-${align}" dir="${dir}" style="--v2-accent:${accent};border-radius:${rad};padding:${px(14)} ${px(22)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}"><div class="v2-speaker" style="font-size:${px(l.fontSize||34)}">${badge}<span>${wrapBidiRtlHtml(l.bidiSpeakerName||l.speakerName||l.text||'')}</span></div>${role}</div>`;
 }else if(l.type==='stackTag'){
  const list=Array.isArray(l.items)&&l.items.length?l.items:(Array.isArray(l.tags)&&l.tags.length?l.tags:[l.text||l.label||''].filter(Boolean));
  const chips=list.map((tg,ti)=>`<span class="v2-tag ${glassOn?'v2-glass':''}" style="font-size:${px(l.fontSize||25)};padding:${px(8)} ${px(18)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}"><span class="v2-dot" style="background:${accent}"></span><span>${wrapBidiRtlHtml(l.bidiItems?.[ti]||tg)}</span></span>`).join('');
  node.innerHTML=`<div class="v2-stack-tags" dir="${dir}">${chips}</div>`;
 }else if(l.type==='progressBar'){
  const fromV=Number(l.fromValue??0),toV=Number(l.toValue??l.value??65);
  const k=Math.max(0,Math.min(1,localT/Math.min(.85,dur*.65)));
  const pct=Math.max(0,Math.min(100,fromV+(toV-fromV)*(1-Math.pow(1-k,3))));
  const unit=l.unit??'%';
  node.innerHTML=`<div class="v2-card ${glassOn?'v2-glass':''} v2-progress" dir="${dir}" style="border-radius:${rad};padding:${px(16)} ${px(22)};background:${bgTint};border-color:${borderCol};color:${ink};font-family:${titleFont}"><div class="v2-progress-head" style="font-size:${px(l.fontSize||25)}"><span>${wrapBidiRtlHtml(l.bidiLabel||l.label||l.title||'')}</span><bdi dir="ltr" class="bdi-ltr" style="color:${accent};font-weight:800">${Math.round(pct)}${esc(unit)}</bdi></div><div class="v2-progress-track" style="height:${px(9)}"><div class="v2-progress-fill" style="width:${pct.toFixed(1)}%;background:linear-gradient(90deg,${accent},${ink})"></div></div></div>`;
 }else if(l.type==='depthTitle'){
  const kicker=l.kicker?`<div class="v2-depth-kicker" style="font-size:${px(26)};color:${accent}">${wrapBidiRtlHtml(l.bidiKicker||l.kicker)}</div>`:'';
  const dot=l.accentDot?`<span style="color:${accent}">.</span>`:'';
  node.innerHTML=`<div class="v2-depth-title" dir="${dir}" style="font-family:${buildPreviewFontStack(l.font||'Noto Kufi Arabic','Alexandria')};color:${ink};text-align:${l.textAlign||'center'}">${kicker}<div class="v2-depth-headline" style="font-size:${px(l.fontSize||124)};font-weight:${l.fontWeight||900};line-height:${l.lineHeight||1.14}">${wrapBidiRtlHtml(l.bidiText||l.text||l.headline||'')}${dot}</div></div>`;
 }else if(l.type==='glassArch'){
  const kicker=l.kicker?`<div class="v2-kicker" style="font-size:${px(22)};color:${accent}">${wrapBidiRtlHtml(l.bidiKicker||l.kicker)}</div>`:'';
  const badge=l.badge?`<span class="v2-pill" style="font-size:${px(20)};color:${accent}">${wrapBidiRtlHtml(l.badge)}</span>`:'';
  const head=l.headline||l.text?`<div class="v2-title" style="font-size:${px(l.fontSize||48)}">${wrapBidiRtlHtml(l.bidiHeadline||l.headline||l.text)}</div>`:'';
  const archH=l.height?`${Math.max(40,Math.round(l.height/100*($('frame')?.clientHeight||fw)))}px`:px(420);
  node.innerHTML=`<div class="v2-card v2-glass v2-glass-arch ${l.edgeGlow!==false?'has-glow':''}" dir="${dir}" style="min-height:${archH};border-color:${borderCol};color:${ink};font-family:${titleFont};padding:${px(36)} ${px(24)}">${badge}${kicker}${head}</div>`;
 }else if(l.type==='paperQuote'){
  const paperBg=safeCssColor(l.paperTone,'#F4EFE6');
  const paperInk=l.color&&l.color.toUpperCase()!=='#F5F3EE'&&l.color.toUpperCase()!=='#FFFFFF'?safeCssColor(l.color,'#1D1A17'):'#1D1A17';
  const attr=l.attribution?`<div class="v2-quote-attr" style="font-size:${px(23)}">— ${wrapBidiRtlHtml(l.bidiAttribution||l.attribution)}</div>`:'';
  const kicker=l.kicker?`<div class="v2-kicker" style="font-size:${px(20)};color:${accent}">${wrapBidiRtlHtml(l.bidiKicker||l.kicker)}</div>`:'';
  node.innerHTML=`<div class="v2-card v2-paper-quote" dir="${dir}" style="border-radius:${rad};padding:${px(26)} ${px(28)};background:${paperBg};color:${paperInk};font-family:${titleFont}">${kicker}<div class="v2-quote-mark" style="font-size:${px(48)};color:${accent}">“</div><div class="v2-quote-body" style="font-size:${px(l.fontSize||36)};font-weight:${l.fontWeight||700}">${wrapBidiRtlHtml(l.bidiText||l.text||'')}</div>${attr}</div>`;
 }else if(l.type==='hairlineFrame'){
  const fStyle=['hairline','corner_ticks','dashed_editorial'].includes(l.frameStyle)?l.frameStyle:'hairline';
  const showTicks=l.cornerTicks!==false;
  const baseLineW=clampCardNum(l.lineWidth??l.borderWidth??(typeof l.background==='object'?l.background?.borderWidth:null),0.5,6.0,1.0);
  const borderPx=Math.max(1,Number((baseLineW*s).toFixed(1)));
  const tickLen=Math.max(8,Math.round(14*s));
  const tickStroke=Math.max(1.5,Number((Math.max(1.5,baseLineW*1.5)*s).toFixed(1)));
  const rawRad=l.borderRadius??(typeof l.background==='object'?l.background?.borderRadius:null)??4;
  const frameRad=px(clampCardNum(rawRad,0,48,4));
  const hairlineBorder=safeCssColor(l.borderColor||(typeof l.background==='object'?l.background?.borderColor:null),'rgba(245,243,238,0.34)');
  const frameBg=safeCssColor(typeof l.background==='string'?l.background:(typeof l.background==='object'?l.background?.color:(typeof l.glass==='object'?l.glass?.tint:null)),'rgba(14,13,12,0.48)');
  const useGlass=Boolean(l.glass&&(l.glass===true||l.glass.enabled!==false));
  const card=makeCardEl('div',`v2-card v2-hairline-frame ${useGlass?'v2-glass':''} v2-frame-${fStyle}`.trim());
  card.dir=dir;
  card.style.setProperty('--v2-accent',accent);
  card.style.setProperty('--v2-hairline-w',borderPx+'px');
  card.style.setProperty('--v2-tick-len',tickLen+'px');
  card.style.setProperty('--v2-tick-w',tickStroke+'px');
  card.style.borderRadius=frameRad;
  card.style.borderWidth=borderPx+'px';
  card.style.borderStyle=fStyle==='dashed_editorial'?'dashed':'solid';
  card.style.borderColor=hairlineBorder;
  card.style.background=frameBg;
  card.style.padding=`${px(22)} ${px(26)}`;
  card.style.color=ink;
  card.style.fontFamily=titleFont;
  if(showTicks){
   for(const corner of ['tl','tr','bl','br']){
    const tick=makeCardEl('span',`v2-hairline-tick v2-tick-${corner}`);
    tick.setAttribute('aria-hidden','true');
    card.append(tick);
   }
  }
  const kickerRaw=l.bidiKicker||l.kicker||'';
  const indexRaw=l.indexLabel||l.badge||'';
  if(kickerRaw||indexRaw){
   const bar=makeCardEl('div','v2-hairline-bar');
   bar.style.paddingBottom=px(10);
   bar.style.marginBottom=px(12);
   const leftSlot=makeCardEl('div','v2-hairline-kicker');
   if(kickerRaw){
    leftSlot.style.fontSize=px(21);
    leftSlot.style.color=accent;
    const sq=makeCardEl('span','v2-hairline-sq');
    sq.style.width=Math.max(4,Math.round(6*s))+'px';
    sq.style.height=Math.max(4,Math.round(6*s))+'px';
    sq.style.background=accent;
    const txtSpan=makeCardEl('span');
    appendBidiNodes(txtSpan,kickerRaw);
    leftSlot.append(sq,txtSpan);
   }
   bar.append(leftSlot);
   if(indexRaw){
    const idxEl=makeCardEl('span','v2-hairline-index');
    idxEl.style.fontSize=px(19);
    appendBidiNodes(idxEl,indexRaw);
    bar.append(idxEl);
   }
   card.append(bar);
  }
  const headRaw=l.bidiHeadline||l.headline||l.bidiTitle||l.title||l.bidiText||l.text||'';
  if(headRaw){
   const headEl=makeCardEl('div','v2-hairline-headline');
   headEl.style.fontSize=px(clampCardNum(l.fontSize,16,180,44));
   headEl.style.fontWeight=String(clampCardNum(l.fontWeight,100,900,800));
   headEl.style.lineHeight=String(clampCardNum(l.lineHeight,1.0,2.2,1.36));
   appendBidiNodes(headEl,headRaw);
   card.append(headEl);
  }
  const subRaw=l.bidiSubtitle||l.subtitle||((l.headline||l.title)&&l.text&&l.text!==l.headline&&l.text!==l.title?(l.bidiText||l.text):'');
  if(subRaw){
   const subEl=makeCardEl('div','v2-hairline-sub');
   subEl.style.fontSize=px(26);
   subEl.style.marginTop=px(10);
   appendBidiNodes(subEl,subRaw);
   card.append(subEl);
  }
  node.replaceChildren(card);
 }else if(l.type==='deviceMockup'){
  const devKind=String(l.device||l.deviceType||'phone').toLowerCase()==='laptop'?'laptop':'phone';
  const isLaptop=devKind==='laptop';
  const persp=Math.round(clampCardNum(l.perspective,400,2400,1100));
  const rotY=clampCardNum(l.rotateY??l.tiltY,-45,45,isLaptop?-10:-14);
  const rotX=clampCardNum(l.rotateX??l.tiltX,-45,45,isLaptop?6:7);
  const rotZ=clampCardNum(l.rotateZ,-30,30,isLaptop?0:-1.5);
  const showSheen=(l.sheen??l.glare)!==false;
  const theme=(l.theme==='light'||l.theme==='dark')?l.theme:'auto';
  const imgUrl=resolveDeviceImageUrl(l);
  const wrap=makeCardEl('div',`v2-device-mockup v2-device-${devKind} v2-device-theme-${theme}`);
  wrap.dir=dir;
  wrap.style.setProperty('--v2-accent',accent);
  wrap.style.fontFamily=titleFont;
  wrap.style.color=ink;
  const stage=makeCardEl('div','v2-device-stage');
  stage.style.transform=`perspective(${persp}px) rotateY(${rotY}deg) rotateX(${rotX}deg) rotateZ(${rotZ}deg)`;
  stage.style.transformStyle='preserve-3d';
  const bezel=makeCardEl('div','v2-device-bezel');
  const bezelPad=Math.max(4,Math.round(10*s));
  const outerRad=Math.max(8,Math.round((isLaptop?18:38)*s));
  const innerRad=Math.max(4,outerRad-bezelPad);
  bezel.style.padding=bezelPad+'px';
  bezel.style.borderRadius=isLaptop?`${outerRad}px ${outerRad}px ${Math.max(3,Math.round(6*s))}px ${Math.max(3,Math.round(6*s))}px`:`${outerRad}px`;
  const screen=makeCardEl('div','v2-device-screen');
  screen.style.borderRadius=innerRad+'px';
  const kickerRaw=l.bidiKicker||l.kicker||(isLaptop?'لوحة الأداء':'عرض مباشر');
  const titleRaw=l.bidiTitle||l.title||l.bidiHeadline||l.headline||'';
  const valStr=(l.bidiValue||l.value||l.metric)!=null?String(l.bidiValue||l.value||l.metric).trim():'';
  const unitStr=l.unit!=null?String(l.unit).trim():'';
  const displayVal=valStr?(unitStr&&!valStr.endsWith(unitStr)?valStr+unitStr:valStr):(!titleRaw?'+42%':'');
  const deltaRaw=l.delta!=null?String(l.delta).trim():'';
  const labelRaw=l.bidiLabel||l.label||l.bidiSubtitle||l.subtitle||'';
  const metrics=Array.isArray(l.metrics)?l.metrics:(Array.isArray(l.items)?l.items:[]);
  if(imgUrl){
   const img=makeCardEl('img','v2-device-img');
   img.src=imgUrl;
   img.alt=String(l.title||l.headline||l.name||devKind);
   img.draggable=false;
   screen.append(img);
   if(titleRaw||labelRaw){
    const cap=makeCardEl('div','v2-device-img-caption');
    cap.style.padding=`${px(14)} ${px(16)}`;
    if(titleRaw){const tEl=makeCardEl('div','v2-device-title');tEl.style.fontSize=px(24);appendBidiNodes(tEl,titleRaw);cap.append(tEl);}
    if(labelRaw){const lEl=makeCardEl('div','v2-device-label');lEl.style.fontSize=px(18);appendBidiNodes(lEl,labelRaw);cap.append(lEl);}
    screen.append(cap);
   }
  }else{
   const ui=makeCardEl('div','v2-device-ui');
   ui.style.padding=`${px(isLaptop?20:26)} ${px(18)}`;
   const topBar=makeCardEl('div','v2-device-topbar');
   const kEl=makeCardEl('span','v2-device-kicker');kEl.style.fontSize=px(17);kEl.style.color=accent;appendBidiNodes(kEl,kickerRaw);
   const dot=makeCardEl('span','v2-device-dot');dot.style.background=accent;dot.style.width=Math.max(5,Math.round(8*s))+'px';dot.style.height=Math.max(5,Math.round(8*s))+'px';
   topBar.append(kEl,dot);
   ui.append(topBar);
   const hero=makeCardEl('div','v2-device-hero');
   if(titleRaw){const tEl=makeCardEl('div','v2-device-title');tEl.style.fontSize=px(displayVal?22:28);appendBidiNodes(tEl,titleRaw);hero.append(tEl);}
   if(displayVal){
    const valRow=makeCardEl('div','v2-device-val-row');
    const vBdi=makeCardEl('bdi','bdi-ltr v2-device-val');vBdi.dir='ltr';vBdi.style.fontSize=px(isLaptop?48:54);vBdi.textContent=displayVal.replace(/<\/?bdi\b[^>]*>/gi,'');
    valRow.append(vBdi);
    if(deltaRaw){const dPill=makeCardEl('span','v2-pill v2-device-delta');dPill.style.fontSize=px(17);dPill.style.color=accent;appendBidiNodes(dPill,deltaRaw);valRow.append(dPill);}
    hero.append(valRow);
   }
   if(labelRaw){const lEl=makeCardEl('div','v2-device-label');lEl.style.fontSize=px(19);appendBidiNodes(lEl,labelRaw);hero.append(lEl);}
   ui.append(hero);
   const spark=makeCardEl('div','v2-device-spark');
   spark.setAttribute('aria-hidden','true');
   for(const hPct of [26,38,34,54,48,72,66,94]){
    const bar=makeCardEl('span','v2-spark-bar');
    bar.style.height=hPct+'%';
    bar.style.background=accent;
    spark.append(bar);
   }
   ui.append(spark);
   if(metrics.length){
    const mList=makeCardEl('div','v2-device-metrics');
    for(const item of metrics.slice(0,3)){
     const row=makeCardEl('div','v2-device-metric-row');row.style.fontSize=px(16);
     const txt=typeof item==='string'?item:(item?.label||item?.text||'');
     const mv=typeof item==='object'&&item&&item.value!=null?String(item.value):'';
     const left=makeCardEl('span');appendBidiNodes(left,txt);row.append(left);
     if(mv){const right=makeCardEl('bdi','bdi-ltr');right.dir='ltr';right.style.color=accent;right.textContent=mv;row.append(right);}
     mList.append(row);
    }
    ui.append(mList);
   }
   screen.append(ui);
  }
  if(!isLaptop){
   const notch=makeCardEl('div','v2-phone-notch');
   notch.setAttribute('aria-hidden','true');
   screen.append(notch);
  }
  if(showSheen){
   const sheen=makeCardEl('div','v2-device-sheen');
   sheen.setAttribute('aria-hidden','true');
   screen.append(sheen);
  }
  bezel.append(screen);
  stage.append(bezel);
  if(isLaptop){
   const base=makeCardEl('div','v2-laptop-base');
   const lip=makeCardEl('div','v2-laptop-notch');
   base.append(lip);
   stage.append(base);
  }
  wrap.append(stage);
  node.replaceChildren(wrap);
 }
}
function renderLayerPreview(){
 if(!P)return;
 const root=$('layerPreview'),frameEl=$('frame');
 const fw=frameEl?.clientWidth||1,fh=frameEl?.clientHeight||fw;
 const scaleRef=Math.min(fw,fh)/1080;
 const timelineMode=!!(activeVideo||$('video'))?.dataset.clip;
 const layers=P.layers||[];
 const validIds=new Set();
 for(let i=0;i<layers.length;i++){
  const l=layers[i];validIds.add(l.id);
  const active=timelineMode&&l.enabled!==false&&globalTime>=l.start&&globalTime<l.end;
  let node=layerNodeMap.get(l.id);
  if(node&&node.parentNode!==root){layerNodeMap.delete(l.id);node=null;}
  if(!node)node=root.querySelector(`[data-layer-node="${l.id}"]`);
  if(node)layerNodeMap.set(l.id,node);
  if(!active){
   if(node&&node.dataset.wasActive!=='0'){node.style.display='none';node.dataset.wasActive='0';}
   continue;
  }
  if(!node){
   node=document.createElement('div');node.dataset.layerNode=l.id;node.className='preview-layer';
   root.append(node);layerNodeMap.set(l.id,node);
   node.ondblclick=e=>{e.stopPropagation();openInlineText(node.dataset.layerNode)};
   node.onclick=e=>{e.stopPropagation();selectLayerFromClick(l.id,e,false)};
   node.onpointerdown=e=>startPreviewMove(e,node);
  }
  const st=StudioLayers.style(l,globalTime,fw,fh);
  if(STRUCTURED_CARD_TYPES.has(l.type)){
   renderStructuredCardNode(node,l,globalTime,scaleRef,fw);
   st.background='transparent';st.padding='0';st.textShadow='none';st.isolation='isolate';
   st.direction=l.dir||'rtl';
   st.fontFamily=buildPreviewFontStack(l.font||'Alexandria');
   node.classList.add('preview-v2-card');
  }else if(l.type==='text'){
   if(!l.bankMotion&&!(l.karaoke&&l.karaoke.length)){
    const txtKey=`${l.bidiText||''}|${l.text||''}`;
    if(node.dataset.plainTextKey!==txtKey||node.dataset.bankText){
     node.innerHTML=wrapBidiRtlHtml(l.bidiText||l.text||'');
     node.dataset.plainTextKey=txtKey;delete node.dataset.bankText;
    }
   }else{
    delete node.dataset.plainTextKey;
    StudioBank.paintText(node,l,globalTime);
   }
   st.isolation='isolate';
   if(l.font&&l.font!=='Hacen Beirut')st.fontFamily=buildPreviewFontStack(l.font);
   if(l.fontWeight)st.fontWeight=String(l.fontWeight);
   if(l.lineHeight)st.lineHeight=String(l.lineHeight);
   if(l.textAlign)st.textAlign=l.textAlign;
   if(l.dir)st.direction=l.dir;
   if(l.glass&&(l.glass===true||l.glass.enabled!==false)){
    const bpx=Math.max(4,Math.round((l.glass.blurPx||14)*Math.min(1,scaleRef*1.4)));
    st.backdropFilter=`blur(${bpx}px)`;st.WebkitBackdropFilter=`blur(${bpx}px)`;
    st.background=l.glass.tint||'rgba(18,18,22,0.58)';
    st.border=`1px solid ${l.glass.borderColor||'rgba(255,255,255,0.18)'}`;
    st.borderRadius=Math.max(4,Math.round((l.glass.borderRadius??18)*scaleRef))+'px';
    st.padding=`${Math.max(3,Math.round(10*scaleRef))}px ${Math.max(6,Math.round(18*scaleRef))}px`;
   }else if(l.background){
    st.background=typeof l.background==='string'?l.background:(l.background.color||'rgba(18,18,20,0.65)');
    st.borderRadius=Math.max(4,Math.round((l.borderRadius??l.background?.borderRadius??14)*scaleRef))+'px';
    st.padding=`${Math.max(3,Math.round(8*scaleRef))}px ${Math.max(6,Math.round(14*scaleRef))}px`;
   }else{
    st.backdropFilter='';st.WebkitBackdropFilter='';st.border='';st.borderRadius='';
   }
   if(l.stroke&&typeof l.stroke==='object'&&l.stroke.width>0){
    st.WebkitTextStroke=`${Math.max(.4,l.stroke.width*scaleRef).toFixed(2)}px ${l.stroke.color||'rgba(0,0,0,0.65)'}`;
    st.paintOrder='stroke fill';
   }
  }else{
   let img=node.querySelector('img');
   if(!img){node.replaceChildren();img=document.createElement('img');img.draggable=false;node.append(img);}
   const src=`/overlay-media/${P.id}/${l.asset}`;
   if(img.getAttribute('src')!==src)img.src=src;
   img.alt=(P.overlay_assets||[]).find(a=>a.id===l.asset)?.name||l.name;
  }
  Object.assign(node.style,st);
  node.style.display='block';node.dataset.wasActive='1';
  node.style.zIndex=l.zPlane==='behind_subject'?3:l.zPlane==='background'?2:10+i;
  node.classList.toggle('layer-selected',layerSelection.has(l.id));
  node.classList.toggle('layer-locked',!!l.locked);
  node.classList.toggle('preview-behind-subject',l.zPlane==='behind_subject');
 }
 for(const node of [...root.children]){
  if(!validIds.has(node.dataset.layerNode)){layerNodeMap.delete(node.dataset.layerNode);node.remove();}
 }
 renderCaptionTrackPreview(globalTime,fw,fh,timelineMode);
 updatePreviewSelection();
}
function updateOverlay(c=P?.timeline.find(c=>c.id===selected),t,clipIdx){
 renderLayerPreview();
 const v=activeVideo||$('video');
 if(!c){$('overlay').textContent='';applyClipCamera(v,null,0,0);return;}
 const idx=clipIdx??P.timeline.indexOf(c);
 if(t===undefined)t=globalTime-P.timeline.slice(0,idx).reduce((n,x)=>n+x.end-x.start,0);
 applyClipCamera(v,c,t,idx);
 const w=P.ratio==='16:9'?1280:720;
 $('overlay').style.fontSize=($('frame').clientWidth*52/w)+'px';
 StudioMotion.apply($('overlay'),c,P,t,c.end-c.start);
 applyTypography(c);
}
function startPreviewLoop(){if(!previewRafId)previewRafId=requestAnimationFrame(animateOverlay)}
function animateOverlay(){
 previewRafId=0;
 if(!playing||!P)return;
 const v=activeVideo||$('video');
 const idx=P.timeline.findIndex(c=>c.id===v.dataset.clip);
 if(idx>=0){
  const c=P.timeline[idx];
  const localT=v.currentTime-c.start;
  globalTime=P.timeline.slice(0,idx).reduce((n,x)=>n+x.end-x.start,0)+localT;
  updateOverlay(c,localT,idx);
  updatePlayhead();
 }
 if(playing)previewRafId=requestAnimationFrame(animateOverlay);
}
new ResizeObserver(()=>updateOverlay()).observe($('frame'));
async function add(id){if(pendingMutations)throw Error('انتظر فحص المقطع الحالي');pendingMutations++;$('save').disabled=true;try{const r=await api('/api/asset',{id:P.id,asset:id});const a=r.assets.find(a=>a.id===id);P.assets=r.assets;const c={id:crypto.randomUUID().slice(0,8),asset:id,start:0,end:Math.min(a.duration,8),text:'',mute:false};P.timeline.push(c);markDirty();renderAssets();select(c.id)}finally{pendingMutations--;$('save').disabled=lastJob}}
async function previewAsset(id){
 playing=false;pauseAllPreviewVideos();
 const v=activeVideo||$('video');
 v.controls=true;delete v.dataset.speechEnd;delete v.dataset.speechPlay;delete v.dataset.resumePlay;
 v.volume=1;v.playbackRate=1;v.style.transform='';v.style.transformOrigin='50% 50%';
 delete v.dataset.clip;delete v.dataset.fallbackUrl;selected=null;
 v.src=`/media/${P.id}/${id}`;v.dataset.seek='0';v.currentTime=0;v.muted=false;
 $('emptyPreview').style.display='none';$('previewStatus').textContent='المصدر الأصلي';$('overlay').textContent='';renderLayerPreview();
}
function seek(t){
 if(!P.timeline.length)return;
 globalTime=Math.max(0,Math.min(t,duration()-.001));
 let acc=0,clipIdx=0,c=P.timeline[0];
 for(let i=0;i<P.timeline.length;i++){
  const item=P.timeline[i];
  if(globalTime<acc+item.end-item.start){c=item;clipIdx=i;break;}
  acc+=item.end-item.start;
 }
 const url=mediaUrlForAsset(P.id,c.asset);
 const target=c.start+globalTime-acc;
 const canSwap=standbyVideo&&activeVideo&&activeVideo.dataset.clip!==c.id&&standbyVideo.dataset.clip===c.id&&standbyVideo.readyState>=2&&(standbyVideo.getAttribute('src')===url||standbyVideo.getAttribute('src')===`/media/${P.id}/${c.asset}`);
 if(canSwap)swapPreviewVideos();
 const v=activeVideo||$('video');
 v.controls=false;delete v.dataset.speechEnd;delete v.dataset.speechPlay;delete v.dataset.resumePlay;
 v.dataset.seek=String(target);v.dataset.asset=c.asset;v.dataset.pid=P.id;v.dataset.fallbackUrl=`/media/${P.id}/${c.asset}`;
 if(!canSwap){
  if(v.getAttribute('src')!==url)v.src=url;
  if(v.readyState>=1)v.currentTime=target;
 }else if(v.readyState>=1&&Math.abs(v.currentTime-target)>.06){
  v.currentTime=target;
 }
 v.muted=!!c.mute;v.playbackRate=Math.max(.25,Math.min(4,Number(c.speed)||1));v.dataset.clip=c.id;
 preloadNextClip(clipIdx);
 $('emptyPreview').style.display='none';$('previewStatus').textContent='مسودة قابلة للتعديل';
 updateOverlay(c,globalTime-acc,clipIdx);
 $('clock').textContent=`${fmt(globalTime)} / ${fmt(duration())}`;$('scrub').max=duration();$('scrub').value=globalTime;
 updatePlayhead();syncVoiceover();
 if(playing){
  v.play().then(()=>startPreviewLoop()).catch(()=>{playing=false;$('voicePreview').pause();$('play').textContent='▶'});
 }
}
function bindPreviewVideo(v){
 if(!v)return;
 v.onloadedmetadata=()=>{
  if(v.dataset.seek!==undefined)v.currentTime=+v.dataset.seek;
  if(v!==activeVideo)return;
  if(v.dataset.speechPlay)playSpeechPreview();
  else if(v.dataset.resumePlay){delete v.dataset.resumePlay;if(playing)v.play().then(()=>startPreviewLoop()).catch(()=>{playing=false;$('voicePreview').pause();$('play').textContent='▶'});}
 };
 v.onerror=()=>{
  const curSrc=v.getAttribute('src')||'';
  if(curSrc.startsWith('/api/proxy/')&&v.dataset.fallbackUrl){
   if(v.dataset.pid&&v.dataset.asset)proxyFailed.add(`${v.dataset.pid}/${v.dataset.asset}`);
   const shouldResume=playing&&v===activeVideo;
   v.src=v.dataset.fallbackUrl;
   if(shouldResume)v.dataset.resumePlay='1';
   return;
  }
  if(v===activeVideo&&curSrc)toast('المتصفح ما قدر يعرض هالمقطع. تأكد الـSSD مربوط وتنسيق الفيديو مدعوم.');
 };
 v.ontimeupdate=()=>{
  if(v!==activeVideo)return;
  if(v.dataset.speechEnd&&v.currentTime>=+v.dataset.speechEnd){v.pause();delete v.dataset.speechEnd;}
  if(!playing)return;
  const i=P.timeline.findIndex(c=>c.id===v.dataset.clip);if(i<0)return;
  const c=P.timeline[i];
  globalTime=P.timeline.slice(0,i).reduce((n,x)=>n+x.end-x.start,0)+v.currentTime-c.start;
  $('clock').textContent=`${fmt(globalTime)} / ${fmt(duration())}`;$('scrub').value=globalTime;
  updatePlayhead();syncVoiceover();
  if(v.currentTime>=c.end-.04){
   if(i===P.timeline.length-1){playing=false;pauseAllPreviewVideos();$('play').textContent='▶';}
   else seek(P.timeline.slice(0,i+1).reduce((n,x)=>n+x.end-x.start,0)+.001);
  }
 };
 v.onended=()=>{if(v===activeVideo&&playing&&globalTime<duration()-.1)seek(globalTime+.06)};
 v.onwaiting=()=>{if(v===activeVideo)$('voicePreview').pause()};
 v.onplaying=()=>{if(v===activeVideo){syncVoiceover();if(playing)startPreviewLoop();}};
 v.onseeked=()=>{if(v===activeVideo)syncVoiceover()};
}
bindPreviewVideo(activeVideo);bindPreviewVideo(standbyVideo);
$('play').onclick=()=>{if(!P?.timeline.length)return;playing=!playing;$('play').textContent=playing?'❚❚':'▶';if(playing)seek(globalTime>=duration()-.05?0:globalTime);else pauseAllPreviewVideos()};$('scrub').oninput=()=>seek(+$('scrub').value);
async function save(){
 if(!P)return;if(pendingMutations)throw Error('انتظر فحص المقطع قبل الحفظ');
 const payload={id:P.id,work_id:P.active_work_id,...(P.active_work_id?{work_title:$('workTitle').value}:{}),timeline:P.timeline,layers:P.layers||[],profile_colors:P.profile.colors,ratio:P.ratio,motion_style:P.motion_style||'plain',renderer:P.renderer||'basic',export_settings:P.export_settings||{resolution:'1080',fps:30},typography:P.typography,voiceover:readVoiceover(),market:readMarket()};
 if(P.style_pack!==undefined)payload.style_pack=P.style_pack;
 if(P.caption_track!==undefined)payload.caption_track=P.caption_track;
 if(P.v2_clips!==undefined)payload.v2_clips=P.v2_clips;
 if(P.audio_tracks!==undefined)payload.audio_tracks=P.audio_tracks;
 if(P.film_finish!==undefined)payload.film_finish=P.film_finish;
 P=await api('/api/save',payload);
 dirty=false;syncStatusSnapshot(P,activeJob);editHistory.accept(editorState());updateSaveState();renderWorks();renderReview();renderResults();
}
function editClip(event){if(lastJob)return;const c=P?.timeline.find(c=>c.id===selected);if(!c)return;const start=+$('trimStart').value,end=+$('trimEnd').value,a=P.assets.find(a=>a.id===c.asset);if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start||end>a.duration+.05){toast('وقت القص خارج مدة المقطع');return}const timed=('textStart' in c)||('textEnd' in c)||['textStart','textEnd'].includes(event?.target?.id);let ts=+$('textStart').value,te=+$('textEnd').value;if(['trimStart','trimEnd'].includes(event?.target?.id)&&timed){te=Math.min(te,end-start);if(ts>=te)ts=0;$('textStart').value=ts;$('textEnd').value=te}if(timed&&!(0<=ts&&ts<te&&te<=end-start+.001)){toast('وقت ظهور واختفاء النص لازم يكون داخل مدة المقطع');return}if(timed){c.textStart=ts;c.textEnd=te;if(!['remotion','hybrid','hyperframes'].includes(P.renderer))P.renderer=studioHealth?.hybrid?'hybrid':'hyperframes';$('renderer').value=P.renderer}Object.assign(c,{text:$('caption').value,motion:$('clipMotion').value,start,end,mute:$('mute').checked,textY:+$('textY').value});markDirty();renderTimeline();if((activeVideo||$('video')).dataset.clip!==c.id||['trimStart','trimEnd'].includes(event?.target?.id)){select(c.id)}else updateOverlay(c);renderReview()}
['caption','trimStart','trimEnd','mute','textY','clipMotion','textStart','textEnd'].forEach(id=>$(id).onchange=editClip);['caption','textStart','textEnd','textY'].forEach(id=>$(id).oninput=editClip);
function move(delta){if(lastJob)return;const i=P.timeline.findIndex(c=>c.id===selected),j=i+delta;if(i<0||j<0||j>=P.timeline.length)return;[P.timeline[i],P.timeline[j]]=[P.timeline[j],P.timeline[i]];markDirty();select(selected);renderReview()}
$('earlier').onclick=()=>move(-1);$('later').onclick=()=>move(1);$('remove').onclick=()=>{if(!selected||lastJob)return;P.timeline=P.timeline.filter(c=>c.id!==selected);selected=null;markDirty();playing=false;pauseAllPreviewVideos();renderTimeline();if(P.timeline.length)select(P.timeline[0].id);else{resetWorkPreview();$('clipName').textContent='اختار مقطع بالتايم لاين'}};
$('renderer').onchange=()=>{if(!P)return;P.renderer=$('renderer').value;if(P.renderer==='basic'){P.export_settings={resolution:'1080',fps:30};$('exportResolution').value='1080';$('exportFps').value='30'}$('exportResolution').options[0].textContent=P.renderer==='basic'?'720p · بسيط':'1080p';markDirty()};$('ratio').onchange=()=>{P.ratio=$('ratio').value;markDirty();$('frame').classList.toggle('landscape',P.ratio==='16:9')};$('search').oninput=()=>P&&renderAssets();$('identityTab').onclick=()=>switchTab(false);$('editTab').onclick=()=>switchTab(true);
$('save').onclick=task(async()=>{await save();toast('انحفظت التعديلات')});$('undo').onclick=task(()=>undoEditor());$('redo').onclick=task(()=>redoEditor());$('rescan').onclick=task(async()=>{if(dirty)await save();P=await api('/api/rescan',{id:P.id});renderAssets()});
$('analyze').onclick=task(()=>startAnalysis(false));$('analyzeAll').onclick=task(()=>startAnalysis(true));$('draft').onclick=task(async()=>{if(!P)return;await startVideoJob('draft',async()=>{if(dirty)await save();return api('/api/draft',{id:P.id,request:$('brief').value,assets:[...chosen]})})});$('produce').onclick=task(async()=>{if(!P)return;if(!chosen.size)throw Error('اختار مقاطع من المكتبة حتى يستخدمها الإيجنت');if(!$('brief').value.trim())throw Error('اكتب فكرة الفيديو أولاً');await startVideoJob('produce',async()=>{await save();return api('/api/produce',{id:P.id,request:$('brief').value,assets:[...chosen]})})});$('export').onclick=task(async()=>{if(!P)return;await startVideoJob('export',async()=>{await save();return api('/api/export',{id:P.id,work_id:P.active_work_id})})});
const JOB_NAMES={create:'الإيجنت يصنع فيديوك',transcribe:'تفريغ الكلام محلياً',cutout:'عزل الشخص ومعالجة الخلفية',produce:'الإيجنت يجهّز فيديوك',draft:'تصميم مسودة الفيديو',export:'تصدير تعديلاتك',analyze:'تحليل المشروع ومقاطعه',memory:'ترتيب ذاكرة المشروع',review:'مراجعة الفيديو','voiceover-script':'كتابة التعليق حسب هوية المشروع','voiceover-import':'استيراد التعليق الصوتي','voiceover-generate':'توليد التعليق عبر VoiceStudio'};
function updateJobClock(){if(!activeJob?.started){$('jobElapsed').textContent='';return}const elapsed=Math.max(0,(activeJob.running?Date.now()/1000:activeJob.finished||Date.now()/1000)-activeJob.started);$('jobElapsed').textContent=`${activeJob.running?'صارله':'استغرق'} ${fmt(elapsed)}`}
function showJob(j={}){const running=!!j.running;activeJob=j;$('job').hidden=!j.message||dismissedJob===String(j.started);$('jobTitle').textContent=running?(JOB_NAMES[j.kind]||'الإيجنت يشتغل'):j.error?'العملية توقفت':'كمل الشغل';const message=j.error||j.message||'';if($('jobMessage').textContent!==message)$('jobMessage').textContent=message;$('jobProgress').hidden=!running;const bar=$('jobProgress').firstElementChild;if(Number.isFinite(j.progress)){bar.style.animation='none';bar.style.transform='none';bar.style.width=j.progress+'%';$('jobProgress').setAttribute('aria-valuenow',j.progress)}else{bar.style.animation='';bar.style.transform='';bar.style.width='';$('jobProgress').removeAttribute('aria-valuenow')}$('jobHint').hidden=!running;$('jobHint').textContent=j.kind==='export'?((j.phase?({prepare:'تحضير المقاطع',bundle:'تجهيز المحرك',frames:'رسم وضغط الفريمات',encode:'ضغط الملف',audio:'تجميع الصوت',verify:'فحص الناتج'}[j.phase]||j.phase)+' · ':'')+(j.concurrency?j.concurrency+' عمّال رسم · ':'')+(j.clip_cache?.hits?'إعادة استخدام '+j.clip_cache.hits+' مقاطع محضّرة · ':'')+'4K و60 فريم يحتاجن وقت أكثر. النسبة من محرك الرسم؛ بعدها يكمل الصوت وفحص الملف.'):'الوقت يعتمد على طلبك وطول الفيديو. تگدر تبقى هنا أو ترجع للمشروع بعدين.';$('job').classList.toggle('error',!!j.error);$('job').classList.toggle('running',running);updateJobClock();$('voiceGenerate').disabled=running||pendingMutations>0||!voiceService?.ready;['analyze','analyzeAll','draft','produce','export','preflightBtn','exportQaBtn','save','undo','redo','rescan','review','saveResult','refreshMemory','saveMemory','approveChosen','analyzeReferences','voiceScript','voiceFile','saveVoice','newWork','workTitle','cutout','splitClip','duplicateClip','earlier','later','remove','caption','trimStart','trimEnd','mute','textY','clipMotion','textStart','textEnd','captionFont','captionStyle','editFont','motionStyle','renderer','ratio','addTextLayer','addImageLayer','addIconLayer','layerName','layerText','layerFont','layerFontSize','layerColor','layerStart','layerEnd','layerX','layerY','layerWidth','layerOpacity','layerRotation','layerMotion','layerEnabled','detachCaption','removeClipCaption','layerEnterDuration','layerExitDuration','layerExitMotion','splitLayer','replayLayer','wordifyLayer','replaceLayerImage','linkVideo','exportResolution','exportFps','transcribeClip','captionsFromSpeech','groupX','groupY','groupScale','singleLayer','layerForward','layerBack','duplicateLayer','deleteLayer',...Object.values(VOICE_FIELDS),'voiceEnabled','voiceAsset'].forEach(id=>$(id)&&($(id).disabled=running||pendingMutations>0));document.querySelectorAll('[data-open-work]').forEach(b=>b.disabled=running||b.dataset.openWork===P?.active_work_id);document.querySelectorAll('[data-work-wf]').forEach(b=>{const baseDis=b.dataset.baseDisabled==='1';b.disabled=running||pendingMutations>0||baseDis});document.querySelectorAll('[data-preset],[data-text-position],[data-layer-preset],[data-caption-delete]').forEach(b=>b.disabled=running);lastJob=running;window.refreshStudioUI?.(j);syncQuickLayerBar();if(!running)pumpTimelineMedia()}
setInterval(updateJobClock,1000);
async function startVideoJob(kind,work){startingJob=true;const started=Date.now()/1000;showJob({running:true,kind,started,message:'أحفظ تعديلاتك وأجهّز الطلب…'});try{const result=await work();showJob(result);if(!result.running&&!result.error&&!dirty){const latest=await api('/api/project/'+P.id);P=latest.project;syncStatusSnapshot(P,latest.job);render();if(kind==='create'&&P.timeline.length)select(P.timeline[0].id);showJob(latest.job)}}catch(e){showJob({running:false,kind,started,finished:Date.now()/1000,message:'الطلب ما بدأ',error:e.message});throw e}finally{startingJob=false}}

async function applyPolledProject(r,was){
 if(!P||r.project.id!==P.id)return;
 showJob(r.job);
 syncStatusSnapshot(r.project,r.job);
 if(!was&&!r.job.running&&!dirty&&!playing&&r.project.edit_fingerprint!==P.edit_fingerprint){P=r.project;selected=null;render();toast('وصلت مسودة أو تعديلات جديدة من المحادثة')}
 if(!was&&!r.job.running&&(r.project.project_memory?.revision!==P.project_memory?.revision||JSON.stringify(r.project.memory_document_warnings)!==JSON.stringify(P.memory_document_warnings))){P.project_memory=r.project.project_memory;P.memory_view=r.project.memory_view;P.memory_document_warnings=r.project.memory_document_warnings;renderMemory()}
 if(was&&!r.job.running){
  if(dirty){
   const colors=P.profile.colors;P.profile=r.project.profile;P.profile.colors=colors;P.project_memory=r.project.project_memory;P.memory_view=r.project.memory_view;P.video_analyses=r.project.video_analyses;P.analysis_at=r.project.analysis_at;P.assets=r.project.assets;
   if(['voiceover-script','voiceover-import','voiceover-generate'].includes(r.job.kind)){P.voiceover=r.project.voiceover;P.voiceover_assets=r.project.voiceover_assets;P.voiceover_script_notes=r.project.voiceover_script_notes;renderVoiceover();renderVoiceTrack()}
   renderMemory();renderAnalysisState();toast('كمل الشغل وانحفظت معرفة المشروع؛ تعديلات التايم لاين بعدهن عندك');return;
  }
  P=r.project;render();
  if(['draft','produce','create','cutout'].includes(r.job.kind)&&P.timeline.length)select(r.job.kind==='cutout'&&P.timeline.some(c=>c.id===r.job.clip_id)?r.job.clip_id:P.timeline[0].id);
  await list();
 }
}
setInterval(task(async()=>{
 if(!P||startingJob)return;
 const pid=P.id,was=lastJob;
 let st=null;
 try{st=await api('/api/status/'+pid);}catch{st=null;}
 if(!P||P.id!==pid)return;
 if(!st){
  const r=await api('/api/project/'+pid);
  await applyPolledProject(r,was);
  return;
 }
 const job=st.job||{};
 const isRunning=!!(st.running??job.running);
 const jobChanged=isRunning!==was||job.started!==activeJob?.started||job.message!==activeJob?.message||job.progress!==activeJob?.progress||job.stage!==activeJob?.stage||job.error!==activeJob?.error;
 if(jobChanged)showJob(job);
 const rev=st.revision??st.memory_revision??0;
 const activeWork=st.active_work_id??null;
 const updatedAt=st.updated_at??null;
 const workCount=st.work_count??null;
 const exportCount=st.export_count??null;
 const prev=lastStatusSnapshot?.pid===pid?lastStatusSnapshot:null;
 const jobFinished=was&&!isRunning;
 const metaChanged=prev
  ?(rev!==prev.revision||activeWork!==prev.active_work_id||updatedAt!==prev.updated_at||workCount!==prev.work_count||exportCount!==prev.export_count||isRunning!==prev.running)
  :(rev!==(P.project_memory?.revision??0)||(activeWork&&activeWork!==P.active_work_id)||(updatedAt&&P.updated&&updatedAt!==P.updated));
 lastStatusSnapshot={pid,revision:rev,active_work_id:activeWork,updated_at:updatedAt,work_count:workCount,export_count:exportCount,running:isRunning};
 if(!jobFinished&&(!metaChanged||isRunning))return;
 const r=await api('/api/project/'+pid);
 await applyPolledProject(r,was);
}),2500);
function newProject(){$('createDialog').showModal()}$('newProject').onclick=newProject;$('newSide').onclick=newProject;$('cancelCreate').onclick=()=>$('createDialog').close();$('pickFile').onclick=task(async()=>{$('newSource').value=(await api('/api/pick',{folder:false})).path});$('pickFolder').onclick=task(async()=>{$('newSource').value=(await api('/api/pick',{folder:true})).path});$('createForm').onsubmit=task(async e=>{e.preventDefault();const p=await api('/api/create',{name:$('newName').value,source:$('newSource').value});$('createDialog').close();await load(p.id);await startAnalysis(true)});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});document.addEventListener('keydown',e=>{const target=e.target instanceof Element?e.target:document.activeElement;const editing=!!target?.closest('input,textarea,select,[contenteditable]:not([contenteditable=false]),dialog');const action=EditorHistory.shortcut(e,editing);if(!action)return;e.preventDefault();if(e.repeat||!P||lastJob||pendingMutations||startingJob||historyBusy||TUI.dragging)return;if(action==='split'&&layerSelection.size>1){toast('اختار طبقة واحدة حتى تقسم توقيتها');return}const id={undo:'undo',redo:'redo',save:'save',play:'play',split:selectedLayer?'splitLayer':'splitClip',delete:selectedLayer?'deleteLayer':target?.closest('[data-text-clip],[data-legacy-caption]')?'removeClipCaption':'remove'}[action];if(id&&$(id)&&!$(id).disabled)$(id).click()});
async function bootStudio(){$('retryBoot').hidden=true;$('bootProgress').hidden=false;$('bootMessage').textContent='أفتح مشاريعك وذاكرتها المحفوظة…';try{const h=await api('/api/health');studioHealth=h;window._studioHealth=h;if($('studioVersionBadge')&&h.studio_version)$('studioVersionBadge').textContent=`نسخة محلية · ${h.studio_version}`;$('health').textContent=`${h.codex?'●':'○'} الإيجنت   ${h.ffmpeg?'●':'○'} التصدير   ${h.font?'●':'○'} الخط العربي   ${h.transcription?'●':'○'} التفريغ   ${h.hybrid?'●':'○'} الهجين   ${h.hyperframes?'●':'○'} Hyperframes   ${h.remotion?'●':'○'} Remotion   ${h.cutout?'●':'○'} عزل الخلفية`;$('cutout').disabled=!h.cutout;$('cutoutHint').dataset.ready=String(!!h.cutout);if(!h.cutout)$('cutoutHint').textContent='شغّل setup-cutout.command مرة وحدة لتجهيز العزل المحلي';loadDynamicFonts();await list();document.querySelector('header').inert=false;document.querySelector('.shell').inert=false;$('bootScreen').hidden=true}catch(e){$('bootMessage').textContent='ما قدرت أفتح الاستوديو. تأكد الخادم المحلي شغّال، وحاول مرة ثانية.';$('bootProgress').hidden=true;$('retryBoot').hidden=false}}
$('retryBoot').onclick=bootStudio;bootStudio();

function textColor(){const cs=(P?.profile.colors||[]).filter(c=>/^#[a-f0-9]{6}$/i.test(c));const lum=c=>{const n=parseInt(c.slice(1),16);return .2126*(n>>16)+.7152*((n>>8)&255)+.0722*(n&255)};cs.sort((a,b)=>lum(b)-lum(a));return cs[0]&&lum(cs[0])>140?cs[0]:'#ffffff'}
$('linkMedia').onclick=task(async()=>{if(!P)return;const s=await api('/api/pick',{folder:true});if(!s.path)return;if(dirty)await save();P=await api('/api/link',{id:P.id,source:s.path});renderAssets()});

function playSpeechPreview(){const v=activeVideo||$('video');delete v.dataset.speechPlay;v.currentTime=+v.dataset.seek;v.play().catch(()=>toast('اضغط تشغيل بالمعاينة حتى تسمع المحاولة'));}

const MARKET_IDS={platform:'marketPlatform',distribution:'marketDistribution',objective:'marketObjective',segment:'marketSegment',account:'marketAccount',location:'marketLocation',script:'marketScript',script_source:'marketScriptSource'};
function readMarket(){return Object.fromEntries(Object.entries(MARKET_IDS).map(([key,id])=>[key,$(id).value]))}
function renderMarket(){const m={platform:'instagram',distribution:'organic',objective:'awareness',segment:'',account:'',location:'العراق',script:'',script_source:'draft',...(P.market||{})};Object.entries(MARKET_IDS).forEach(([key,id])=>$(id).value=m[key]);$('resultExport').innerHTML=P.exports.slice().reverse().map(e=>`<option value="${esc(e.version)}">${esc(e.version)} · ${fmt(e.duration)}</option>`).join('');}
Object.values(MARKET_IDS).forEach(id=>$(id).onchange=()=>{P.market=readMarket();markDirty();renderReview();renderResults()});
$('review').onclick=task(async()=>{if(!P)return;await save();showJob(await api('/api/review',{id:P.id}))});
function renderReview(){if(!P)return;const r=P.reviews?.at(-1);if(!r){$('reviewReport').innerHTML='<div class="empty">حدد جمهورك واضغط «راجع هالفيديو». تطلعلك ملاحظات وتعديلات بتوقيت واضح.</div>';return}const stale=dirty||r.stale;const score=r.score===null?'—':r.score;const criteria=Object.values(r.criteria);$('reviewReport').innerHTML=`${stale?'<div class="review-stale">الفيديو أو السياق تغيّر. أعد المراجعة حتى تطابق النسخة الحالية.</div>':''}<div class="review-score"><span class="score-number">${score}<small>/ 100</small></span><div><b>مراجعة إبداعية</b><small class="muted">تغطية الأدلة: ${r.coverage}% · ${r.mode==='rendered_export'?'نسخة مصدّرة':'مسودة مخططة'}</small><small class="muted">الدرجة من معايير مراجعة؛ ما تم معايرتها كتوقع انتشار.</small></div></div><p class="review-summary">${esc(r.summary)}</p>${criteria.map(c=>`<div class="criterion"><div class="criterion-head"><span>${esc(c.label)}</span><span>${c.score===null?'يحتاج دليل':c.score+' / 5'}</span></div><details><summary>سبب التقييم</summary>${esc(c.reason)}<br><span>${esc(c.evidence.join(' · '))}</span></details></div>`).join('')}<div class="profile-label">التعديلات المقترحة</div>${r.fixes.map(f=>`<div class="review-fix"><b>${fmt(f.time)} · ${esc(f.change)}</b><br>${esc(f.why)}</div>`).join('')}<div class="profile-label">بدايات مختلفة للاختبار</div>${r.hook_variants.map(s=>`<div class="hook-option">${esc(s)}</div>`).join('')}<details><summary class="muted">الأدلة والمعلومات الناقصة</summary><div class="sample-images">${r.evidence.filter(e=>e.image).slice(0,6).map(e=>`<img src="/review-image/${P.id}/${r.id}/${e.id}.jpg" alt="لقطة عند ${e.t} ثانية" title="${e.t} ثانية">`).join('')}</div><p class="muted">${r.missing.map(esc).join('<br>')}</p></details>`;}
const RATE_LABELS={shares_per_1000_views:'مشاركة / 1000 مشاهدة',orders_per_1000_views:'طلب / 1000 مشاهدة',leads_per_1000_views:'عميل محتمل / 1000 مشاهدة',qualified_messages_per_1000_views:'رسالة مؤهلة / 1000 مشاهدة'};
function matchingResults(){const m=P.market||readMarket();return (P.results||[]).filter(r=>['platform','distribution','objective','segment','location','account'].every(k=>r.market[k]===m[k]))}
function renderResults(){if(!P)return;const rows=matchingResults();const f={awareness:'shares_per_1000_views',messages:'qualified_messages_per_1000_views',leads:'leads_per_1000_views',sales:'orders_per_1000_views'}[(P.market||readMarket()).objective];const windows=[...new Set(rows.map(r=>r.window_hours))].sort((a,b)=>a-b);const cohorts=(P.market?.segment||'').trim()&&(P.market?.account||'').trim()?windows.map(h=>{const values=rows.filter(r=>r.window_hours===h&&r.metrics[f]!==null&&r.metrics[f]!==undefined).map(r=>r.metrics[f]).sort((a,b)=>a-b);const mid=Math.floor(values.length/2);const median=values.length?(values.length%2?values[mid]:(values[mid-1]+values[mid])/2):null;return `<div class="result-item">قياس ${h} ساعة · ${values.length} منشور بأرقام متوفرة<br><span class="result-metric">وسيط ${esc(RATE_LABELS[f])}: ${median===null?'غير متوفر':median.toFixed(2)}</span></div>`}).join(''):'';$('resultSummary').innerHTML=cohorts+rows.slice(-5).reverse().map(r=>{const cost={sales:'cost_per_orders_iqd',leads:'cost_per_leads_iqd',messages:'cost_per_qualified_messages_iqd'}[r.market.objective];return `<div class="result-item">${esc(r.post_key)}<br>${r.views.toLocaleString('en-US')} مشاهدة · ${r.window_hours} ساعة${cost&&r.metrics[cost]!==null?`<br><span class="result-metric">كلفة النتيجة: ${r.metrics[cost].toLocaleString('en-US')} د.ع</span>`:''}</div>`}).join('')||'<div class="muted">بعد ماكو نتائج لهالجمهور. نخلي القياس يبدأ من أرقامك.</div>';}
$('resultForm').onsubmit=task(async e=>{e.preventDefault();await save();const ids={views:'resultViews',followers:'resultFollowers',shares:'resultShares',saves:'resultSaves',qualified_messages:'resultMessages',leads:'resultLeads',orders:'resultOrders',completion_pct:'resultCompletion',spend_iqd:'resultSpend',revenue_iqd:'resultRevenue',window_hours:'resultWindow'};const data=Object.fromEntries(Object.entries(ids).map(([key,id])=>[key,$(id).value===''?null:Number($(id).value)]));Object.assign(data,{id:P.id,market:readMarket(),export_version:$('resultExport').value,post_key:$('resultPost').value,published_at:$('resultPublished').value});P=await api('/api/result',data);dirty=false;renderResults();toast('انحفظت نتيجة المنشور')});

function updateSaveState(){$('saveState').textContent=dirty?'تعديلات غير محفوظة':'محفوظ';$('saveState').classList.toggle('unsaved',dirty)}
function markDirty(group=null){const input=document.activeElement;editHistory.record(editorState(),group||(input?.matches('input,textarea')?input.id:null));dirty=true;updateSaveState();if(P)renderReview()}

const ANALYSIS_LABELS={pending:'بعده ما تحلل',complete:'التحليل محفوظ',transcribed:'الكلام محفوظ · التحليل بعده',error:'يحتاج إعادة محاولة',stale:'الملف تغيّر · أعد التحليل'};
function analysisLabel(status){return ANALYSIS_LABELS[status]||ANALYSIS_LABELS.pending}
function renderAnalysisState(){if(!P)return;const first=!P.analysis_at;$('analyze').textContent=first?'حلّل كل الفيديوات واحفظ الهوية':`أضف معرفة من المختار (${chosen.size})`;$('analyzeAll').hidden=first;$('chosenCount').textContent=`${chosen.size} مختار`;$('analysisHint').textContent=first?`أول تحليل يشمل كل الـ ${P.assets.length} فيديو، حتى إذا علّمت بس بعضها.`:'للفيديو الجديد استخدم «سوّي مسودة» مباشرة. تحليل المختار يضيف معرفة للمشروع، والمحفوظ ما نعيده.';const n=P.assets.filter(a=>a.analysis_status==='complete').length;const speech=P.assets.filter(a=>a.speech_status==='transcribed').length;$('analysisStats').textContent=`${n} / ${P.assets.length} فيديو تحليله محفوظ · ${speech} تفريغ كلام`;}
async function startAnalysis(all){if(!P)return;if(P.analysis_at&&!all&&!chosen.size)throw Error('علّم الفيديوات اللي تريد تحللها من المكتبة');if(dirty)await save();showJob(await api('/api/analyze',{id:P.id,assets:[...chosen],all}));}
$('chooseAll').onclick=()=>{if(!P)return;P.assets.forEach(a=>chosen.add(a.id));renderAssets()};$('clearChosen').onclick=()=>{chosen.clear();if(P)renderAssets()};$('closeTranscript').onclick=()=>$('transcriptDialog').close();
function renderSpeechPicks(p,id){if(!p||p.status!=='transcribed')return '';const preferred=new Set((p.retake_groups||[]).map(g=>g.preferred_candidate).filter(Boolean));return `<details class="speech-picks"><summary>اختيار محاولات الكلام · ${(p.retake_groups||[]).length} إعادة محتملة</summary><p class="muted">${esc(p.note)} الإيجنت يقارن الجمل كاملة ويحافظ على الأرقام والنفي والسياق. الكلمات المترددة ممكن التفريغ الآلي ما يلتقطها.</p>${(p.retake_groups||[]).map(g=>`<p>${esc(g.note)}</p>`).join('')}${(p.candidates||[]).slice(0,200).map(c=>`<div class="speech-segment"><button data-speech-time="${c.listen_start}" data-speech-end="${c.listen_end}" data-asset="${id}">اسمع ${c.start.toFixed(2)} → ${c.end.toFixed(2)}</button><p>${esc(c.text)}${preferred.has(c.id)?'<br><small>مرشح أفضل نصياً · يحتاج سماع</small>':''}${c.signals?.length?`<br><small>${c.signals.map(esc).join(' · ')}</small>`:''}</p></div>`).join('')}${p.candidates?.length>200?'<p class="muted">عرض أول 200 محاولة؛ السياق الكامل متوفر للإيجنت عبر workflow.</p>':''}</details>`;}
async function showTranscript(id){const asset=P.assets.find(a=>a.id===id);const r=await api(`/api/video/${P.id}/${id}`);const record=r.record;$('transcriptName').textContent=asset.name;if(!record){$('transcriptBody').innerHTML='<p class="muted">هذا الفيديو بعده ما تحلل. علّمه بالمكتبة واضغط تحليل.</p>';}else{const t=record.transcript;const analysis=record.analysis;const labels={no_audio:'الفيديو ما بيه مسار صوت',no_speech_detected:'ما انكشف كلام آلياً؛ ممكن صوت أو موسيقى بلا كلام',speech_uncertain:'انكشف احتمال كلام بس التفريغ يحتاج تأكيد',transcribed:'تفريغ آلي بتوقيت الأصل · يحتاج مراجعة'};$('transcriptBody').innerHTML=`${r.stale?'<p class="review-stale">المصدر تغيّر؛ هذا السجل للنسخة السابقة.</p>':''}${record.error?`<p class="review-stale">${esc(record.error)}</p>`:''}${analysis?`<p>${esc(analysis.summary)}</p>${['topics','visual_style','visible_text','speech_notes','uncertainties'].map(k=>`<details><summary>${esc({topics:'المحتوى والأفكار',visual_style:'الستايل',visible_text:'النص الظاهر بالصورة',speech_notes:'ملاحظات الكلام',uncertainties:'معلومات تحتاج تأكيد'}[k])}</summary><p>${(analysis[k]||[]).map(esc).join('<br>')}</p></details>`).join('')}`:''}${renderSpeechPicks(r.speech_picks,id)}${t?`<p class="muted">${esc(labels[t.status]||t.status)}</p><div class="transcript-links"><a href="/transcript/${P.id}/${id}/transcript.txt" download="${esc(asset.name)}.txt">تنزيل TXT</a><a href="/transcript/${P.id}/${id}/transcript.srt" download="${esc(asset.name)}.srt">تنزيل SRT</a></div>${t.segments.map(s=>`<div class="speech-segment"><button data-speech-time="${s.start}" data-speech-end="${s.end+.3}" data-asset="${id}">${fmt(s.start)} → ${fmt(s.end)}</button><p>${esc(s.text)}</p></div>`).join('')}${t.uncertain?.length?`<details><summary>مقاطع غير مؤكدة (${t.uncertain.length})</summary>${t.uncertain.map(s=>`<p>${fmt(s.start)} · ${esc(s.text)}<br><small>${esc(s.reason)}</small></p>`).join('')}</details>`:''}`:'<p>التفريغ بعده ما اكتمل.</p>'}`;document.querySelectorAll('[data-speech-time]').forEach(b=>b.onclick=task(async()=>{await previewAsset(b.dataset.asset);$('video').dataset.seek=b.dataset.speechTime;$('video').dataset.speechEnd=b.dataset.speechEnd;$('video').dataset.speechPlay='1';if($('video').readyState>=1)playSpeechPreview();$('transcriptDialog').close();}));}$('transcriptDialog').showModal();}

const MEMORY_LABELS={about:'شنو المشروع؟',purpose:'هدف المشروع',offers:'شنو يقدّم؟',audience:'لمن موجّه؟',style:'ستايل الفيديوات',voice:'طريقة الكلام',avoid:'شنو نتجنّب؟'};
let memoryDraftOverrides={},memoryEditRevision=null;
function memoryValues(){const m=P.project_memory||{};return Object.fromEntries(Object.keys(MEMORY_LABELS).map(k=>[k,m.overrides?.[k]??m.learned?.[k]??'']))}
function renderMemory(){if(!P)return;const m=P.project_memory||{},v=memoryValues();$('memoryCard').innerHTML=`<div class="memory-title">◈ ذاكرة ${esc(P.name)} <small>محفوظة على جهازك · نسخة ${m.revision||0}</small></div><p>${esc(v.about?v.about.slice(0,220):'أول تحليل يحفظ تعريف المشروع ومعرفته هنا.')}</p>${v.purpose?`<div class="memory-purpose"><b>الهدف:</b> ${esc(v.purpose)}</div>`:'<div class="muted">هدف المشروع بعده يحتاج تحديد.</div>'}<small class="muted">${(P.approved_reference_ids||[]).length} مرجع ستايل معتمد</small>${P.memory_document_warnings?.length?`<p class="review-stale">${P.memory_document_warnings.map(esc).join('<br>')}</p>`:''}<button id="openMemory" class="full" type="button">تعديل ذاكرة المشروع</button><div class="row memory-sub-actions"><button id="openMemoryDocs" type="button">ملفات MD</button><button id="refreshMemory" type="button">تحديث المعرفة</button></div><small class="muted">المسودة تستخدم هالذاكرة تلقائياً. التحديث يرتّب المحفوظ؛ ما يعيد تحليل الفيديوات.</small>`;$('openMemory').onclick=task(()=>openMemory());$('openMemoryDocs').onclick=task(()=>openMemoryDocs());$('refreshMemory').onclick=task(async()=>{if(dirty)await save();showJob(await api('/api/memory',{id:P.id}))});$('refreshMemory').disabled=lastJob;}
async function openMemory(){const latest=(await api('/api/project/'+P.id)).project;P.project_memory=latest.project_memory;P.memory_view=latest.memory_view;const m=P.project_memory||{},values=memoryValues();memoryEditRevision=m.revision;memoryDraftOverrides={...(m.overrides||{})};$('memoryNotes').value=m.notes||'';$('memoryName').textContent=P.name;$('memoryFields').innerHTML=Object.entries(MEMORY_LABELS).map(([k,label])=>`<label>${esc(label)}<span class="memory-origin" id="origin-${k}">${k in memoryDraftOverrides?'مثبت من عندك':'من تحليل الإيجنت · حسب الأدلة'}</span><textarea data-memory="${k}" maxlength="6000" rows="${k==='style'?4:2}">${esc(values[k])}</textarea><button type="button" data-unpin="${k}" class="memory-reset">ارجع لتحليل الإيجنت</button></label>`).join('');$('memoryEvidence').innerHTML=`<p>${(m.learned?.evidence||[]).map(esc).join('<br>')||'المراجع تظهر بعد التحليل.'}</p><p>${(m.learned?.uncertainties||[]).map(esc).join('<br>')}</p>`;document.querySelectorAll('[data-memory]').forEach(input=>input.oninput=()=>{const k=input.dataset.memory;memoryDraftOverrides[k]=input.value;$('origin-'+k).textContent='مثبت من عندك'});document.querySelectorAll('[data-unpin]').forEach(b=>b.onclick=()=>{const k=b.dataset.unpin;delete memoryDraftOverrides[k];document.querySelector(`[data-memory="${k}"]`).value=m.learned?.[k]||'';$('origin-'+k).textContent='من تحليل الإيجنت · حسب الأدلة'});$('memoryDialog').showModal();}
$('closeMemory').onclick=()=>$('memoryDialog').close();$('memoryForm').onsubmit=task(async e=>{e.preventDefault();const p=await api('/api/memory-save',{id:P.id,memory_overrides:memoryDraftOverrides,notes:$('memoryNotes').value,memory_revision:memoryEditRevision});P.project_memory=p.project_memory;P.memory_view=p.memory_view;renderMemory();$('memoryDialog').close();toast('انحفظت ذاكرة المشروع؛ الإيجنت يستخدمها بكل فيديو جديد')});

$('motionStyle').onchange=()=>{if(!P)return;P.motion_style=$('motionStyle').value;markDirty();updateOverlay()};

function renderReferences(){if(!P)return;const ids=P.approved_reference_ids||[];const n=P.assets.filter(a=>ids.includes(a.id)&&a.analysis_status==='complete').length;$('referenceCount').textContent=`${ids.length} مرجع معتمد · ${n} تحليله محفوظ. النجمة تعتمد الستايل؛ مربع الاختيار يحدد شغل الإيجنت.`}
async function setReferences(ids){if(dirty)await save();const updated=await api('/api/references',{id:P.id,assets:ids});P.approved_reference_ids=updated.approved_reference_ids;P.memory_view=updated.memory_view;renderAssets();renderMemory();renderReview();toast('انحفظت مراجع الستايل لهالمشروع')}
async function toggleReference(id){const ids=new Set(P.approved_reference_ids||[]);ids.has(id)?ids.delete(id):ids.add(id);await setReferences([...ids])}
$('approveChosen').onclick=task(async()=>{if(!chosen.size)throw Error('اختار فيديوات المرجع من المكتبة أولاً');await setReferences([...new Set([...(P.approved_reference_ids||[]),...chosen])])});
$('analyzeReferences').onclick=task(async()=>{const ids=P.approved_reference_ids||[];if(!ids.length)throw Error('اعتمد فيديو مرجعي بالنجمة أولاً');if(dirty)await save();showJob(await api('/api/analyze',{id:P.id,assets:ids,all:false}))});
$('closeMemoryDocs').onclick=()=>$('memoryDocsDialog').close();
async function openMemoryDocs(){const result=await api('/api/memory-documents/'+P.id);$('memoryDocTabs').innerHTML=result.files.map(f=>`<button data-memory-file="${esc(f.name)}">${esc(f.name)}</button><a href="/memory-file/${P.id}/${esc(f.name)}" download="${esc(f.name)}">تنزيل</a>`).join(' ');const display=name=>{$('memoryDocText').textContent=result.files.find(f=>f.name===name)?.text?.replace(/<!--\s*\/?sadeq:[^>]+-->/g,'')||'';document.querySelectorAll('[data-memory-file]').forEach(b=>b.classList.toggle('active',b.dataset.memoryFile===name))};document.querySelectorAll('[data-memory-file]').forEach(b=>b.onclick=()=>display(b.dataset.memoryFile));display(result.files[0]?.name);$('memoryDocsDialog').showModal()}


// Local VoiceStudio generation; original imported tracks remain editable.
const VOICE_FIELDS={text:'voiceText',dialect:'voiceDialect',voice:'voiceChoice',voiceProfile:'voiceProfile',direction:'voiceDirection',trimStart:'voiceTrimStart',trimEnd:'voiceTrimEnd',offset:'voiceOffset',gain:'voiceGain',originalGain:'voiceOriginalGain'};
function readVoiceover(){const v={...P.voiceover,asset:$('voiceAsset').value||null,enabled:$('voiceEnabled').checked};for(const [k,id] of Object.entries(VOICE_FIELDS)){v[k]=['text','dialect','voice','voiceProfile','direction'].includes(k)?$(id).value:Number($(id).value);if(typeof v[k]==='number'&&(!Number.isFinite(v[k])||$(id).value===''))throw Error('توقيت أو مستوى التعليق غير صالح')}const a=(P.voiceover_assets||[]).find(a=>a.id===v.asset);if(v.enabled&&!a)throw Error('استورد ملف التعليق أولاً');if(a&&!(0<=v.trimStart&&v.trimStart<v.trimEnd&&v.trimEnd<=a.duration+.001))throw Error('قص التعليق لازم يكون داخل مدة الصوت');if(!(v.offset>=0&&v.offset<=600&&v.gain>=0&&v.gain<=1&&v.originalGain>=0&&v.originalGain<=1))throw Error('توقيت أو مستوى الصوت خارج الحدود');return v}
function renderVoiceover(){const v=P.voiceover;for(const [k,id] of Object.entries(VOICE_FIELDS))$(id).value=v[k];$('voiceEnabled').checked=v.enabled;$('voiceAsset').innerHTML='<option value="">بدون تعليق مستورد</option>'+(P.voiceover_assets||[]).map(a=>`<option value="${a.id}">${esc(a.name)} · ${fmt(a.duration)}</option>`).join('');$('voiceAsset').value=v.asset||'';$('audioKind').value=(P.voiceover_assets||[]).find(a=>a.id===v.asset)?.kind||'voiceover';$('voiceScriptNotes').textContent=(P.voiceover_script_notes||[]).join(' · ');renderVoiceService();voiceTimingHint();syncVoiceover()}
let voiceService=null;
function renderVoiceService(){
 const saved=P?.voiceover?.voiceProfile||'default',rows=voiceService?.voices?.length?voiceService.voices:[{id:'default',name:'صوت مولّد · بدون تقليد شخص'}];
 $('voiceProfile').innerHTML=rows.map(v=>`<option value="${esc(v.id)}">${esc(v.name)}</option>`).join('');
 if(!rows.some(v=>v.id===saved))$('voiceProfile').add(new Option('الصوت المحفوظ غير متصل',saved));
 $('voiceProfile').value=saved;
 $('voiceServiceStatus').textContent=voiceService?.message||'افتح تطبيق VoiceStudio واضغط فحص الاتصال';
 $('voiceGenerate').disabled=!voiceService?.ready||!!lastJob||startingJob||pendingMutations>0;
 const asset=P?.voiceover_assets?.find(a=>a.id===P.voiceover.asset),player=$('voiceGeneratedPreview');
 if(asset){const url='/voiceover/'+P.id+'/'+asset.id;if(player.getAttribute('src')!==url)player.src=url;player.hidden=false}else{player.pause();player.removeAttribute('src');player.hidden=true}
}
$('voiceConnect').onclick=task(async()=>{voiceService=await api('/api/voicestudio');renderVoiceService()});
$('voiceGenerate').onclick=task(async()=>{
 if(!P)return;
 if(!$('voiceText').value.trim())throw Error('اكتب نص التعليق أولاً');
 if($('voiceText').value.length>4096)throw Error('قصّر نص التوليد إلى 4096 حرف أو أقل');
 await startVideoJob('voiceover-generate',async()=>{await save();return api('/api/voiceover-generate',{id:P.id,work_id:P.active_work_id,base_fingerprint:P.edit_fingerprint})});
});
function voiceTimingHint(){const v=P.voiceover,a=(P.voiceover_assets||[]).find(a=>a.id===v.asset),total=duration();let text='',warning=false;if(a&&v.enabled){if(!total)text='ضيف مقاطع للتايم لاين حتى تسمع التعليق ويه الفيديو';else if(v.offset>=total){text='بداية التعليق بعد نهاية الفيديو؛ عدّل التوقيت قبل التصدير';warning=true}else if(v.offset+v.trimEnd-v.trimStart>total+.001){text='التعليق أطول من المساحة المتبقية؛ النهاية تنقص بالتصدير. قصّه أو زِد مدة الفيديو.';warning=true}else text=`التعليق يبدأ ${v.offset.toFixed(1)} وينتهي ${(v.offset+v.trimEnd-v.trimStart).toFixed(1)} ثانية بالفيديو`}$('voiceTimingHint').textContent=text;$('voiceTimingHint').classList.toggle('warning',warning)}
function renderVoiceTrack(){if(!P)return;const v=P.voiceover,a=(P.voiceover_assets||[]).find(a=>a.id===v.asset),total=duration();$('voiceTrack').innerHTML=a&&total?`<button id="openVoiceTrack" class="${v.enabled?'':'inactive'}" style="left:${Math.min(100,v.offset/total*100)}%;width:${Math.max(0,Math.min(v.trimEnd-v.trimStart,total-v.offset)/total*100)}%">🎙 ${esc(a.name)}</button>`:'<button id="openVoiceTrack" class="voice-empty">＋ تعليق صوتي</button>';$('openVoiceTrack').onclick=()=>$('voicePanel').scrollIntoView({behavior:'smooth',block:'start'});voiceTimingHint()}
function syncVoiceover(){const a=$('voicePreview'),v=P?.voiceover,asset=(P?.voiceover_assets||[]).find(a=>a.id===v?.asset),vid=activeVideo||$('video');const timelineMode=!!vid?.dataset.clip;if(!timelineMode||!v?.enabled||!asset){a.pause();if(vid)vid.volume=1;return}vid.volume=v.originalGain;const url=`/voiceover/${P.id}/${asset.id}`;if(a.getAttribute('src')!==url)a.src=url;const elapsed=globalTime-v.offset,target=v.trimStart+elapsed;a.volume=v.gain;const inside=elapsed>=0&&target<v.trimEnd&&globalTime<duration();if(!inside){a.pause();return}if(a.readyState>=1&&Math.abs(a.currentTime-target)>.12)a.currentTime=target;if(playing&&!vid.paused&&!vid.seeking)a.play().catch(()=>{});else a.pause()}
$('voicePreview').onloadedmetadata=syncVoiceover;$('voicePreview').onerror=()=>toast('ملف التعليق ما انعرض؛ جرّب استيراده مرة ثانية');
function editVoice(){try{P.voiceover=readVoiceover();markDirty();renderVoiceTrack();syncVoiceover()}catch(e){toast(e.message);if(!P.voiceover.asset)$('voiceEnabled').checked=false}}
for(const [k,id] of Object.entries(VOICE_FIELDS)){if(['text','dialect','voice','voiceProfile','direction'].includes(k))$(id).oninput=()=>{if(!P)return;P.voiceover[k]=$(id).value;markDirty()};else $(id).onchange=editVoice}
$('voiceEnabled').onchange=editVoice;$('voiceAsset').onchange=()=>{if(!P)return;const a=(P.voiceover_assets||[]).find(a=>a.id===$('voiceAsset').value);Object.assign(P.voiceover,{asset:a?.id||null,enabled:!!a,trimStart:0,trimEnd:a?.duration||0});markDirty();renderVoiceover();renderVoiceTrack()};
$('saveVoice').onclick=task(async()=>{if(!P)return;await save();toast('انحفظت إعدادات الصوت لهالمشروع')});
$('copyVoiceText').onclick=task(async()=>{if(!$('voiceText').value.trim())throw Error('جهّز نص التعليق أولاً');await navigator.clipboard.writeText($('voiceText').value);toast('اننسخ نص التعليق')});$('copyVoiceDirection').onclick=task(async()=>{if(!$('voiceDirection').value.trim())throw Error('اكتب توجيه الأداء أولاً');await navigator.clipboard.writeText($('voiceDirection').value);toast('اننسخ توجيه الأداء')});
$('voiceScript').onclick=task(async()=>{if(!P)return;if(!$('brief').value.trim())throw Error('اكتب فكرة الفيديو فوق حتى الإيجنت يكتب تعليق مناسب');await startVideoJob('voiceover-script',async()=>{await save();return api('/api/voiceover-script',{id:P.id,request:$('brief').value})})});
$('voiceFile').onchange=task(async()=>{const file=$('voiceFile').files[0];if(!file||!P)return;try{if(file.size>20*1024*1024)throw Error('ملف الصوت أكبر من 20 MB');await startVideoJob('voiceover-import',async()=>{await save();const audio=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('ما قدرت أقرأ ملف الصوت'));reader.readAsDataURL(file)});return api('/api/voiceover-import',{id:P.id,name:file.name,audio,kind:$('audioKind').value})})}finally{$('voiceFile').value=''}});

function applyTypography(c){
 const el=$('overlay'),academy=P.typography?.style==='academy',hook=academy&&P.timeline.indexOf(c)===0;
 el.classList.toggle('academy-text',academy);el.classList.toggle('academy-hook',hook);
 const fontName=P.typography?.font||'Hacen Beirut';
 el.style.fontFamily=fontName==='Alexandria'?'Alexandria':fontName!=='Hacen Beirut'?buildPreviewFontStack(fontName):'Brand';
 el.style.fontWeight=academy?(hook?'850':'750'):'400';
 if(academy){el.style.fontSize=($('frame').clientWidth*(hook?88:68)/(P.ratio==='16:9'?1920:1080))+'px';el.style.color='#fff';el.style.setProperty('--brand-dark',P.profile.colors.slice().sort((a,b)=>parseInt(a.slice(1),16)-parseInt(b.slice(1),16))[0]);}
 if(hook){const lines=c.text.split('\n');el.innerHTML='<small class="academy-tag">الأكاديمية · AI</small>'+esc(lines[0])+(lines.length>1?'<br><span class="hook-accent">'+esc(lines.slice(1).join(' '))+'</span>':'');}
}

function renderWorks(){
 $('worksPanel').hidden=!Array.isArray(P.work_list);if($('worksPanel').hidden)return;history.replaceState(null,'','/?project='+P.id+(P.active_work_id?'&work='+P.active_work_id:''));
 const current=P.work_list.find(w=>w.id===P.active_work_id);$('workTitle').value=current?.title||'';$('workTitle').disabled=!current||lastJob;
 const wf=window.studioWorkflow;
 const projDriveBadge=$('worksProjectDriveBadge');
 if(projDriveBadge){
  const target=P.drive_target||current?.drive_target||null;
  const totalBytes=(P.work_list||[]).reduce((sum,w)=>sum+(Number(w.local_size_bytes)||0),0);
  const label=wf?.formatDriveTargetLabel?.(target,null)||target?.short_label||target?.label||'';
  if(label||totalBytes>0){
   projDriveBadge.replaceChildren();
   projDriveBadge.classList.toggle('is-hub',Boolean(target?.is_existing_hub));
   if(label){const sp=document.createElement('span');sp.textContent='Drive: '+label;projDriveBadge.append(sp);}
   if(totalBytes>0){
    const sep=document.createElement('span');sep.className='aw-dot';sep.textContent='·';
    const sz=document.createElement('bdi');sz.dir='ltr';sz.className='bdi-ltr';sz.textContent=wf?.formatBytesLabel?.(totalBytes)||`${(totalBytes/1048576).toFixed(1)} MB`;
    if(label)projDriveBadge.append(sep);
    projDriveBadge.append(sz);
   }
   projDriveBadge.title=target?.path||target?.relative_path||label;
   projDriveBadge.hidden=false;
  }else{projDriveBadge.hidden=true;}
 }
 const query=$('workSearch').value.trim().toLowerCase();
 const listEl=$('videoWorks');
 const items=P.work_list.filter(w=>String(w.title||'').toLowerCase().includes(query));
 if(!items.length){
  const empty=document.createElement('div');empty.className='empty';empty.textContent='بعد ماكو فيديوات. اطلب فيديو من الإيجنت أو ابدأ فيديو جديد.';
  listEl.replaceChildren(empty);
  $('newWork').disabled=lastJob;
  return;
 }
 const cards=items.map(w=>{
  const e=w.latest_export;
  const spLabel=w.style_pack?window.stylePackArabicLabel?.(w.style_pack)||w.style_pack:'';
  const card=document.createElement('article');
  card.className=`video-work${w.active?' active':''}`;
  card.dataset.workCard=String(w.id||'');
  const head=document.createElement('div');head.className='work-card-head';
  const titleWrap=document.createElement('div');titleWrap.className='work-card-title-wrap';
  const titleEl=document.createElement('b');titleEl.textContent=w.title||'فيديو بدون اسم';titleWrap.append(titleEl);
  if(spLabel){const sp=document.createElement('span');sp.className='work-pack-chip';sp.textContent='✦ '+spLabel;titleWrap.append(sp);}
  head.append(titleWrap);
  const stInfo=wf?.resolveWorkStatus?.(w)||{key:w.decision||w.workflow_status||'in_progress',label:w.workflow_status_ar||'قيد العمل'};
  const stPill=document.createElement('span');stPill.className='wf-status-pill';stPill.dataset.status=stInfo.key;stPill.textContent=stInfo.label;
  head.append(stPill);
  card.append(head);
  const meta=document.createElement('div');meta.className='work-meta-row';
  const metaText=[];
  if(w.active)metaText.push('مفتوح الآن');
  metaText.push(w.export_count?`${w.export_count} نسخة مصدّرة`:'مسودة');
  if(e?.duration)metaText.push(fmt(e.duration));
  const summarySpan=document.createElement('span');summarySpan.className='work-meta-summary';summarySpan.textContent=metaText.join(' · ');
  meta.append(summarySpan);
  const sizeLabel=wf?.formatWorkSizeLabel?.(w)||'';
  if(sizeLabel){
   const sz=document.createElement('bdi');sz.dir='ltr';sz.className='bdi-ltr work-size-pill';sz.textContent=sizeLabel;
   meta.append(sz);
  }
  const target=w.drive_target||P.drive_target||null;
  const driveLabel=wf?.formatDriveTargetLabel?.(target,w.drive_archive)||target?.short_label||target?.label||'';
  if(driveLabel){
   const dPill=document.createElement('span');
   dPill.className=`work-drive-pill${target?.is_existing_hub?' is-hub':''}${w.is_archived?' is-archived':''}`;
   dPill.textContent=w.is_archived?(w.drive_archive?.local_cleaned?`✓ ${driveLabel} · منظّف`:`✓ ${driveLabel}`):`☁ ${driveLabel}`;
   dPill.title=w.drive_archive?.path||target?.path||target?.relative_path||driveLabel;
   meta.append(dPill);
  }
  card.append(meta);
  const navRow=document.createElement('div');navRow.className='work-nav-row';
  const openBtn=document.createElement('button');openBtn.type='button';openBtn.dataset.openWork=String(w.id||'');openBtn.disabled=!!(w.active||lastJob);openBtn.textContent=w.active?'مفتوح بالتايم لاين':'فتح التايم لاين';
  openBtn.onclick=task(()=>openWork(w.id));
  navRow.append(openBtn);
  const revUrl=typeof w.review_url==='string'&&w.review_url.startsWith('/review/')?w.review_url:`/review/${encodeURIComponent(P.id)}/${encodeURIComponent(w.id)}`;
  const revLink=document.createElement('a');revLink.className='button-link work-review-link';revLink.href=revUrl;revLink.target='_blank';revLink.rel='noopener noreferrer';revLink.textContent='◎ مراجعة';
  navRow.append(revLink);
  if(e?.version){
   const expLink=document.createElement('a');expLink.className='button-link';expLink.href=`/export/${encodeURIComponent(P.id)}/${encodeURIComponent(e.version)}/final.mp4`;expLink.target='_blank';expLink.rel='noopener';expLink.textContent='آخر تصدير ↗';
   navRow.append(expLink);
  }
  card.append(navRow);
  const wfRow=document.createElement('div');wfRow.className='work-wf-row';
  const busy=!!(lastJob||pendingMutations>0);
  const appBtn=document.createElement('button');appBtn.type='button';appBtn.className=`wf-btn wf-approve${w.decision==='approved'?' is-active':''}`;appBtn.dataset.workWf='approve';appBtn.dataset.baseDisabled='0';appBtn.disabled=busy;appBtn.setAttribute('aria-pressed',String(w.decision==='approved'));appBtn.textContent='✓ موافقة';
  appBtn.onclick=task(()=>wf?.decideWork?.(w.id,'approve'));
  const rejBtn=document.createElement('button');rejBtn.type='button';rejBtn.className=`wf-btn wf-reject${w.decision==='rejected'?' is-active':''}`;rejBtn.dataset.workWf='reject';rejBtn.dataset.baseDisabled='0';rejBtn.disabled=busy;rejBtn.setAttribute('aria-pressed',String(w.decision==='rejected'));rejBtn.textContent='✕ رفض';
  rejBtn.onclick=task(()=>wf?.decideWork?.(w.id,'reject'));
  const hasExport=Boolean((w.export_count||0)>0||e?.version);
  const isCleaned=Boolean(w.is_archived&&w.drive_archive?.local_cleaned);
  const drvBtn=document.createElement('button');drvBtn.type='button';drvBtn.className=`wf-btn wf-drive${isCleaned?' is-active':''}`;drvBtn.dataset.workWf='archive';drvBtn.dataset.baseDisabled=(!hasExport||isCleaned)?'1':'0';drvBtn.disabled=busy||!hasExport||isCleaned;
  drvBtn.textContent=isCleaned?'✓ مؤرشف':(w.is_archived&&w.local_mp4_exists!==false?'☁ تنظيف المحلي':'☁ درايف + تنظيف');
  drvBtn.title=!hasExport?'صدّر الفيديو أولاً قبل الأرشفة للدرايف':(isCleaned?`مؤرشف ومنظّف في ${driveLabel||'Google Drive'}`:`أرشفة إلى ${driveLabel||'Google Drive'} وتنظيف الملف المحلي بعد التحقق`);
  drvBtn.onclick=task(()=>wf?.archiveWork?.(w.id));
  const delBtn=document.createElement('button');delBtn.type='button';delBtn.className='wf-btn wf-delete';delBtn.dataset.workWf='delete';delBtn.dataset.baseDisabled='0';delBtn.disabled=busy;delBtn.textContent='⌫ حذف سريع';delBtn.title='حذف سريع لهذا الفيديو ومخرجاته فقط (الأصل محفوظ)';
  if(wf?.armFastDeleteButton)wf.armFastDeleteButton(delBtn,()=>wf.deleteWork(w.id));
  else delBtn.onclick=task(()=>wf?.deleteWork?.(w.id));
  wfRow.append(appBtn,rejBtn,drvBtn,delBtn);
  card.append(wfRow);
  return card;
 });
 listEl.replaceChildren(...cards);
 $('newWork').disabled=lastJob;
}
function resetWorkPreview(){selectedLayer=null;layerSelection.clear();groupScaleBase=null;selected=null;layerNodeMap.clear();$('layerPreview').replaceChildren();playing=false;globalTime=0;resetPreviewVideos();$('emptyPreview').style.display='flex';$('overlay').textContent='';$('play').textContent='▶';$('clock').textContent=`00:00 / ${fmt(duration())}`;$('scrub').value=0;$('scrub').max=duration();chosen.clear();}
async function openWork(workId){if(dirty)await save();P=await api('/api/work-open',{id:P.id,work_id:workId,base_fingerprint:P.edit_fingerprint});dirty=false;syncStatusSnapshot(P,activeJob);resetWorkPreview();render();if(P.timeline.length)select(P.timeline[0].id);toast('فتحت مسودة الفيديو؛ بقية الفيديوات محفوظة');}
$('newWork').onclick=task(async()=>{if(!P)return;if(dirty)await save();P=await api('/api/work-new',{id:P.id,base_fingerprint:P.edit_fingerprint});dirty=false;syncStatusSnapshot(P,activeJob);resetWorkPreview();render();switchTab(false);$('brief').value='';toast('فيديو جديد بتايم لاين مستقل');});
$('workTitle').oninput=()=>{const w=P?.work_list?.find(w=>w.id===P.active_work_id);if(w)w.title=$('workTitle').value;markDirty()};$('workSearch').oninput=()=>{if(P)renderWorks()};


// Quick tools stay inside the currently open independent video.
function updatePresets(){const c=P?.timeline.find(c=>c.id===selected);document.querySelectorAll('[data-preset]').forEach(b=>b.setAttribute('aria-pressed',String(!!c&&StudioMotion.mode(c,P)===b.dataset.preset)))}
function advancedRenderer(){if(P.renderer==='basic')P.renderer=studioHealth?.hybrid?'hybrid':'hyperframes';$('renderer').value=P.renderer;$('exportResolution').options[0].textContent='1080p'}
for(const b of document.querySelectorAll('[data-preset]'))b.onclick=()=>{const c=P?.timeline.find(c=>c.id===selected);if(!c||lastJob)return;c.motion=b.dataset.preset;$('clipMotion').value=c.motion;advancedRenderer();markDirty();updatePresets();seek(P.timeline.slice(0,P.timeline.indexOf(c)).reduce((n,x)=>n+x.end-x.start,0)+Math.min((c.textEnd??c.end-c.start)-.001,(c.textStart??0)+.5))};
for(const b of document.querySelectorAll('[data-text-position]'))b.onclick=()=>{if(lastJob)return;$('textY').value=b.dataset.textPosition;editClip()};
$('replayMotion').onclick=()=>{const c=P?.timeline.find(c=>c.id===selected);if(!c?.text)return;playing=true;$('play').textContent='❚❚';seek(P.timeline.slice(0,P.timeline.indexOf(c)).reduce((n,x)=>n+x.end-x.start,0)+(c.textStart??0))};
$('ruler').onclick=e=>{if(P?.timeline.length)seek((e.clientX-$('ruler').getBoundingClientRect().left)/pixelsPerSecond)};
$('zoomIn').onclick=()=>{timelineZoom=Math.min(8,timelineZoom*2);if(P)renderTimeline()};$('zoomOut').onclick=()=>{timelineZoom=Math.max(1,timelineZoom/2);if(P)renderTimeline()};
let lastTimelineWidth=0;new ResizeObserver(entries=>{const width=entries[0].contentRect.width;if(width!==lastTimelineWidth){lastTimelineWidth=width;if(P)renderTimeline()}}).observe($('timelineBody'));
for(const [id,delta] of [['previousClip',-1],['nextClip',1]])$(id).onclick=()=>{if(!P?.timeline.length)return;const i=P.timeline.findIndex(c=>c.id===($('video').dataset.clip||selected));select(P.timeline[Math.max(0,Math.min(P.timeline.length-1,i+delta))].id)};
$('splitClip').onclick=()=>{if(!P?.timeline.length||lastJob)return;let offset=0,index=-1;for(let i=0;i<P.timeline.length;i++){const d=P.timeline[i].end-P.timeline[i].start;if(globalTime>=offset&&globalTime<offset+d){index=i;break}offset+=d}if(index<0)return;const c=P.timeline[index],local=globalTime-offset,d=c.end-c.start;if(local<.1||d-local<.1){toast('حرّك المؤشر داخل المقطع؛ خلي 0.1 ثانية على الجهتين');return}if(P.timeline.length>=100){toast('وصلت الحد: 100 مقطع');return}const left=structuredClone(c),right=structuredClone(c);left.end=c.start+local;right.id=crypto.randomUUID().slice(0,8);right.start=left.end;
 const cropText=(part,from,to)=>{if(!c.text)return;const ts=Math.max(c.textStart??0,from),te=Math.min(c.textEnd??d,to);if(te<=ts){part.text='';delete part.textStart;delete part.textEnd}else{part.textStart=ts-from;part.textEnd=te-from;advancedRenderer()}};cropText(left,0,local);cropText(right,local,d);P.timeline.splice(index,1,left,right);markDirty();select(right.id,false);seek(globalTime);toast('انقسم المقطع؛ النص والصوت بقوا حسب التوقيت')};
$('duplicateClip').onclick=()=>{if(lastJob)return;const i=P?.timeline.findIndex(c=>c.id===selected);if(i===undefined||i<0)return;if(P.timeline.length>=100){toast('وصلت الحد: 100 مقطع');return}const copy=structuredClone(P.timeline[i]);copy.id=crypto.randomUUID().slice(0,8);P.timeline.splice(i+1,0,copy);markDirty();select(copy.id)};
$('cutoutMode').onchange=()=>{$('cutoutColorLabel').hidden=$('cutoutMode').value!=='color'};
$('cutout').onclick=task(async()=>{const c=P?.timeline.find(c=>c.id===selected);if(!c)throw Error('اختار مقطع سيلفي من التايم لاين');if($('cutoutHint').dataset.ready!=='true')throw Error('شغّل setup-cutout.command أولاً');await startVideoJob('cutout',async()=>{await save();return api('/api/cutout',{id:P.id,work_id:P.active_work_id,clip_id:c.id,base_fingerprint:P.edit_fingerprint,mode:$('cutoutMode').value,color:$('cutoutColor').value})})});

$('dismissJob').onclick=()=>{dismissedJob=String(activeJob?.started);$('job').hidden=true};

$('editFont').onchange=()=>{if(!P||lastJob)return;P.typography={...(P.typography||{style:'classic'}),font:$('editFont').value};$('captionFont').value=P.typography.font;advancedRenderer();markDirty();updateOverlay()};

 bindLayerUI();bindCaptionUI();bindMotionBank();

const editHistory=new EditorHistory.History(100);let historyBusy=false;
const EDIT_KEYS=['timeline','layers','ratio','renderer','motion_style','typography','voiceover','market','export_settings','style_pack','caption_track','v2_clips','audio_tracks','film_finish'];
function editorScope(){return P?.id+'/'+(P?.active_work_id||'')}
function editorState(){if(!P)return null;return {values:Object.fromEntries(EDIT_KEYS.map(k=>[k,structuredClone(P[k])])),colors:structuredClone(P.profile.colors),title:P.work_list?.find(w=>w.id===P.active_work_id)?.title||''}}
function applyEditorState(state){
 const layer=selectedLayer,ids=[...layerSelection],clip=selected,time=globalTime;Object.assign(P,structuredClone(state.values));P.profile.colors=structuredClone(state.colors);const w=P.work_list?.find(w=>w.id===P.active_work_id);if(w)w.title=state.title;
 dirty=true;resetWorkPreview();render();if(layer&&P.layers.some(l=>l.id===layer)){selectLayer(layer,false);layerSelection=new Set(ids.filter(id=>P.layers.some(l=>l.id===id)));if(!layerSelection.size)layerSelection.add(layer);renderGroupEdit();renderLayersUI(true);}else if(clip&&P.timeline.some(c=>c.id===clip))select(clip,false);else if(P.timeline.length)select(P.timeline[0].id,false);else switchTab(false);if(P.timeline.length)seek(Math.min(time,duration()));
}
async function undoEditor(){
 if(!P||lastJob||pendingMutations||historyBusy)return;let state=editHistory.undo();if(state){applyEditorState(state);toast('تراجعنا عن آخر تعديل؛ تگدر تعيده بـ⌘⇧Z');return}
 if(dirty){toast('ماكو تعديل أقدم بهالجلسة؛ احفظ قبل الرجوع لسجل المسودة');return}
 historyBusy=true;startingJob=true;const previousJob=activeJob;showJob({running:true,kind:'undo',started:Date.now()/1000,message:'أرجع للتعديل المحفوظ السابق…'});const pid=P.id,wid=P.active_work_id,current=editorState();try{const p=await api('/api/undo',{id:pid,work_id:wid,base_fingerprint:P.edit_fingerprint});if(P.id!==pid||P.active_work_id!==wid)return;P=p;dirty=false;resetWorkPreview();editHistory.reset(editorScope(),editorState());editHistory.future.push(current);render();if(P.timeline.length)select(P.timeline[0].id);toast('رجعنا للتعديل المحفوظ السابق')}finally{historyBusy=false;startingJob=false;showJob(previousJob||{})}
}
function redoEditor(){if(!P||lastJob||pendingMutations||historyBusy)return;const state=editHistory.redo();if(!state){toast('ماكو تعديل حتى نعيده');return}applyEditorState(state);toast('رجع التعديل؛ احفظ لما تخلص')}

initTimelineUI();
