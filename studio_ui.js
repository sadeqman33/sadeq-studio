/* User-triggered creation stays separate from editing an existing work. */
const CREATE_DEFAULTS={preset:'product',pace:'balanced',duration:30,captions:'pairs',features:true,icons:true,motion:'riseUp',font:'Hacen Beirut',position:'lower',audio:'original',ratio:'9:16',resolution:'1080',fps:30,output:'render'};
const CREATE_LABELS={product:'عرض منتج',story:'حچي وقصة',educational:'شرح وتعليم',montage:'مونتاج بصري',calm:'هادئ',balanced:'متوازن',energetic:'سريع',off:'بدون كابشن',words:'كلمة بكلمة',pairs:'كلمتين كل مرة',plain:'ثابت',riseUp:'صعود ناعم',blurIn:'تركيز تدريجي',rubberPop:'بروز مرن',lower:'الثلث الأسفل',middle:'قرب الوسط',original:'الصوت الأصلي',mute:'بدون صوت',render:'MP4 + مسودة',draft:'مسودة قابلة للتعديل'};
const STYLE_PACK_CATALOG=[
 {id:'studio-wall-depth',name_ar:'عمق الجدار',name_en:'Studio Wall Depth',summary_ar:'عنوان هندسي عريض خلف المتحدث مع كابشن هادئ بالصدر وحركة كاميرا ناعمة.',caption_theme:'one_loud_word',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#20242c','#d6d1c7']},
 {id:'editorial-spotlight',name_ar:'تغطية تحريرية',name_en:'Editorial Spotlight',summary_ar:'أسلوب تحريري راقي بإطار تركيز رفيع وتباين وزني واضح وومضة ضوء دافئة.',caption_theme:'chest_whisper',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#231f1b','#e2b678']},
 {id:'podcast-rhythm',name_ar:'إيقاع البودكاست',name_en:'Podcast Rhythm',summary_ar:'هوك رقمي بالخلفية وتناوب لقطات ناعم مع شريط تعريف يميني وكابشن سطرين.',caption_theme:'two_tone_stack',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#261f1a','#d8a35d']},
 {id:'glass-clarity',name_ar:'بطاقات زجاجية',name_en:'Glass Clarity',summary_ar:'بطاقات زجاجية ضبابية للأرقام وقوائم التحقق مع وضع PiP وانتقالات سريعة نظيفة.',caption_theme:'frosted_pill',depth_behind_subject:false,origin:'builtin',custom:false,swatches:['#1a222c','#9ecbff']},
 {id:'lounge-prestige',name_ar:'فخامة داكنة',name_en:'Lounge Prestige',summary_ar:'قوس زجاجي شفاف خلف المتحدث مع إضاءة دافئة وتباين خطي فاخر وتحبيب سينمائي.',caption_theme:'soft_glow',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#17151c','#c9a972']},
 {id:'tactile-story',name_ar:'قصة ورقية',name_en:'Tactile Story',summary_ar:'بطاقات ورقية بظلال واقعية وحركة ضبابية اتجاهية مع إبراز كلمة مفتاحية واحدة.',caption_theme:'one_loud_word',depth_behind_subject:false,origin:'builtin',custom:false,swatches:['#f0ebe1','#9e7849']},
 {id:'hairline-editorial',name_ar:'خط شعرة تحريري',name_en:'Hairline Editorial',summary_ar:'إطار هندسي رفيع بسمك بكسل واحد مع كابشن هامس بالصدر وإبراز كلمة واحدة وتوقيت تحريري متزن.',caption_theme:'chest_whisper',depth_behind_subject:false,origin:'builtin',custom:false,swatches:['#1d1c1a','#e6dfd3']},
 {id:'documentary-depth',name_ar:'وثائقي عميق',name_en:'Documentary Depth',summary_ar:'عزل عمق سينمائي مع كشيدة عربية ذكية خلف المتحدث وحركة كاميرا وثائقية هادئة وجسور صوتية ناعمة.',caption_theme:'one_loud_word',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#1b1a17','#d8b480']},
 {id:'device-showcase',name_ar:'عرض تطبيقات',name_en:'Device Showcase',summary_ar:'عرض ثلاثي الأبعاد أنيق للهواتف والحواسيب مع بطاقات أرقام زجاجية ونقرات صوتية ناعمة حسب السرعة.',caption_theme:'frosted_pill',depth_behind_subject:false,origin:'builtin',custom:false,swatches:['#141824','#86c5ff']}
];
const CAPTION_THEME_AR={one_loud_word:'كلمة بارزة',chest_whisper:'همس بالصدر',soft_glow:'توهج ناعم',frosted_pill:'حبة زجاجية',two_tone_stack:'سطرين متباينين'};
const EXTRACT_PACING_AR={high_energy:'سريع وعالي الطاقة',editorial:'تحريري متوازن',calm_story:'هادئ وقصصي'};
const EXTRACT_MOOD_AR={dark_luxury:'داكن فاخر',bright_editorial:'تحريري مشرق',warm_neutral:'دافئ متوازن'};
const EXTRACT_TEMP_AR={warm:'دافئ',cool:'بارد',neutral:'متعادل'};
const EXTRACT_MOTION_AR={subtle_drift:'انسياب هادئ',punch_in:'تكبير وتأكيد',kinetic_snappy:'حركي سريع'};
const QA_CHECK_ORDER=['stream_metadata','black_frames','frozen_frames','audio_loudness','color_fidelity'];
const QA_CHECK_LABELS={stream_metadata:'الحاوية والترميز وألوان BT.709',black_frames:'فحص الفريمات السوداء',frozen_frames:'فحص التجمّد (Frozen Frames)',audio_loudness:'مستوى الصوت والتشويش (LUFS)',color_fidelity:'مطابقة الألوان مع الأصل'};
const QA_STATUS_AR={pass:'نجح ✓',warn:'تنبيه !',fail:'فشل ✕',skipped:'متخطّى —'};
const STUDIO_SWATCH_RE=/^(?:#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+|1\.0+))?\s*\))$/i;
let liveStylePacks=[...STYLE_PACK_CATALOG],preflightBusy=false,extractStyleBusy=false,exportQaBusy=false,lastExtractedPackId='',lastReviewBadgeKey='',extractSourceMode='asset';
let creationIds=new Set(),creationStep=0,creationProject=null,creationBusy=false,studioView='editor';
function safeSwatchColor(val,fallback){return typeof val==='string'&&STUDIO_SWATCH_RE.test(val.trim())?val.trim():fallback}
function isCustomStylePack(pack){return Boolean(pack&&(pack.custom||pack.origin==='extracted_reference'||String(pack.id||'').startsWith('custom-')))}
function studioEl(tag,cls,text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=String(text);return el}
function stylePackIdOf(sp){return typeof sp==='string'?sp:(sp&&typeof sp==='object'?sp.id||'':'')}
function stylePackArabicLabel(sp){
 if(sp&&typeof sp==='object'&&sp.name_ar)return sp.name_ar;
 const id=stylePackIdOf(sp);
 if(!id)return '';
 const found=liveStylePacks.find(x=>x.id===id)||STYLE_PACK_CATALOG.find(x=>x.id===id);
 return found?found.name_ar:id;
}
window.stylePackArabicLabel=stylePackArabicLabel;
window.refreshStylePackBadge=function(project){
 const badge=$('activeStylePackBadge');if(!badge)return;
 const activeWork=project?.work_list?.find(w=>w.id===project?.active_work_id);
 const sp=project?.style_pack||activeWork?.style_pack||project?.creation_settings?.style_pack||'';
 const id=stylePackIdOf(sp);
 if(!id){badge.hidden=true;badge.textContent='';delete badge.dataset.stylePack;return;}
 const label=stylePackArabicLabel(sp);
 badge.textContent='✦ '+label;
 badge.title='حزمة الستايل الفعّالة: '+label+' ('+id+')';
 badge.dataset.stylePack=id;
 badge.hidden=false;
};
function selectCreationStylePack(packId,{toggle=false}={}){
 const input=$('create_style_pack');if(!input)return;
 const next=toggle&&input.value===packId?'':(packId||'');
 input.value=next;
 const btns=new Set([...document.querySelectorAll('#creationStylePacks .style-pack-card'),...($('creationStylePacks')?.children||[])]);
 btns.forEach(btn=>{
  if(!btn?.dataset)return;
  const on=btn.dataset.stylePack===next;
  btn.classList?.toggle('selected',on);
  btn.setAttribute?.('aria-checked',String(on));
 });
 if($('clearStylePack'))$('clearStylePack').hidden=!next;
 const pack=liveStylePacks.find(x=>x.id===next)||STYLE_PACK_CATALOG.find(x=>x.id===next);
 if($('creationStylePackNote')){
  $('creationStylePackNote').textContent=pack
   ?`${pack.name_ar} (${pack.name_en}) · ${pack.summary_ar}`
   :'اختياري · يحافظ على ألوان وهوية مشروعك المحفوظة.';
 }
 creationSummary();rememberCreation();
}
function renderCreationStylePacks(packs){
 const grid=$('creationStylePacks');if(!grid)return;
 const activeId=$('create_style_pack')?.value||'';
 const list=Array.isArray(packs)&&packs.length?packs:STYLE_PACK_CATALOG;
 const cards=list.map(pack=>{
  const fallback=STYLE_PACK_CATALOG.find(x=>x.id===pack.id)||{};
  const customPack=isCustomStylePack(pack);
  const c1=safeSwatchColor(pack.palette?.brand_primary||pack.extracted_palette?.brand_primary||fallback.swatches?.[0],'#20242c');
  const c2=safeSwatchColor(pack.palette?.primary_accent||pack.extracted_palette?.primary_accent||fallback.swatches?.[1],'#bda7ff');
  const themeLbl=CAPTION_THEME_AR[pack.caption_theme||pack.captions?.theme]||'';
  const fontLbl=pack.typography?.display_font||pack.resolved_fonts?.display?.family||'';
  const meta=[pack.name_en,fontLbl,themeLbl,pack.depth_behind_subject?'عمق خلف المتحدث':''].filter(Boolean).join(' · ');
  const selected=pack.id===activeId;
  const btn=studioEl('button',`style-pack-card${selected?' selected':''}${customPack?' is-custom':''}`);
  btn.type='button';
  btn.dataset.stylePack=String(pack.id||'');
  btn.dataset.origin=String(pack.origin||(customPack?'extracted_reference':'builtin'));
  btn.dataset.custom=customPack?'true':'false';
  btn.setAttribute('role','radio');
  btn.setAttribute('aria-checked',String(selected));
  const sw=studioEl('span','sp-swatch');
  sw.style.setProperty('--sp-c1',c1);
  sw.style.setProperty('--sp-c2',c2);
  const body=studioEl('span','sp-body');
  const titleRow=studioEl('span','sp-title-row');
  titleRow.append(studioEl('b','',pack.name_ar||fallback.name_ar||pack.id));
  if(customPack)titleRow.append(studioEl('span','sp-origin-badge','مستخرج'));
  body.append(titleRow,studioEl('small','',pack.summary_ar||fallback.summary_ar||''));
  if(meta)body.append(studioEl('span','sp-meta',meta));
  btn.append(sw,body);
  btn.onclick=()=>selectCreationStylePack(btn.dataset.stylePack,{toggle:true});
  return btn;
 });
 grid.replaceChildren(...cards);
}
async function loadStylePacksForProject(pid){
 try{
  const url=pid?`/api/style-packs?project=${encodeURIComponent(pid)}`:'/api/style-packs';
  const res=await api(url);
  const rows=Array.isArray(res)?res:(Array.isArray(res?.style_packs)?res.style_packs:(Array.isArray(res?.packs)?res.packs:[]));
  if(rows.length){liveStylePacks=rows;renderCreationStylePacks(liveStylePacks);window.refreshStylePackBadge?.(P);}
 }catch{
  renderCreationStylePacks(liveStylePacks);
 }
}
function getReviewPageUrl(project){
 if(!project?.id||!project?.active_work_id)return '';
 const activeWork=project.work_list?.find(w=>w.id===project.active_work_id);
 if(typeof activeWork?.review_url==='string'&&activeWork.review_url.startsWith('/review/'))return activeWork.review_url;
 if(typeof project.review_url==='string'&&project.review_url.startsWith('/review/'))return project.review_url;
 return `/review/${encodeURIComponent(project.id)}/${encodeURIComponent(project.active_work_id)}`;
}
function setReviewNotesBadge(count){
 const badge=$('reviewNotesBadge');if(!badge)return;
 const n=Number(count);
 if(Number.isFinite(n)&&n>0){badge.textContent=String(Math.floor(n));badge.hidden=false;}
 else{badge.textContent='0';badge.hidden=true;}
}
async function syncReviewNotesBadge(pid,wid,key){
 try{
  const res=await api(`/api/review/${encodeURIComponent(pid)}/${encodeURIComponent(wid)}`);
  if(!P||P.id!==pid||P.active_work_id!==wid)return;
  const openCount=Number.isFinite(Number(res?.agent_brief?.open_count))
   ?Number(res.agent_brief.open_count)
   :(Array.isArray(res?.review?.notes)?res.review.notes.filter(n=>n&&n.status!=='resolved').length:0);
  lastReviewBadgeKey=key;
  setReviewNotesBadge(openCount);
 }catch{
  setReviewNotesBadge(0);
 }
}
function refreshReviewPageButton(project){
 const btn=$('openReviewPageBtn');if(!btn)return;
 const url=getReviewPageUrl(project);
 btn.disabled=!url;
 if(!url){lastReviewBadgeKey='';setReviewNotesBadge(0);return;}
 btn.dataset.reviewUrl=url;
 const activeWork=project.work_list?.find(w=>w.id===project.active_work_id);
 const directCount=activeWork?.open_review_notes??project?.open_review_notes??activeWork?.review_open_count??project?.review_open_count;
 const key=`${project.id}/${project.active_work_id}/${project.updated||0}`;
 if(directCount!==undefined&&directCount!==null&&Number.isFinite(Number(directCount))){
  lastReviewBadgeKey=key;
  setReviewNotesBadge(Number(directCount));
 }else if(lastReviewBadgeKey!==key){
  lastReviewBadgeKey=key;
  syncReviewNotesBadge(project.id,project.active_work_id,key);
 }
}
function openReviewPage(){
 const url=getReviewPageUrl(P);
 if(!url){toast('اختار مشروع وفيديو أولاً');return null}
 if(typeof window.open==='function')window.open(url,'_blank','noopener,noreferrer');
 return url;
}
function latestWorkExport(project){
 if(!project)return null;
 const wid=project.active_work_id;
 const activeWork=project.work_list?.find(w=>w.id===wid);
 const list=(project.exports||[]).filter(e=>!wid||!e.work_id||e.work_id===wid);
 if(list.length)return list[list.length-1];
 return activeWork?.latest_export||null;
}
function refreshExportQaButton(project,running=false){
 const btn=$('exportQaBtn');if(!btn)return;
 btn.disabled=!project||!!running||pendingMutations>0;
 const latest=latestWorkExport(project);
 if(latest?.version)btn.dataset.exportVersion=String(latest.version);
 else delete btn.dataset.exportVersion;
}
function getSelectedExtractMode(){
 const checked=document.querySelector('[name="extractSourceMode"]:checked');
 return (checked&&['asset','path','url'].includes(checked.value))?checked.value:extractSourceMode;
}
function syncExtractSourceMode(mode){
 const next=['asset','path','url'].includes(mode)?mode:'asset';
 extractSourceMode=next;
 document.querySelectorAll('[name="extractSourceMode"]').forEach(el=>{el.checked=el.value===next;});
 if($('extractStyleAssetWrap'))$('extractStyleAssetWrap').hidden=next!=='asset';
 if($('extractStylePathWrap'))$('extractStylePathWrap').hidden=next!=='path';
 if($('extractStyleUrlWrap'))$('extractStyleUrlWrap').hidden=next!=='url';
}
function populateExtractStyleAssets(){
 const sel=$('extractStyleAsset');if(!sel)return;
 const assets=Array.isArray(P?.assets)?P.assets:[];
 if(!assets.length){
  const emptyOpt=studioEl('option','','ماكو مقاطع بالمشروع الحالي');emptyOpt.value='';
  sel.replaceChildren(emptyOpt);
  return;
 }
 const prev=sel.value;
 const opts=assets.map(a=>{
  const o=studioEl('option','',`${a.name}${a.duration?' · '+fmt(a.duration):''}`);
  o.value=a.id;
  return o;
 });
 sel.replaceChildren(...opts);
 if(prev&&assets.some(a=>a.id===prev))sel.value=prev;
 else sel.value=assets[0].id;
}
function openExtractStyleDialog(){
 populateExtractStyleAssets();
 const hasAssets=Array.isArray(P?.assets)&&P.assets.length>0;
 syncExtractSourceMode(hasAssets?'asset':'path');
 if($('extractStyleError')){$('extractStyleError').hidden=true;$('extractStyleError').textContent='';}
 if($('extractStyleLoading'))$('extractStyleLoading').hidden=true;
 if($('extractStyleResult'))$('extractStyleResult').hidden=true;
 if($('extractStyleUsePackBtn'))$('extractStyleUsePackBtn').hidden=true;
 lastExtractedPackId='';
 $('extractStyleDialog')?.showModal();
}
function renderExtractStyleResult(res){
 const pack=res?.pack||(res?.id?res:null);
 const metrics=res?.metrics||pack?.extracted_metrics||{};
 if(!pack)return;
 lastExtractedPackId=String(pack.id||'');
 if($('extractStyleResultTitle'))$('extractStyleResultTitle').textContent=`${pack.name_ar||pack.name_en||pack.id} (${pack.id})`;
 const metricsRoot=$('extractStyleMetrics');
 if(metricsRoot){
  const items=[];
  if(metrics.pacing_profile||metrics.median_shot_sec!=null){
   const paceAr=EXTRACT_PACING_AR[metrics.pacing_profile]||metrics.pacing_profile||'متوازن';
   const shot=metrics.median_shot_sec!=null?`${Number(metrics.median_shot_sec).toFixed(1)} ث/لقطة`:'';
   const rate=metrics.cuts_per_10s!=null?`${metrics.cuts_per_10s} قص/10ث`:'';
   items.push(['إيقاع القص',[paceAr,shot,rate].filter(Boolean).join(' · ')]);
  }
  if(metrics.cuts_count!=null)items.push(['القطعات المكتشفة',`${metrics.cuts_count} قطعة`]);
  if(metrics.mood||metrics.color_temp){
   const moodAr=EXTRACT_MOOD_AR[metrics.mood]||metrics.mood||'';
   const tempAr=EXTRACT_TEMP_AR[metrics.color_temp]||metrics.color_temp||'';
   items.push(['المزاج والألوان',[moodAr,tempAr].filter(Boolean).join(' · ')]);
  }
  if(metrics.motion_profile||metrics.motion_energy!=null){
   const motAr=EXTRACT_MOTION_AR[metrics.motion_profile]||metrics.motion_profile||'';
   const energy=metrics.motion_energy!=null?Number(metrics.motion_energy).toFixed(3):'';
   items.push(['طاقة الحركة',[motAr,energy].filter(Boolean).join(' · ')]);
  }
  metricsRoot.replaceChildren(...items.map(([k,v])=>{
   const cell=studioEl('div','extract-metric-card');
   cell.append(studioEl('span','',k),studioEl('b','',v));
   return cell;
  }));
 }
 const swRoot=$('extractStyleSwatches');
 if(swRoot){
  const swList=[
   ['الظلال P5',metrics.p5_hex||pack.extracted_palette?.p5_hex],
   ['السطح',metrics.dominant_surface_hex||pack.extracted_palette?.brand_primary||pack.palette?.brand_primary],
   ['البارز',metrics.accent_hex||pack.extracted_palette?.primary_accent||pack.palette?.primary_accent],
   ['الإضاءة P95',metrics.p95_hex||pack.extracted_palette?.p95_hex]
  ].filter(([,hx])=>typeof hx==='string'&&STUDIO_SWATCH_RE.test(hx.trim()));
  swRoot.replaceChildren(...swList.map(([lbl,hx])=>{
   const chip=studioEl('div','extract-swatch-chip');
   const dot=studioEl('span','extract-swatch-dot');dot.style.backgroundColor=hx.trim();
   const info=studioEl('span','extract-swatch-info');
   const code=studioEl('code','',hx.trim().toUpperCase());code.dir='ltr';
   info.append(studioEl('small','',lbl),code);
   chip.append(dot,info);
   return chip;
  }));
 }
 const rawSheetUrl=typeof res?.contact_sheet_url==='string'?res.contact_sheet_url.trim():'';
 const safeSheetUrl=/^\/(?:style-extract|preflight)\/[A-Za-z0-9._/%-]+$/.test(rawSheetUrl)?rawSheetUrl:'';
 if(safeSheetUrl&&$('extractStyleContactSheet')&&$('extractStyleContactSheetWrap')){
  const bust=safeSheetUrl+(safeSheetUrl.includes('?')?'&':'?')+'t='+Date.now();
  $('extractStyleContactSheet').src=bust;
  if($('extractStyleOpenSheet'))$('extractStyleOpenSheet').href=bust;
  $('extractStyleContactSheetWrap').hidden=false;
 }else if($('extractStyleContactSheetWrap')){
  $('extractStyleContactSheetWrap').hidden=true;
 }
 if($('extractStyleResult'))$('extractStyleResult').hidden=false;
 if($('extractStyleUsePackBtn'))$('extractStyleUsePackBtn').hidden=!lastExtractedPackId;
}
async function runExtractStyle(event){
 if(event?.preventDefault)event.preventDefault();
 if(extractStyleBusy)return null;
 const errEl=$('extractStyleError');
 const showErr=msg=>{if(errEl){errEl.textContent=msg;errEl.hidden=false;}};
 if(errEl){errEl.hidden=true;errEl.textContent='';}
 const name=($('extractStyleName')?.value||'').trim();
 if(!name){showErr('اكتب اسم لحزمة الستايل أولاً');$('extractStyleName')?.focus();return null}
 const mode=getSelectedExtractMode();
 const respectBrand=$('extractStyleRespectBrand')?!!$('extractStyleRespectBrand').checked:true;
 const payload={name,respect_brand_memory:respectBrand};
 if(mode==='asset'){
  const assetId=($('extractStyleAsset')?.value||'').trim();
  if(!P?.id||!assetId){showErr('اختار مقطع من مكتبة المشروع أولاً');return null}
  payload.project_id=P.id;payload.asset_id=assetId;
 }else if(mode==='path'){
  const videoPath=($('extractStylePath')?.value||'').trim();
  if(!videoPath){showErr('اكتب مسار الفيديو المحلي على جهازك');$('extractStylePath')?.focus();return null}
  payload.video_path=videoPath;
  if(P?.id)payload.project_id=P.id;
 }else if(mode==='url'){
  const url=($('extractStyleUrl')?.value||'').trim();
  if(!/^https?:\/\/\S+$/i.test(url)){showErr('الصق رابط فيديو عام صحيح يبدأ بـ http:// أو https://');$('extractStyleUrl')?.focus();return null}
  payload.url=url;
  if(P?.id)payload.project_id=P.id;
 }
 extractStyleBusy=true;
 if($('extractStyleSubmit'))$('extractStyleSubmit').disabled=true;
 if($('extractStyleLoading'))$('extractStyleLoading').hidden=false;
 try{
  const res=await api('/api/extract-style',payload);
  renderExtractStyleResult(res);
  await loadStylePacksForProject(P?.id);
  const newPack=res?.pack||(res?.id?res:null);
  if(newPack?.id&&!liveStylePacks.some(x=>x.id===newPack.id)){
   liveStylePacks=[...liveStylePacks,{...newPack,custom:true,origin:newPack.origin||'extracted_reference'}];
   renderCreationStylePacks(liveStylePacks);
  }
  toast('انحفظت حزمة الستايل المستخرجة وجاهزة بالاختيارات');
  return res;
 }catch(err){
  showErr(err?.message||'تعذّر استخراج الستايل من الفيديو المرجعي');
  return null;
 }finally{
  extractStyleBusy=false;
  if($('extractStyleSubmit'))$('extractStyleSubmit').disabled=false;
  if($('extractStyleLoading'))$('extractStyleLoading').hidden=true;
 }
}
function summarizeQaDetails(chk){
 const d=chk?.details||{};
 const tags=[];
 if(chk?.name==='stream_metadata'){
  if(d.video?.width&&d.video?.height)tags.push(`${d.video.width}×${d.video.height}`);
  if(d.video?.fps)tags.push(`${Number(d.video.fps).toFixed(0)} fps`);
  if(d.video?.codec_name)tags.push(String(d.video.codec_name).toUpperCase());
  if(d.video?.pix_fmt)tags.push(String(d.video.pix_fmt));
  if(d.video?.bt709_ok===true)tags.push('BT.709 ✓');
  else if(d.video?.bt709_ok===false)tags.push('BT.709 ✕');
  if(d.faststart?.ok===true)tags.push('faststart ✓');
  else if(d.faststart?.ok===false)tags.push('بدون faststart');
 }else if(chk?.name==='black_frames'||chk?.name==='frozen_frames'){
  const segs=Array.isArray(d.segments)?d.segments:[];
  tags.push(`${segs.length} مقطع`);
 }else if(chk?.name==='audio_loudness'){
  if(d.integrated_lufs!=null)tags.push(`${Number(d.integrated_lufs).toFixed(1)} LUFS`);
  if(d.true_peak_dbtp!=null)tags.push(`Peak ${Number(d.true_peak_dbtp).toFixed(1)} dBTP`);
 }else if(chk?.name==='color_fidelity'){
  if(d.max_mean_abs_delta!=null)tags.push(`Δmax ${Number(d.max_mean_abs_delta).toFixed(2)}/255`);
  if(d.delta_mean_rgb){
   const r=d.delta_mean_rgb;
   tags.push(`ΔR ${r.r>=0?'+':''}${r.r} · ΔG ${r.g>=0?'+':''}${r.g} · ΔB ${r.b>=0?'+':''}${r.b}`);
  }
 }
 return tags;
}
function renderExportQaReport(qa,versionLabel=''){
 const verdictEl=$('exportQaVerdict'),checksRoot=$('exportQaChecks');
 if(!qa||!verdictEl||!checksRoot)return;
 const overall=['pass','warn','fail'].includes(qa.status)?qa.status:(qa.passed===false?'fail':'pass');
 verdictEl.className=`qa-verdict qa-status-${overall}`;
 verdictEl.dataset.qaStatus=overall;
 const verdictTitles={pass:'التصدير نجح بالفحص النهائي ✓',warn:'التصدير قابل للتسليم مع ملاحظات !',fail:'التصدير فشل بالفحص النهائي ✕'};
 const pill=studioEl('span',`qa-badge qa-badge-${overall}`,QA_STATUS_AR[overall]||overall);
 const textWrap=studioEl('div','qa-verdict-body');
 textWrap.append(studioEl('b','',verdictTitles[overall]),studioEl('p','',qa.summary_ar||''));
 verdictEl.replaceChildren(pill,textWrap);
 verdictEl.hidden=false;
 const byName=new Map((Array.isArray(qa.checks)?qa.checks:[]).filter(c=>c&&c.name).map(c=>[c.name,c]));
 const ordered=[...QA_CHECK_ORDER.map(name=>byName.get(name)||{name,status:'skipped',message_ar:'لم يتم تشغيل هذا الفحص.',warnings:[],failures:[],details:{}}),...(Array.isArray(qa.checks)?qa.checks.filter(c=>c&&c.name&&!QA_CHECK_ORDER.includes(c.name)):[])];
 const cards=ordered.map(chk=>{
  const st=['pass','warn','fail','skipped'].includes(chk.status)?chk.status:'skipped';
  const card=studioEl('article',`qa-check-card qa-status-${st}`);
  card.dataset.qaCheck=chk.name;
  card.dataset.qaStatus=st;
  const head=studioEl('div','qa-check-head');
  const titleWrap=studioEl('div','qa-check-title');
  titleWrap.append(studioEl('b','',QA_CHECK_LABELS[chk.name]||chk.name));
  const keyCode=studioEl('code','qa-check-key',chk.name);keyCode.dir='ltr';
  titleWrap.append(keyCode);
  head.append(titleWrap,studioEl('span',`qa-badge qa-badge-${st}`,QA_STATUS_AR[st]||st));
  card.append(head);
  if(chk.message_ar)card.append(studioEl('p','qa-check-msg',chk.message_ar));
  const tags=summarizeQaDetails(chk);
  if(tags.length){
   const tagRow=studioEl('div','qa-check-tags');
   for(const t of tags){const sp=studioEl('span','qa-detail-pill',t);sp.dir='ltr';tagRow.append(sp);}
   card.append(tagRow);
  }
  const issues=[...(chk.failures||[]).map(x=>['fail',x]),...(chk.warnings||[]).map(x=>['warn',x])];
  if(issues.length){
   const ul=studioEl('ul','qa-check-issues');
   for(const [sev,txt] of issues){ul.append(studioEl('li',`qa-issue-${sev}`,txt));}
   card.append(ul);
  }
  return card;
 });
 checksRoot.replaceChildren(...cards);
 if($('exportQaMeta')){
  const sec=Number.isFinite(qa.elapsed_ms)?` · خلال ${(qa.elapsed_ms/1000).toFixed(2)} ثانية`:'';
  $('exportQaMeta').textContent=`${versionLabel?'نسخة '+versionLabel:'آخر تصدير'}${sec}`;
 }
}
async function runExportQa(){
 if(!P){toast('اختار مشروع أولاً');return null}
 if(lastJob||startingJob||pendingMutations||exportQaBusy){toast('انتظر العملية الحالية تخلص');return null}
 const latest=latestWorkExport(P);
 if(!latest){toast('صدّر الفيديو أولاً حتى نقدر نسوّي الفحص النهائي (QA)');return null}
 const dlg=$('exportQaDialog');
 if(dlg&&!dlg.open)dlg.showModal();
 exportQaBusy=true;
 if($('exportQaRefresh'))$('exportQaRefresh').disabled=true;
 if($('exportQaLoading'))$('exportQaLoading').hidden=false;
 if($('exportQaError')){$('exportQaError').hidden=true;$('exportQaError').textContent='';}
 if($('exportQaVerdict'))$('exportQaVerdict').hidden=true;
 if($('exportQaChecks'))$('exportQaChecks').replaceChildren();
 if($('exportQaMeta'))$('exportQaMeta').textContent='أفحص آخر نسخة مصدّرة تقنياً…';
 try{
  const payload={project_id:P.id,work_id:P.active_work_id};
  if(latest.version)payload.export_version=latest.version;
  const res=await api('/api/export-qa',payload);
  const qa=res?.qa||res;
  if(!qa||!Array.isArray(qa.checks))throw Error('ما رجعت نتائج الفحص النهائي من الخادم');
  renderExportQaReport(qa,latest.version||'');
  return qa;
 }catch(err){
  if($('exportQaError')){$('exportQaError').textContent=err?.message||'تعذّر تنفيذ الفحص النهائي للتصدير';$('exportQaError').hidden=false;}
  if($('exportQaMeta'))$('exportQaMeta').textContent='تأكد ملف التصدير و FFmpeg جاهزين';
  return null;
 }finally{
  exportQaBusy=false;
  if($('exportQaLoading'))$('exportQaLoading').hidden=true;
  if($('exportQaRefresh'))$('exportQaRefresh').disabled=false;
 }
}
async function runPreflightSheet(){
 if(!P){toast('اختار مشروع أولاً');return}
 if(!P.timeline?.length){toast('ضيف مقطع للتايم لاين أولاً قبل المعاينة السريعة');return}
 if(lastJob||startingJob||pendingMutations||preflightBusy){toast('انتظر العملية الحالية تخلص');return}
 playing=false;if(typeof pauseAllPreviewVideos==='function')pauseAllPreviewVideos();else{$('video').pause();$('voicePreview').pause();}$('play').textContent='▶';
 const dlg=$('preflightDialog');
 if(!dlg.open)dlg.showModal();
 preflightBusy=true;
 $('preflightRefresh').disabled=true;
 $('preflightLoading').hidden=false;
 $('preflightError').hidden=true;
 $('preflightImageWrap').hidden=true;
 $('preflightTimestamps').hidden=true;
 $('preflightOpenFull').hidden=true;
 $('preflightMeta').textContent='أجهّز 4–6 لقطات بالطبقات الحقيقية…';
 try{
  if(dirty)await save();
  const res=await api('/api/preflight-sheet',{id:P.id,work_id:P.active_work_id});
  if(!res?.url)throw Error('ما رجعت صورة المعاينة السريعة من الخادم');
  const bust=res.url+(res.url.includes('?')?'&':'?')+'t='+Date.now();
  $('preflightImage').src=bust;
  $('preflightImageWrap').hidden=false;
  $('preflightOpenFull').href=bust;
  $('preflightOpenFull').hidden=false;
  const stamps=Array.isArray(res.timestamps)?res.timestamps:[];
  if(stamps.length){
   $('preflightTimestamps').innerHTML=stamps.map((ts,idx)=>`<button type="button" class="preflight-ts-btn" data-pf-seek="${Number(ts).toFixed(3)}">لقطة ${idx+1} · <bdi dir="ltr">${fmt(Number(ts))}.${String(Math.floor((Number(ts)%1)*10))}</bdi></button>`).join('');
   $('preflightTimestamps').querySelectorAll('[data-pf-seek]').forEach(btn=>btn.onclick=()=>{const target=Number(btn.dataset.pfSeek);if(Number.isFinite(target)){seek(target);dlg.close();}});
   $('preflightTimestamps').hidden=false;
  }
  const sec=Number.isFinite(res.elapsed_ms)?(res.elapsed_ms/1000).toFixed(2):(Number.isFinite(res.elapsed_sec)?Number(res.elapsed_sec).toFixed(2):null);
  $('preflightMeta').textContent=`${stamps.length?stamps.length+' لقطات':''}${sec?(stamps.length?' · ':'')+`اكتملت خلال ${sec} ثانية`:''}`||'جاهزة للفحص قبل التصدير';
 }catch(err){
  $('preflightError').textContent=err?.message||'تعذّر توليد لوحة المعاينة السريعة';
  $('preflightError').hidden=false;
  $('preflightMeta').textContent='تأكد الخادم المحلي والمقاطع جاهزة';
 }finally{
  preflightBusy=false;
  $('preflightLoading').hidden=true;
  $('preflightRefresh').disabled=false;
 }
}
function studioViewTo(name){studioView=name;document.querySelectorAll('[data-studio-view]').forEach(b=>{b.classList.toggle('active',b.dataset.studioView===name);b.setAttribute('aria-pressed',String(b.dataset.studioView===name))});document.querySelector('.workspace').classList.toggle('studio-view-inactive',name!=='editor');$('worksPanel').classList.toggle('studio-view-inactive',name!=='works');$('voicePanel').classList.toggle('studio-view-inactive',name!=='audio');document.querySelector('.iraq-panel').classList.toggle('studio-view-inactive',name!=='review');if(name==='editor'&&P)requestAnimationFrame(()=>renderTimeline());}
function creationOptions(){const opts={...CREATE_DEFAULTS};Object.keys(opts).forEach(k=>{const el=$('create_'+k);opts[k]=el.type==='checkbox'?el.checked:['duration','fps'].includes(k)?+el.value:el.value});const sp=($('create_style_pack')?.value||'').trim();if(sp)opts.style_pack=sp;return opts}
function rememberCreation(){if(creationProject)try{localStorage.setItem('studio-create-'+creationProject,JSON.stringify({request:$('creationBrief').value,settings:creationOptions(),assets:[...creationIds]}))}catch{}}
function creationAssets(){const query=$('creationSearch').value.trim().toLocaleLowerCase();const assets=P.assets.filter(a=>a.name.toLocaleLowerCase().includes(query));$('creationAssets').innerHTML=assets.map(a=>`<label class="creation-asset ${creationIds.has(a.id)?'selected':''}"><input type="checkbox" value="${esc(a.id)}" ${creationIds.has(a.id)?'checked':''}><span class="asset-symbol" aria-hidden="true">▷</span><span><b>${esc(a.name)}</b><small>${a.duration?fmt(a.duration):'يتحلل عند الإنشاء'}${a.reference?' · مرجع':''}</small></span></label>`).join('')||'<p class="muted">ماكو مقاطع تطابق البحث. ضيف فيديو من مكتبة المشروع.</p>';$('creationCount').textContent=`${creationIds.size} / 12 مقطع`;$('creationAssets').querySelectorAll('input').forEach(el=>el.onchange=()=>{if(el.checked&&creationIds.size>=12){el.checked=false;$('creationError').textContent='تگدر تختار لحد 12 مقطع';return}el.checked?creationIds.add(el.value):creationIds.delete(el.value);$('creationError').textContent='';rememberCreation();creationAssets();creationSummary()})}
function creationSummary(){const o=creationOptions();const packLabel=o.style_pack?stylePackArabicLabel(o.style_pack):'مخصص (بدون حزمة)';$('creationSummary').innerHTML=`<div><span>المقاطع</span><b>${creationIds.size} مقطع</b></div><div><span>حزمة الستايل</span><b>${esc(packLabel)}</b></div><div><span>الستايل</span><b>${CREATE_LABELS[o.preset]} · ${CREATE_LABELS[o.pace]}</b></div><div><span>المدة المستهدفة</span><b>حوالي ${o.duration} ثانية</b></div><div><span>الكتابة</span><b>${CREATE_LABELS[o.captions]} · ${o.font}</b></div><div><span>الميزة والحركة</span><b>${o.features?CREATE_LABELS[o.motion]+' · '+CREATE_LABELS[o.position]:'بدون كتابة ميزات'}</b></div><div><span>الملف</span><b dir="ltr">${o.ratio} · ${o.resolution==='4k'?'4K':'1080p'} · ${o.fps} fps</b></div><div><span>الصوت</span><b>${CREATE_LABELS[o.audio]}</b></div>`;$('creationSubmit').textContent=o.output==='draft'?'✦ سوّي المسودة':'✦ سوّي الفيديو';$('creationExportNote').textContent=o.resolution==='4k'?'4K يحتاج وقت ومساحة أكثر. رفع الدقة ما يضيف تفاصيل مو موجودة بالمصدر.':'1080p مناسب للمراجعة السريعة والنشر.';$('creationIconNote').textContent=`${P?.overlay_assets?.filter(a=>a.kind==='icon').length||0} أيقونة بالمشروع · يستخدم المطابق للمعنى فقط`;$('create_icons').disabled=!o.features;$('creationSample').style.fontFamily=`"${o.font}",sans-serif`;$('creationSample').dataset.motion=o.motion;$('creationSample').dataset.stylePack=o.style_pack||'';$('creationSample').classList.toggle('middle',o.position==='middle');$('creationSample').classList.toggle('without-feature',!o.features);$('creationDemoFeature').hidden=!o.features;$('creationDemoCaption').textContent=o.captions==='off'?'':o.captions==='words'?'تفاصيل':'تفاصيل تفرق';document.querySelectorAll('.creation-preset').forEach(el=>el.classList.toggle('selected',el.querySelector('input').checked));}
function creationGo(step){if(step>0&&(!creationIds.size||!$('creationBrief').value.trim())){$('creationError').textContent=!creationIds.size?'اختار المقاطع أولاً':'اكتب الفكرة أو النتيجة اللي تريدها';creationGo(0);(!creationIds.size?$('creationSearch'):$('creationBrief')).focus();return}creationStep=step;document.querySelector('.creation-content').scrollTop=0;document.querySelectorAll('[data-create-page]').forEach(el=>el.hidden=+el.dataset.createPage!==step);document.querySelectorAll('[data-create-step]').forEach(el=>{el.classList.toggle('active',+el.dataset.createStep===step);el.setAttribute('aria-current',+el.dataset.createStep===step?'step':'false')});$('creationBack').hidden=step===0;$('creationNext').hidden=step===2;$('creationSubmit').hidden=step!==2;$('creationStepHint').textContent=['اختار المقاطع واحچِ فكرتك','خلّي الفيديو يشبه ذوقك','راجع اختياراتك وخلّ الباقي للإيجنت'][step];creationSummary()}
function openCreation(output='render'){if(!P){toast('اختار مشروع أو أضف مشروع أولاً');return}if(lastJob||startingJob||pendingMutations){toast('انتظر العملية الحالية تخلص');return}creationProject=P.id;let draft={};try{draft=JSON.parse(localStorage.getItem('studio-create-'+P.id)||'{}')}catch{}const opts={...CREATE_DEFAULTS,...P.creation_settings,...draft.settings,output};Object.keys(CREATE_DEFAULTS).forEach(k=>{const el=$('create_'+k);if(el.type==='checkbox')el.checked=opts[k];else el.value=opts[k]});const savedPack=opts.style_pack||'';if($('create_style_pack'))$('create_style_pack').value=savedPack;renderCreationStylePacks(liveStylePacks);selectCreationStylePack(savedPack);document.querySelectorAll('[name="creationPreset"]').forEach(el=>el.checked=el.value===opts.preset);creationIds=new Set((chosen.size?[...chosen]:draft.assets||[]).filter(id=>P.assets.some(a=>a.id===id)).slice(0,12));$('creationBrief').value=draft.request||$('brief').value||'';$('creationProjectName').textContent=P.name;$('creationSearch').value='';$('creationError').textContent='';creationAssets();creationGo(0);if(typeof pauseAllPreviewVideos==='function')pauseAllPreviewVideos();else{$('video').pause();$('voicePreview').pause();}playing=false;$('play').textContent='▶';loadStylePacksForProject(P.id);$('creationDialog').showModal();}
window.refreshStudioToolbar=function(project,j={}){refreshReviewPageButton(project);refreshExportQaButton(project,!!j?.running);};
window.refreshStudioUI=function(j={}){$('createVideo').disabled=!P||!!j.running||pendingMutations>0;if($('preflightBtn'))$('preflightBtn').disabled=!P||!!j.running||pendingMutations>0;window.refreshStudioToolbar?.(P,j);$('studioWorkCount').textContent=P?.work_list?.length||0;window.refreshStylePackBadge?.(P);const steps=['analysis','planning','layers','render'];const index=steps.indexOf(j.stage);$('creationStages').hidden=j.kind!=='create';document.querySelectorAll('[data-job-stage]').forEach((el,i)=>{el.classList.toggle('current',i===index&&j.running);el.classList.toggle('complete',j.stage==='done'||i<index)});};
(function initStudioUI(){
 // View controls never call markDirty or persist into the project's plan.
 const icon=paths=>`<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
 const switcher=document.createElement('select');switcher.id='projectSwitcher';switcher.setAttribute('aria-label','اختار المشروع');document.querySelector('.project-title').prepend(switcher);
 const syncProjects=()=>{switcher.replaceChildren(...[...document.querySelectorAll('.project-btn')].map(button=>{const option=document.createElement('option');option.value=button.dataset.id;option.textContent=button.childNodes[0].textContent.replace(/^◈\s*/,'').trim();option.selected=button.classList.contains('active');return option}));switcher.disabled=!switcher.options.length};
 new MutationObserver(syncProjects).observe($('projects'),{childList:true});syncProjects();switcher.onchange=task(()=>load(switcher.value));
 const icons={film:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',works:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',audio:'<path d="M9 18V5l12-2v13M9 9l12-2"/><ellipse cx="6" cy="18" rx="3" ry="3"/><ellipse cx="18" cy="16" rx="3" ry="3"/>',review:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',focus:'<path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5"/>',keyboard:'<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 13h.01M10 13h.01M14 13h.01M18 13h.01M8 16h8"/>',export:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',spark:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z"/>'};
 for(const [name,label] of [['editor','المونتاج'],['works','فيديوات المشروع'],['audio','الصوت والتعليق'],['review','المراجعة والنتائج']]){
  const button=document.querySelector(`[data-studio-view="${name}"]`),count=button.querySelector('span');
  button.innerHTML=icon(icons[{editor:'film',works:'works',audio:'audio',review:'review'}[name]])+label;
  if(count)button.append(count);
 }
 $('export').innerHTML=icon(icons.export)+'تصدير الفيديو';
 $('createVideo').innerHTML=icon(icons.spark)+'فيديو بالإيجنت';
 $('showShortcuts').innerHTML=icon(icons.keyboard)+'الاختصارات';
 function focusEditor(enabled){document.body.classList.toggle('studio-focus',enabled);$('focusEditor').setAttribute('aria-pressed',String(enabled));$('focusEditor').innerHTML=icon(icons.focus)+(enabled?'إظهار اللوحات':'وضع التركيز');try{localStorage.setItem('studio-focus',String(enabled))}catch{}if(P)requestAnimationFrame(()=>renderTimeline())}
 let focus=false;try{focus=localStorage.getItem('studio-focus')==='true'}catch{}
 focusEditor(focus);$('focusEditor').onclick=()=>focusEditor(!document.body.classList.contains('studio-focus'));
 $('captionsPanel').addEventListener('toggle',()=>applyTimelineHeight());
 window.updateExportSummary=()=>{const res=$('exportResolution').selectedOptions[0]?.textContent||'1080p';const eng=$('renderer').value==='hybrid'?' · هجين':'';$('exportSettingSummary').textContent=`${res.split(' · ')[0]} · ${$('exportFps').value} fps${eng}`};
 ['exportResolution','exportFps','renderer'].forEach(id=>$(id).addEventListener('change',()=>requestAnimationFrame(window.updateExportSummary)));
 document.addEventListener('pointerdown',e=>{if(!e.target.closest('#exportOptions'))$('exportOptions').open=false});
 const shortcuts=document.createElement('dialog');shortcuts.id='shortcutsDialog';shortcuts.setAttribute('aria-labelledby','shortcutsTitle');
 shortcuts.innerHTML='<div class="panel-title"><b id="shortcutsTitle">اختصارات التعديل</b><button id="closeShortcuts" type="button" aria-label="إغلاق الاختصارات">إغلاق</button></div><dl>'+[['تشغيل / إيقاف','Space'],['حفظ التعديلات','⌘ / Ctrl + S'],['تراجع','⌘ / Ctrl + Z'],['إعادة','⌘ / Ctrl + Shift + Z'],['حذف المحدد','Backspace / Delete'],['تقسيم عند المؤشر','S'],['تكبير / تصغير التايم لاين','+ / −'],['عرض التايم لاين كله','F'],['محاذاة تلقائية','N'],['تقديم / تأخير فريم','← / →'],['تقديم / تأخير 10 فريمات','Shift + ← / →'],['تحديد أكثر من طبقة','Shift + Click']].map(([label,key])=>`<div><dt>${label}</dt><dd>${key}</dd></div>`).join('')+'</dl><p>أثناء الكتابة، اختصارات الحذف والتراجع تشتغل على النص. دبل كلك على طبقة النص حتى تعدّلها مباشرة.</p>';
 document.body.append(shortcuts);$('showShortcuts').onclick=()=>shortcuts.showModal();$('closeShortcuts').onclick=()=>shortcuts.close();
 const timelineTools=document.querySelector('.timeline-tools');
 const editTools=document.createElement('div'),viewTools=document.createElement('div');editTools.className=viewTools.className='studio-tool-group';editTools.setAttribute('aria-label','إضافة وتعديل');viewTools.setAttribute('aria-label','عرض التايم لاين');
 ['openMotionBank','addTextLayer','addImageLayer','addIconLayer','layerFile','splitClip','duplicateClip'].forEach(id=>editTools.append($(id)));
 [...timelineTools.children].forEach(el=>viewTools.append(el));timelineTools.append(editTools,viewTools);

 document.querySelectorAll('[data-studio-view]').forEach(el=>el.onclick=()=>studioViewTo(el.dataset.studioView));studioViewTo('editor');
 document.addEventListener('click',e=>{if(e.target.closest('#openVoiceTrack'))studioViewTo('audio')});
 $('createVideo').onclick=() => openCreation();$('produce').onclick=()=>openCreation();$('draft').onclick=()=>openCreation('draft');
 $('creationClose').onclick=()=>{$('creationDialog').close();rememberCreation()};$('creationDialog').addEventListener('cancel',e=>{if(creationBusy)e.preventDefault();else rememberCreation()});
 $('creationNext').onclick=()=>creationGo(creationStep+1);$('creationBack').onclick=()=>creationGo(creationStep-1);document.querySelectorAll('[data-create-step]').forEach(el=>el.onclick=()=>creationGo(+el.dataset.createStep));
 $('creationSearch').oninput=creationAssets;$('creationChooseAll').onclick=()=>{creationIds=new Set(P.assets.filter(a=>a.name.toLocaleLowerCase().includes($('creationSearch').value.trim().toLocaleLowerCase())).slice(0,12).map(a=>a.id));creationAssets();rememberCreation();creationSummary()};$('creationClear').onclick=()=>{creationIds.clear();creationAssets();rememberCreation();creationSummary()};
 $('creationForm').oninput=()=>{rememberCreation();creationSummary();$('creationError').textContent=''};
 document.querySelectorAll('[name="creationPreset"]').forEach(el=>el.onchange=()=>{$('create_preset').value=el.value;creationSummary();rememberCreation()});
 document.querySelectorAll('#creationStylePacks .style-pack-card').forEach(btn=>btn.onclick=()=>selectCreationStylePack(btn.dataset.stylePack,{toggle:true}));
 if($('clearStylePack'))$('clearStylePack').onclick=()=>selectCreationStylePack('');
 if($('openReviewPageBtn'))$('openReviewPageBtn').onclick=()=>openReviewPage();
 if($('extractStyleBtn'))$('extractStyleBtn').onclick=()=>openExtractStyleDialog();
 if($('openExtractStyleFromLib'))$('openExtractStyleFromLib').onclick=()=>openExtractStyleDialog();
 if($('extractStyleClose'))$('extractStyleClose').onclick=()=>$('extractStyleDialog')?.close();
 if($('extractStyleCancel'))$('extractStyleCancel').onclick=()=>$('extractStyleDialog')?.close();
 $('extractStyleDialog')?.addEventListener('cancel',e=>{if(extractStyleBusy)e.preventDefault();});
 document.querySelectorAll('[name="extractSourceMode"]').forEach(el=>el.onchange=()=>syncExtractSourceMode(el.value));
 if($('extractStylePickFile'))$('extractStylePickFile').onclick=task(async()=>{const picked=await api('/api/pick',{folder:false});if(picked?.path&&$('extractStylePath'))$('extractStylePath').value=picked.path;});
 if($('extractStyleForm'))$('extractStyleForm').onsubmit=e=>runExtractStyle(e);
 if($('extractStyleUsePackBtn'))$('extractStyleUsePackBtn').onclick=()=>{if(lastExtractedPackId){selectCreationStylePack(lastExtractedPackId);}$('extractStyleDialog')?.close();};
 if($('exportQaBtn'))$('exportQaBtn').onclick=task(()=>runExportQa());
 if($('exportQaRefresh'))$('exportQaRefresh').onclick=task(()=>runExportQa());
 if($('exportQaClose'))$('exportQaClose').onclick=()=>$('exportQaDialog')?.close();
 if($('preflightBtn'))$('preflightBtn').onclick=task(()=>runPreflightSheet());
 if($('preflightRefresh'))$('preflightRefresh').onclick=task(()=>runPreflightSheet());
 if($('preflightClose'))$('preflightClose').onclick=()=>$('preflightDialog').close();
 $('creationForm').onsubmit=async e=>{e.preventDefault();if(creationStep!==2){creationGo(creationStep+1);return}if(creationBusy||startingJob||lastJob)return;creationBusy=true;$('creationSubmit').disabled=true;$('creationClose').disabled=true;$('creationError').textContent='';const pid=creationProject,opts=creationOptions();rememberCreation();try{if(P.id!==pid)throw Error('المشروع تغيّر؛ افتح خيارات الإنشاء من جديد');if(!creationIds.size||!$('creationBrief').value.trim())throw Error('اختار المقاطع واكتب الفكرة أولاً');await startVideoJob('create',async()=>{if(dirty)await save();return api('/api/create-video',{id:pid,work_id:P.active_work_id,base_fingerprint:P.edit_fingerprint,request:$('creationBrief').value.trim(),assets:[...creationIds],settings:opts})});$('creationDialog').close();studioViewTo('editor')}catch(error){$('creationError').textContent=error.message}finally{creationBusy=false;$('creationSubmit').disabled=false;$('creationClose').disabled=false}};
})();
