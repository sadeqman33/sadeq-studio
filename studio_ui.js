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
 {id:'device-showcase',name_ar:'عرض تطبيقات',name_en:'Device Showcase',summary_ar:'عرض ثلاثي الأبعاد أنيق للهواتف والحواسيب مع بطاقات أرقام زجاجية ونقرات صوتية ناعمة حسب السرعة.',caption_theme:'frosted_pill',depth_behind_subject:false,origin:'builtin',custom:false,swatches:['#141824','#86c5ff']},
 {id:'realestate-speedramp',name_ar:'تور عقاري سبيد-رامب',name_en:'Real Estate Speed-Ramp Tour',summary_ar:'تور عقاري عالي الطاقة بإحساس 24 إطار يبدأ بعنوان عمق هندسي خلف المتحدث ثم ينطلق بمونتاج سبيد-رامب إيقاعي متسارع وانتقالات ويب وماتش ناعمة ودرجة ألوان تجارية نقية.',caption_theme:'one_loud_word',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#0E141B','#E8C47C']},
 {id:'walktalk-gold-depth',name_ar:'مشي وحوار عمق ذهبي',name_en:'Walk-and-Talk Gold Depth',summary_ar:'أسلوب المشي والحوار بإيقاع متزن وعناوين عمق ذهبية دافئة خلف المتحدث مع كشيدة ذكية وكابشن هامس بالصدر وبطاقات زجاجية وومضة فيلم 35mm دافئة.',caption_theme:'chest_whisper',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#1C1915','#F5E6B8']},
 {id:'luxury-serif-authority',name_ar:'سلطة تحريرية فاخرة',name_en:'Luxury Serif Authority',summary_ar:'إخراج تحريري فخم بخط كوفي-تحريري رصين خلف المتحدث وتنقل متعدد المواقع مع كابشن هامس وإطارات خط شعرة وبطاقات مقارنة زجاجية داكنة وانتقالات فوكس ناعمة.',caption_theme:'chest_whisper',depth_behind_subject:true,origin:'builtin',custom:false,swatches:['#141414','#D4B475']}
];
const CAPTION_THEME_AR={one_loud_word:'كلمة بارزة',chest_whisper:'همس بالصدر',soft_glow:'توهج ناعم',frosted_pill:'حبة زجاجية',two_tone_stack:'سطرين متباينين'};
const EXTRACT_PACING_AR={high_energy:'سريع وعالي الطاقة',editorial:'تحريري متوازن',calm_story:'هادئ وقصصي'};
const EXTRACT_MOOD_AR={dark_luxury:'داكن فاخر',warm_editorial:'تحريري دافئ',clean_commercial:'تجاري نقي',bright_editorial:'تحريري مشرق',warm_neutral:'دافئ متوازن'};
const EXTRACT_TEMP_AR={warm:'دافئ',cool:'بارد',neutral:'متعادل'};
const EXTRACT_MOTION_AR={subtle_drift:'انسياب هادئ',punch_in:'تكبير وتأكيد',kinetic_snappy:'حركي سريع'};
const REF_SYNC_AR={beat_synced:'متزامن مع الإيقاع',hybrid_beat_and_clause:'هجين (إيقاع + كلام)',speech_clause_synced:'حسب جُمل الكلام'};
const REF_MUSIC_AR={music_driven_montage:'مونتاج مدفوع بالموسيقى',speech_dominant_ducked:'كلام أساسي وموسيقى مخفّفة',ambient_minimal:'أجواء هادئة خفيفة',foley_only:'مؤثرات وصوت طبيعي'};
const REF_SFX_AR={whoosh_soft:'همسة حركة (Whoosh)',thump_soft:'ضربة ناعمة (Thump)',pop_subtle:'بوب ناعم (Pop)',tick_muted:'نقرة خافتة (Tick)',riser_soft:'صعود تدريجي (Riser)'};
const REF_ZONE_AR={upper_depth:'أعلى الكادر (عمق)',chest_caption:'منطقة الصدر (كابشن)',lower_third:'الثلث الأسفل',side:'جانبي',none:'غير محدد'};
const REF_SCRIPT_AR={arabic:'عربي',latin:'لاتيني / إنجليزي',mixed_bidi:'عربي + إنجليزي (BiDi)',none:'بدون نص'};
const REF_PLATFORM_AR={pinterest:'Pinterest',pinterest_oembed:'Pinterest',youtube_shorts:'YouTube Shorts',youtube:'YouTube',vimeo:'Vimeo',instagram:'Instagram',tiktok:'TikTok',direct_video:'رابط فيديو مباشر',local:'ملف محلي',local_file:'ملف محلي',project_asset:'مقطع من المشروع',public_web:'رابط عام'};
const REF_ASSET_URL_RE=/^\/(?:ref-gateway|style-extract|preflight)\/[A-Za-z0-9_-]{1,84}\/[A-Za-z0-9._-]+\.(?:png|jpe?g|webp)$/i;
const REF_REVIEW_URL_RE=/^\/review\/[A-Za-z0-9_-]{1,80}\/[A-Za-z0-9_-]{1,80}$/;
const QA_CHECK_ORDER=['stream_metadata','black_frames','frozen_frames','audio_loudness','color_fidelity'];
const QA_CHECK_LABELS={stream_metadata:'الحاوية والترميز وألوان BT.709',black_frames:'فحص الفريمات السوداء',frozen_frames:'فحص التجمّد (Frozen Frames)',audio_loudness:'مستوى الصوت والتشويش (LUFS)',color_fidelity:'مطابقة الألوان مع الأصل'};
const QA_STATUS_AR={pass:'نجح ✓',warn:'تنبيه !',fail:'فشل ✕',skipped:'متخطّى —'};
const STUDIO_SWATCH_RE=/^(?:#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+|1\.0+))?\s*\))$/i;
let liveStylePacks=[...STYLE_PACK_CATALOG],preflightBusy=false,extractStyleBusy=false,exportQaBusy=false,lastExtractedPackId='',lastReviewBadgeKey='',extractSourceMode='asset';
let refGatewaySourceMode='url',refAnalyzeBusy=false,refApplyBusy=false,currentRefAnalysis=null,refGatewayHistoryItems=[];
const refGatewayCache=new Map();
let creationIds=new Set(),creationStep=0,creationProject=null,creationBusy=false,studioView='editor';
function safeSwatchColor(val,fallback){return typeof val==='string'&&STUDIO_SWATCH_RE.test(val.trim())?val.trim():fallback}
function safeRefGatewayAssetUrl(raw){
 if(typeof raw!=='string')return '';
 const s=raw.trim();
 if(!s||s.includes('..')||s.includes('//')||s.includes('\\'))return '';
 return REF_ASSET_URL_RE.test(s)?s:'';
}
function safeRefReviewUrl(raw){
 if(typeof raw!=='string')return '';
 const s=raw.trim();
 return s&&!s.includes('..')&&REF_REVIEW_URL_RE.test(s)?s:'';
}
function isCustomStylePack(pack){return Boolean(pack&&(pack.custom||pack.origin==='extracted_reference'||pack.origin==='reference_gateway'||String(pack.id||'').startsWith('custom-')))}
function studioEl(tag,cls,text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=String(text);return el}
function refBdi(text,cls=''){const el=studioEl('bdi',cls?`bdi-ltr ${cls}`:'bdi-ltr',String(text??''));el.dir='ltr';return el}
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
  const c1=safeSwatchColor(pack.palette?.brand_primary||pack.default_palette?.brand_primary||pack.extracted_palette?.brand_primary||fallback.swatches?.[0],'#20242c');
  const c2=safeSwatchColor(pack.palette?.primary_accent||pack.default_palette?.primary_accent||pack.extracted_palette?.primary_accent||fallback.swatches?.[1],'#bda7ff');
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
  if(customPack)titleRow.append(studioEl('span','sp-origin-badge',pack.origin==='reference_gateway'?'من رابط':'مستخرج'));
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
function getSelectedRefGatewayMode(){
 const checked=document.querySelector('[name="refGatewaySourceMode"]:checked');
 return (checked&&['url','path','asset'].includes(checked.value))?checked.value:refGatewaySourceMode;
}
function syncRefGatewaySourceMode(mode){
 const next=['url','path','asset'].includes(mode)?mode:'url';
 refGatewaySourceMode=next;
 document.querySelectorAll('[name="refGatewaySourceMode"]').forEach(el=>{el.checked=el.value===next;});
 if($('refGatewayUrlWrap'))$('refGatewayUrlWrap').hidden=next!=='url';
 if($('refGatewayPathWrap'))$('refGatewayPathWrap').hidden=next!=='path';
 if($('refGatewayAssetWrap'))$('refGatewayAssetWrap').hidden=next!=='asset';
}
function populateRefGatewayAssets(){
 const sel=$('refGatewayAsset');if(!sel)return;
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
function resolveRefApplyAssetIds(project){
 const assets=Array.isArray(project?.assets)?project.assets:[];
 if(!assets.length)return [];
 const validIds=new Set(assets.map(a=>a.id));
 const picked=[...chosen].filter(id=>validIds.has(id)).slice(0,12);
 if(picked.length)return picked;
 const fromTimeline=[];
 for(const clip of (project.timeline||[])){
  if(clip?.asset&&validIds.has(clip.asset)&&!fromTimeline.includes(clip.asset)){
   fromTimeline.push(clip.asset);
   if(fromTimeline.length>=12)break;
  }
 }
 if(fromTimeline.length)return fromTimeline;
 return assets.slice(0,6).map(a=>a.id);
}
function refreshRefGatewayApplyControls(project=P,running=!!lastJob){
 const btn=$('applyRefStyleBtn'),hint=$('refGatewayApplyHint');
 const assets=Array.isArray(project?.assets)?project.assets:[];
 const targetIds=resolveRefApplyAssetIds(project);
 const hasRef=Boolean(currentRefAnalysis&&(currentRefAnalysis.ref_id||currentRefAnalysis.style_pack_id||currentRefAnalysis.saved_pack?.id));
 if(btn)btn.disabled=!project||!hasRef||!targetIds.length||refApplyBusy||refAnalyzeBusy||!!running||!!startingJob||pendingMutations>0;
 if(!hint)return;
 if(!project){hint.textContent='افتح مشروع أولاً حتى تقدر تطبّق نفس الستايل على لقطاتك الحقيقية.';return;}
 if(!assets.length){hint.textContent=`مشروع «${project.name}» ما بيه مقاطع بعد — أضف مقاطع للمكتبة أولاً.`;return;}
 const chosenCount=[...chosen].filter(id=>assets.some(a=>a.id===id)).length;
 if(chosenCount>0){
  hint.textContent=`سيُطبّق على ${Math.min(12,chosenCount)} مقطع مختار من مشروع «${project.name}» مع الحفاظ على ألوان براندك والطبقات المقفولة.`;
 }else if(Array.isArray(project.timeline)&&project.timeline.length){
  hint.textContent=`سيُطبّق على ${targetIds.length} مقطع من التايم لاين المفتوح في «${project.name}» (أو علّم مقاطع معيّنة من المكتبة).`;
 }else{
  hint.textContent=`سيُطبّق على أول ${targetIds.length} مقطع من مكتبة «${project.name}» مع الحفاظ على ألوان براندك.`;
 }
}
function normalizeRefAnalysis(raw){
 if(!raw||typeof raw!=='object')return null;
 const refId=String(raw.ref_id||'').trim();
 const cached=refId&&refGatewayCache.has(refId)?refGatewayCache.get(refId):null;
 const merged=cached?{...cached,...raw,video:raw.video||cached.video,pacing:raw.pacing||cached.pacing,color:raw.color||cached.color,ocr:raw.ocr||cached.ocr,audio:raw.audio||cached.audio,speech:raw.speech||cached.speech,archetype:raw.archetype||cached.archetype,saved_pack:raw.saved_pack||cached.saved_pack,clone_blueprint:raw.clone_blueprint||cached.clone_blueprint,source:raw.source||cached.source}:raw;
 const archObj=typeof merged.archetype==='object'&&merged.archetype?merged.archetype:{archetype:String(merged.archetype||''),label_ar:String(merged.archetype_label_ar||merged.clone_blueprint?.archetype_label_ar||'')};
 const savedPack=merged.saved_pack&&typeof merged.saved_pack==='object'?merged.saved_pack:null;
 const stylePackId=String(savedPack?.id||merged.style_pack_id||merged.clone_blueprint?.style_pack||'').trim();
 const elapsedSec=Number.isFinite(Number(merged.elapsed_ms))?(Number(merged.elapsed_ms)/1000):(Number.isFinite(Number(merged.elapsed_sec))?Number(merged.elapsed_sec):null);
 return {
  ...merged,
  ref_id:refId,
  title:String(merged.title||merged.name||merged.source?.title||refId||'فيديو مرجعي'),
  source_type:String(merged.source_type||merged.source?.platform||merged.source?.kind||merged.platform||''),
  hook_strip_url:safeRefGatewayAssetUrl(merged.hook_strip_url),
  contact_sheet_url:safeRefGatewayAssetUrl(merged.contact_sheet_url),
  video:merged.video&&typeof merged.video==='object'?merged.video:{duration:merged.duration,aspect:merged.aspect},
  pacing:merged.pacing&&typeof merged.pacing==='object'?merged.pacing:{cuts_count:merged.cuts_count,asl_sec:merged.asl_sec},
  color:merged.color&&typeof merged.color==='object'?merged.color:{},
  ocr:merged.ocr&&typeof merged.ocr==='object'?merged.ocr:null,
  audio:merged.audio&&typeof merged.audio==='object'?merged.audio:{bpm:merged.bpm},
  speech:merged.speech&&typeof merged.speech==='object'?merged.speech:null,
  archetype:archObj,
  saved_pack:savedPack,
  style_pack_id:stylePackId,
  clone_blueprint:merged.clone_blueprint&&typeof merged.clone_blueprint==='object'?merged.clone_blueprint:{},
  summary_ar:String(merged.summary_ar||''),
  elapsed_sec:elapsedSec
 };
}
function refMetricCard(label,valueNodeOrText,subText=''){
 const card=studioEl('div','ref-gw-metric-card');
 card.append(studioEl('span','',label));
 const valEl=studioEl('b','');
 if(valueNodeOrText&&typeof valueNodeOrText==='object'&&valueNodeOrText.nodeType)valEl.append(valueNodeOrText);
 else valEl.textContent=String(valueNodeOrText??'—');
 card.append(valEl);
 if(subText)card.append(studioEl('small','',subText));
 return card;
}
function renderRefGatewaySheetPreview(imgId,linkId,wrapId,rawUrl){
 const safeUrl=safeRefGatewayAssetUrl(rawUrl);
 const img=$(imgId),link=$(linkId),wrap=$(wrapId);
 if(!wrap)return;
 if(safeUrl&&img){
  const bust=safeUrl+'?t='+Date.now();
  img.src=bust;
  if(link)link.href=bust;
  wrap.hidden=false;
 }else{
  if(img)img.removeAttribute('src');
  if(link)link.href='#';
  wrap.hidden=true;
 }
}
function renderRefGatewayResult(raw){
 const data=normalizeRefAnalysis(raw);
 if(!data)return null;
 currentRefAnalysis=data;
 if(data.ref_id&&raw&&typeof raw==='object'&&(raw.pacing||raw.color||raw.ocr||raw.audio||raw.clone_blueprint)){
  refGatewayCache.set(data.ref_id,raw);
 }
 if($('refGatewayResultTitle'))$('refGatewayResultTitle').textContent=data.title;
 if($('refGatewayResultMeta')){
  const platAr=REF_PLATFORM_AR[data.source_type]||data.source_type||'';
  const metaParts=[];
  if(platAr)metaParts.push(platAr);
  if(data.ref_id)metaParts.push('ID: '+data.ref_id);
  if(data.elapsed_sec!=null)metaParts.push(`خلال ${data.elapsed_sec.toFixed(2)} ثانية`);
  $('refGatewayResultMeta').textContent=metaParts.join(' · ');
 }
 const savedPackEl=$('refGatewaySavedPack');
 if(savedPackEl){
  savedPackEl.replaceChildren();
  if(data.saved_pack?.id){
   const pill=studioEl('span','ref-gw-pack-pill',`✓ محفوظ كـ Style Pack: ${data.saved_pack.name_ar||data.saved_pack.id}`);
   const code=studioEl('code','ref-gw-pack-code',data.saved_pack.id);code.dir='ltr';
   savedPackEl.append(pill,code);
   savedPackEl.hidden=false;
  }else if(data.style_pack_id){
   const pill=studioEl('span','ref-gw-pack-pill is-fallback',`الحزمة المرشّحة: ${stylePackArabicLabel(data.style_pack_id)}`);
   const code=studioEl('code','ref-gw-pack-code',data.style_pack_id);code.dir='ltr';
   savedPackEl.append(pill,code);
   savedPackEl.hidden=false;
  }else{
   savedPackEl.hidden=true;
  }
 }
 renderRefGatewaySheetPreview('refGatewayHookStrip','refGatewayOpenHookStrip','refGatewayHookStripWrap',data.hook_strip_url);
 renderRefGatewaySheetPreview('refGatewayContactSheet','refGatewayOpenContactSheet','refGatewayContactSheetWrap',data.contact_sheet_url);
 const metricsRoot=$('refGatewayMetrics');
 if(metricsRoot){
  const v=data.video||{},p=data.pacing||{},a=data.audio||{},c=data.color||{},ar=data.archetype||{};
  const durVal=Number.isFinite(Number(v.duration))?`${Number(v.duration).toFixed(1)}s`:'—';
  const durSub=[v.aspect,Number.isFinite(Number(v.fps))?`${Number(v.fps).toFixed(0)} fps`:v.fps_feel].filter(Boolean).join(' · ');
  const cutsVal=Number.isFinite(Number(p.cuts_count))?`${p.cuts_count} قطعة`:'—';
  const cutsSub=Number.isFinite(Number(p.cuts_per_10s))?`${Number(p.cuts_per_10s).toFixed(1)} قطعة / 10ث`:(EXTRACT_PACING_AR[p.pacing_profile]||'');
  const aslVal=Number.isFinite(Number(p.asl_sec))?`${Number(p.asl_sec).toFixed(2)}s`:'—';
  const aslSub=Number.isFinite(Number(p.hook_asl_sec))?`هوك 0–6ث: ${Number(p.hook_asl_sec).toFixed(2)}s`:(EXTRACT_MOTION_AR[p.motion_profile]||'');
  const bpmVal=Number.isFinite(Number(a.bpm))?`${Math.round(Number(a.bpm))} BPM`:'إيقاع حر';
  const bpmSub=Number.isFinite(Number(a.bpm_confidence))&&Number(a.bpm_confidence)>0?`ثقة ${Math.round(Number(a.bpm_confidence)*100)}%`:'';
  const syncVal=Number.isFinite(Number(a.beat_sync_ratio))?`${Math.round(Number(a.beat_sync_ratio)*100)}%`:'—';
  const syncSub=REF_SYNC_AR[a.cut_sync_mode]||'';
  const lufsVal=Number.isFinite(Number(a.integrated_lufs))?`${Number(a.integrated_lufs).toFixed(1)} LUFS`:(a.has_audio===false?'بدون صوت':'—');
  const lufsSub=Number.isFinite(Number(a.true_peak_dbtp))?`Peak ${Number(a.true_peak_dbtp).toFixed(1)} dBTP`:'';
  const moodVal=EXTRACT_MOOD_AR[c.mood]||c.mood||'—';
  const moodSub=[EXTRACT_TEMP_AR[c.color_temp]||c.color_temp,c.depth_canvas_suitable===true?'عمق علوي مناسب ✓':(c.depth_canvas_suitable===false?'أعلى الكادر مزدحم':'')].filter(Boolean).join(' · ');
  const archVal=ar.label_ar||stylePackArabicLabel(ar.archetype)||ar.archetype||'—';
  const archSub=[ar.archetype,Number.isFinite(Number(ar.confidence))?`ثقة ${Math.round(Number(ar.confidence)*100)}%`:''].filter(Boolean).join(' · ');
  metricsRoot.replaceChildren(
   refMetricCard('المدة والأبعاد',refBdi(durVal),durSub),
   refMetricCard('القطوعات (Cuts)',cutsVal,cutsSub),
   refMetricCard('متوسط اللقطة (ASL)',refBdi(aslVal),aslSub),
   refMetricCard('الإيقاع (BPM)',refBdi(bpmVal),bpmSub),
   refMetricCard('تزامن الإيقاع (Beat-Sync)',refBdi(syncVal),syncSub),
   refMetricCard('علو الصوت (LUFS)',refBdi(lufsVal),lufsSub),
   refMetricCard('المزاج والعمق',moodVal,moodSub),
   refMetricCard('النمط المصنّف (Archetype)',archVal,archSub)
  );
 }
 const swRoot=$('refGatewaySwatches');
 if(swRoot){
  const c=data.color||{};
  const swList=[
   ['الظل P5',c.p5_hex],
   ['السطح',c.dominant_surface_hex],
   ['الإبراز',c.accent_hex],
   ['الإضاءة P95',c.p95_hex]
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
  swRoot.hidden=!swList.length;
 }
 const ocrRoot=$('refGatewayOcr');
 if(ocrRoot){
  const ocr=data.ocr;
  ocrRoot.replaceChildren();
  if(!ocr){
   ocrRoot.append(studioEl('p','muted','التفاصيل الكاملة للـ OCR تظهر عند التحليل المباشر للرابط.'));
  }else{
   const pills=studioEl('div','ref-gw-pill-row');
   if(ocr.primary_script)pills.append(studioEl('span','ref-gw-mini-pill',`الكتابة: ${REF_SCRIPT_AR[ocr.primary_script]||ocr.primary_script}`));
   if(ocr.dominant_caption_zone&&ocr.dominant_caption_zone!=='none')pills.append(studioEl('span','ref-gw-mini-pill',`المنطقة: ${REF_ZONE_AR[ocr.dominant_caption_zone]||ocr.dominant_caption_zone}`));
   if(Number.isFinite(Number(ocr.text_density_ratio)))pills.append(studioEl('span','ref-gw-mini-pill',`الكثافة ${Math.round(Number(ocr.text_density_ratio)*100)}%`));
   if(ocr.has_hero_scale_contrast)pills.append(studioEl('span','ref-gw-mini-pill','تباين عنوان رئيسي ✓'));
   if(pills.children.length)ocrRoot.append(pills);
   const texts=Array.isArray(ocr.detected_texts)?ocr.detected_texts:[];
   if(texts.length){
    const ul=studioEl('ul','ref-gw-ocr-list');
    for(const item of texts.slice(0,20)){
     const li=studioEl('li','ref-gw-ocr-item');
     const txt=typeof item==='string'?item:String(item?.text||'');
     if(!txt)continue;
     li.append(studioEl('span','ref-gw-ocr-text',txt));
     if(item&&typeof item==='object'){
      const meta=studioEl('div','ref-gw-ocr-meta');
      if(item.zone)meta.append(studioEl('span','',REF_ZONE_AR[item.zone]||item.zone));
      if(Number.isFinite(Number(item.first_timestamp)))meta.append(refBdi(`${Number(item.first_timestamp).toFixed(1)}s`));
      if(Number.isFinite(Number(item.occurrences))&&item.occurrences>1)meta.append(studioEl('span','',`×${item.occurrences}`));
      if(meta.children.length)li.append(meta);
     }
     ul.append(li);
    }
    ocrRoot.append(ul);
   }else{
    ocrRoot.append(studioEl('p','muted',ocr.available===false?`لم يعمل الـ OCR (${ocr.reason||'تم التخطي'}).`:'لم تُرصد نصوص مكتوبة واضحة على اللقطات.'));
   }
  }
 }
 const speechRoot=$('refGatewaySpeech');
 if(speechRoot){
  const sp=data.speech;
  speechRoot.replaceChildren();
  if(!sp){
   speechRoot.append(studioEl('p','muted','تفريغ الكلام يظهر عند تشغيل التحليل مع خيار ASR.'));
  }else if(sp.available&&sp.has_speech){
   const pills=studioEl('div','ref-gw-pill-row');
   if(sp.language)pills.append(studioEl('span','ref-gw-mini-pill',`اللغة: ${sp.language}`));
   if(Number.isFinite(Number(sp.word_count)))pills.append(studioEl('span','ref-gw-mini-pill',`${sp.word_count} كلمة`));
   if(Number.isFinite(Number(sp.speaking_rate_wps))&&Number(sp.speaking_rate_wps)>0)pills.append(studioEl('span','ref-gw-mini-pill',`${Number(sp.speaking_rate_wps).toFixed(1)} كلمة/ث`));
   if(pills.children.length)speechRoot.append(pills);
   if(sp.hook_opening_line){
    const hookBox=studioEl('div','ref-gw-speech-hook');
    hookBox.append(studioEl('small','muted','الهوك المنطوق (أول 4 ثواني): '),studioEl('span','',sp.hook_opening_line));
    speechRoot.append(hookBox);
   }
   if(sp.full_text)speechRoot.append(studioEl('p','ref-gw-speech-full',sp.full_text));
   speechRoot.append(studioEl('small','muted','لتحليل الإيقاع والهوك فقط — لا يُنسخ كلام المرجع لفيديوك أبداً.'));
  }else{
   speechRoot.append(studioEl('p','muted',sp.available?'لم يُرصد كلام واضح في المرجع (اعتماد بصري/موسيقي).':`لم يُشغّل التفريغ الصوتي (${sp.reason||'تم التخطي'}).`));
  }
 }
 const audioRoot=$('refGatewayAudioCues');
 if(audioRoot){
  const a=data.audio||{},bp=data.clone_blueprint||{};
  audioRoot.replaceChildren();
  const pills=studioEl('div','ref-gw-pill-row');
  if(a.has_music_bed!==undefined)pills.append(studioEl('span','ref-gw-mini-pill',a.has_music_bed?'خلفية موسيقية ✓':'بدون موسيقى خلفية'));
  if(a.music_energy_profile)pills.append(studioEl('span','ref-gw-mini-pill',REF_MUSIC_AR[a.music_energy_profile]||a.music_energy_profile));
  if(Array.isArray(a.bass_drops)&&a.bass_drops.length)pills.append(studioEl('span','ref-gw-mini-pill',`${a.bass_drops.length} ضربة باس`));
  if(bp.camera_mode)pills.append(studioEl('span','ref-gw-mini-pill',`كاميرا: ${bp.camera_mode}`));
  if(bp.transition_mix?.primary)pills.append(studioEl('span','ref-gw-mini-pill',`انتقال: ${bp.transition_mix.primary}`));
  if(pills.children.length)audioRoot.append(pills);
  if(a.audio_summary_ar)audioRoot.append(studioEl('p','muted',a.audio_summary_ar));
  const sfxEvents=Array.isArray(a.sfx_events)?a.sfx_events:[];
  if(sfxEvents.length){
   const sfxWrap=studioEl('div','ref-gw-pill-row');
   for(const ev of sfxEvents.slice(0,18)){
    const key=String(ev?.preset||ev?.cue||'').trim();
    if(!key)continue;
    const atVal=ev.at??ev.time;
    const chip=studioEl('span','ref-gw-sfx-pill');
    chip.append(studioEl('span','',REF_SFX_AR[key]||key));
    if(Number.isFinite(Number(atVal)))chip.append(refBdi(`${Number(atVal).toFixed(2)}s`));
    sfxWrap.append(chip);
   }
   if(sfxWrap.children.length)audioRoot.append(sfxWrap);
  }else if(Array.isArray(bp.sfx_presets)&&bp.sfx_presets.length){
   const recWrap=studioEl('div','ref-gw-pill-row');
   for(const key of bp.sfx_presets.slice(0,6)){
    recWrap.append(studioEl('span','ref-gw-sfx-pill',REF_SFX_AR[key]||String(key)));
   }
   audioRoot.append(recWrap);
  }
  const tips=Array.isArray(bp.filming_tips_ar)?bp.filming_tips_ar:[];
  if(tips.length){
   const ul=studioEl('ul','ref-gw-tips');
   for(const tip of tips.slice(0,5))ul.append(studioEl('li','',tip));
   audioRoot.append(ul);
  }
  if(!audioRoot.children.length)audioRoot.append(studioEl('p','muted','لا توجد مؤثرات صوتية مرصودة بعد.'));
 }
 const sumRoot=$('refGatewaySummary');
 if(sumRoot){
  sumRoot.replaceChildren();
  const lines=String(data.summary_ar||'').split('\n').map(l=>l.trim()).filter(Boolean);
  if(lines.length){
   for(const line of lines)sumRoot.append(studioEl('p','',line));
  }else{
   sumRoot.append(studioEl('p','muted','جاهز لتطبيق الستايل المرجعي على مشروعك.'));
  }
 }
 if($('refGatewayResult'))$('refGatewayResult').hidden=false;
 renderRefGatewayHistory(refGatewayHistoryItems);
 refreshRefGatewayApplyControls(P,!!lastJob);
 return data;
}
function renderRefGatewayHistory(items){
 const listEl=$('refGatewayHistory');if(!listEl)return;
 const rows=Array.isArray(items)?items:[];
 if(!rows.length){
  listEl.replaceChildren(studioEl('p','muted','بعد ماكو روابط محلّلة محفوظة. حلّل أول رابط فوق حتى ينحفظ بالسجل.'));
  return;
 }
 const activeRefId=currentRefAnalysis?.ref_id||'';
 const cards=rows.map(item=>{
  const refId=String(item?.ref_id||'');
  const btn=studioEl('button',`ref-gw-history-item${refId&&refId===activeRefId?' active':''}`);
  btn.type='button';
  btn.dataset.refId=refId;
  btn.append(studioEl('b','',item.title||item.name||refId||'مرجع'));
  const arch=item.archetype_label_ar||item.archetype?.label_ar||item.archetype||'';
  const metaBits=[
   REF_PLATFORM_AR[item.platform||item.source_type]||item.platform||'',
   arch,
   Number.isFinite(Number(item.cuts_count))?`${item.cuts_count} قطع`:'',
   Number.isFinite(Number(item.asl_sec))?`ASL ${Number(item.asl_sec).toFixed(1)}s`:'',
   Number.isFinite(Number(item.bpm))?`${Math.round(Number(item.bpm))} BPM`:''
  ].filter(Boolean);
  if(metaBits.length)btn.append(studioEl('small','',metaBits.join(' · ')));
  btn.onclick=()=>{
   if($('refGatewayError')){$('refGatewayError').hidden=true;$('refGatewayError').textContent='';}
   renderRefGatewayResult(item);
   if(refId&&!refGatewayCache.has(refId)&&!item.ocr&&!item.clone_blueprint){
    loadRefGatewayDetail(refId);
   }
  };
  return btn;
 });
 listEl.replaceChildren(...cards);
}
async function loadRefGatewayDetail(refId){
 if(!refId)return null;
 try{
  const detail=await api(`/api/reference-gateway/history/${encodeURIComponent(refId)}`);
  if(detail&&typeof detail==='object'&&detail.ref_id){
   refGatewayCache.set(String(detail.ref_id),detail);
   if(currentRefAnalysis?.ref_id===String(detail.ref_id))renderRefGatewayResult(detail);
   return detail;
  }
 }catch{}
 return null;
}
async function loadRefGatewayHistory(){
 try{
  const res=await api('/api/reference-gateway/history');
  const items=Array.isArray(res)?res:(Array.isArray(res?.items)?res.items:(Array.isArray(res?.analyses)?res.analyses:[]));
  refGatewayHistoryItems=items;
  renderRefGatewayHistory(items);
  return items;
 }catch{
  renderRefGatewayHistory(refGatewayHistoryItems);
  return refGatewayHistoryItems;
 }
}
function openRefGatewayDialog(){
 populateRefGatewayAssets();
 syncRefGatewaySourceMode(refGatewaySourceMode||'url');
 if($('refGatewayError')){$('refGatewayError').hidden=true;$('refGatewayError').textContent='';}
 if($('refGatewayLoading'))$('refGatewayLoading').hidden=true;
 refreshRefGatewayApplyControls(P,!!lastJob);
 loadRefGatewayHistory();
 $('refGatewayDialog')?.showModal();
}
async function runRefGatewayAnalyze(event){
 if(event?.preventDefault)event.preventDefault();
 if(refAnalyzeBusy)return null;
 const errEl=$('refGatewayError');
 const showErr=msg=>{if(errEl){errEl.textContent=msg;errEl.hidden=false;}};
 if(errEl){errEl.hidden=true;errEl.textContent='';}
 const mode=getSelectedRefGatewayMode();
 const payload={
  run_ocr:$('refGatewayRunOcr')?!!$('refGatewayRunOcr').checked:true,
  run_audio_dsp:true,
  run_asr:$('refGatewayRunAsr')?!!$('refGatewayRunAsr').checked:true,
  save_style_pack:$('refGatewaySavePack')?!!$('refGatewaySavePack').checked:true,
  respect_brand_memory:$('refGatewayRespectBrand')?!!$('refGatewayRespectBrand').checked:true
 };
 const customName=($('refGatewayName')?.value||'').trim();
 if(customName)payload.name=customName;
 if(mode==='url'){
  const url=($('refGatewayUrl')?.value||'').trim();
  if(!/^https?:\/\/\S+$/i.test(url)){showErr('الصق رابط فيديو عام صحيح يبدأ بـ http:// أو https://');$('refGatewayUrl')?.focus();return null}
  payload.url=url;
 }else if(mode==='path'){
  const videoPath=($('refGatewayPath')?.value||'').trim();
  if(!videoPath){showErr('اختار أو اكتب مسار ملف الفيديو المحلي على جهازك');$('refGatewayPath')?.focus();return null}
  payload.video_path=videoPath;
 }else if(mode==='asset'){
  const assetId=($('refGatewayAsset')?.value||'').trim();
  if(!P?.id||!assetId){showErr('اختار مقطع من مكتبة المشروع الحالي أولاً');return null}
  payload.project_id=P.id;payload.asset_id=assetId;
 }
 refAnalyzeBusy=true;
 if($('runRefAnalyzeBtn'))$('runRefAnalyzeBtn').disabled=true;
 if($('refGatewayLoading'))$('refGatewayLoading').hidden=false;
 refreshRefGatewayApplyControls(P,!!lastJob);
 try{
  const res=await api('/api/reference-gateway/analyze',payload);
  if(res?.ref_id)refGatewayCache.set(String(res.ref_id),res);
  renderRefGatewayResult(res);
  if(res?.saved_pack?.id){
   await loadStylePacksForProject(P?.id);
   if(!liveStylePacks.some(x=>x.id===res.saved_pack.id)){
    liveStylePacks=[...liveStylePacks,{...res.saved_pack,custom:true,origin:res.saved_pack.origin||'reference_gateway'}];
    renderCreationStylePacks(liveStylePacks);
   }
  }
  await loadRefGatewayHistory();
  toast('اكتمل تحليل الرابط المرجعي بنجاح');
  return res;
 }catch(err){
  showErr(err?.message||'تعذّر تحليل الفيديو المرجعي؛ تأكد أن الرابط عام ومفتوح.');
  return null;
 }finally{
  refAnalyzeBusy=false;
  if($('runRefAnalyzeBtn'))$('runRefAnalyzeBtn').disabled=false;
  if($('refGatewayLoading'))$('refGatewayLoading').hidden=true;
  refreshRefGatewayApplyControls(P,!!lastJob);
 }
}
async function applyRefGatewayStyle(event){
 if(event?.preventDefault)event.preventDefault();
 if(refApplyBusy||refAnalyzeBusy)return null;
 const errEl=$('refGatewayError');
 const showErr=msg=>{if(errEl){errEl.textContent=msg;errEl.hidden=false;}};
 if(errEl){errEl.hidden=true;errEl.textContent='';}
 if(!P?.id){showErr('افتح مشروع أولاً حتى تطبق نفس الستايل على لقطاتك.');return null}
 if(!currentRefAnalysis||(!currentRefAnalysis.ref_id&&!currentRefAnalysis.style_pack_id)){showErr('حلّل رابط مرجعي أو اختار واحد من السجل أولاً.');return null}
 if(lastJob||startingJob||pendingMutations>0){showErr('انتظر العملية الحالية تخلص قبل تطبيق الستايل.');return null}
 refApplyBusy=true;
 refreshRefGatewayApplyControls(P,!!lastJob);
 try{
  if(dirty&&typeof save==='function')await save();
  const pid=P.id;
  const projRes=await api(`/api/project/${encodeURIComponent(pid)}`);
  const latest=projRes?.project||projRes;
  if(!latest?.id)throw Error('تعذّر قراءة سياق المشروع الحالي');
  const assetIds=resolveRefApplyAssetIds(latest);
  if(!assetIds.length)throw Error('أضف مقاطع لمشروعك الحالي أولاً قبل تطبيق الستايل');
  const videoInfos=await Promise.all(assetIds.map(aid=>api(`/api/video/${encodeURIComponent(pid)}/${encodeURIComponent(aid)}`)));
  const assetFingerprints={};
  assetIds.forEach((aid,idx)=>{
   const fp=videoInfos[idx]?.source_fingerprint;
   if(typeof fp==='string'&&fp)assetFingerprints[aid]=fp;
  });
  const stylePackId=currentRefAnalysis.saved_pack?.id||currentRefAnalysis.style_pack_id||'';
  const payload={
   project_id:pid,
   ...(currentRefAnalysis.ref_id?{ref_id:currentRefAnalysis.ref_id}:{}),
   ...(!currentRefAnalysis.ref_id&&stylePackId?{style_pack:stylePackId}:{}),
   asset_ids:assetIds,
   work_id:latest.active_work_id??null,
   memory_revision:latest.project_memory?.revision??0,
   base_fingerprint:projRes?.edit_fingerprint||latest.edit_fingerprint||'',
   asset_fingerprints:assetFingerprints,
   aspect:latest.ratio==='16:9'?'16:9':'9:16'
  };
  const customHeadline=($('refGatewayApplyHeadline')?.value||'').trim();
  const customKicker=($('refGatewayApplyKicker')?.value||'').trim();
  if(customHeadline)payload.custom_headline=customHeadline;
  if(customKicker)payload.custom_kicker=customKicker;
  const res=await api('/api/reference-gateway/apply',payload);
  dirty=false;
  if(typeof load==='function')await load(pid,res?.work_id??latest.active_work_id??null);
  await loadStylePacksForProject(pid);
  const safeRevUrl=safeRefReviewUrl(res?.review_url);
  if(safeRevUrl&&$('openReviewPageBtn'))$('openReviewPageBtn').dataset.reviewUrl=safeRevUrl;
  $('refGatewayDialog')?.close();
  studioViewTo('editor');
  const spName=stylePackArabicLabel(res?.style_pack||stylePackId||'');
  const warnCount=Array.isArray(res?.warnings)?res.warnings.length:0;
  toast(`تم تطبيق الستايل${spName?' «'+spName+'»':''} على مشروعك${warnCount?` (${warnCount} ملاحظة)`:''} — جاهز للتعديل على التايم لاين!`);
  return res;
 }catch(err){
  showErr(err?.message||'تعذّر تطبيق الستايل المرجعي على المشروع الحالي');
  return null;
 }finally{
  refApplyBusy=false;
  refreshRefGatewayApplyControls(P,!!lastJob);
 }
}
function buildRefAiReportText(data){
 const d=normalizeRefAnalysis(data);
 if(!d)return '';
 const v=d.video||{},p=d.pacing||{},a=d.audio||{},c=d.color||{},ocr=d.ocr||{},sp=d.speech||{},ar=d.archetype||{},bp=d.clone_blueprint||{};
 const lines=[
  `# Sadeq Studio · Reference Link Forensic Report`,
  `Title: ${d.title}`,
  `Ref ID: ${d.ref_id}`,
  d.source_type?`Source: ${d.source_type}`:'',
  `Archetype: ${ar.label_ar||''} (${ar.archetype||''}${Number.isFinite(Number(ar.confidence))?` · ${Math.round(Number(ar.confidence)*100)}%`:''})`,
  `Metrics: Duration=${v.duration??'—'}s | Aspect=${v.aspect||'—'} | Cuts=${p.cuts_count??'—'} | ASL=${p.asl_sec??'—'}s | HookASL=${p.hook_asl_sec??'—'}s | BPM=${a.bpm??'—'} | BeatSync=${Number.isFinite(Number(a.beat_sync_ratio))?Math.round(Number(a.beat_sync_ratio)*100)+'%':'—'} | LUFS=${a.integrated_lufs??'—'} | Mood=${c.mood||'—'}`,
  c.dominant_surface_hex||c.accent_hex?`Palette: Surface=${c.dominant_surface_hex||'—'} | Accent=${c.accent_hex||'—'} | P5=${c.p5_hex||'—'} | P95=${c.p95_hex||'—'}`:'',
  d.saved_pack?.id?`Saved Style Pack: ${d.saved_pack.id} (${d.saved_pack.name_ar||''})`:(d.style_pack_id?`Recommended Style Pack: ${d.style_pack_id}`:''),
  d.hook_strip_path?`Hook Strip PNG: ${d.hook_strip_path}`:(d.hook_strip_url?`Hook Strip URL: ${d.hook_strip_url}`:''),
  d.contact_sheet_path?`Contact Sheet PNG: ${d.contact_sheet_path}`:(d.contact_sheet_url?`Contact Sheet URL: ${d.contact_sheet_url}`:''),
  Array.isArray(ocr.detected_texts)&&ocr.detected_texts.length?`On-Screen OCR (${ocr.primary_script||''} · ${ocr.dominant_caption_zone||''}): ${ocr.detected_texts.map(x=>typeof x==='string'?x:(x?.text||'')).filter(Boolean).join(' | ')}`:'',
  sp.hook_opening_line?`Spoken Hook (0-4s): ${sp.hook_opening_line}`:'',
  sp.full_text?`Spoken Transcript (pacing reference only): ${sp.full_text}`:'',
  Array.isArray(a.sfx_events)&&a.sfx_events.length?`Spotted SFX: ${a.sfx_events.map(e=>`${e.preset||e.cue}@${Number(e.at??e.time??0).toFixed(2)}s`).join(', ')}`:'',
  Object.keys(bp).length?`Clone Blueprint: ${JSON.stringify({style_pack:bp.style_pack,caption_theme:bp.caption_theme,camera_mode:bp.camera_mode,transition_mix:bp.transition_mix,target_asl_sec:bp.target_asl_sec,sfx_cadence:bp.sfx_cadence,depth_hook_enabled:bp.depth_hook_enabled})}`:'',
  d.summary_ar?`\n--- Arabic Summary ---\n${d.summary_ar}`:''
 ].filter(Boolean);
 return lines.join('\n');
}
async function copyRefGatewayReport(){
 if(!currentRefAnalysis){toast('حلّل رابط أولاً حتى تنسخ التقرير');return ''}
 const text=buildRefAiReportText(currentRefAnalysis);
 try{
  if(navigator?.clipboard?.writeText){
   await navigator.clipboard.writeText(text);
   toast('اننسخ التقرير الكامل للذكاء الاصطناعي');
  }else{
   toast('الحافظة غير متاحة في هذا المتصفح');
  }
 }catch{
  toast('تعذّر نسخ التقرير للحافظة');
 }
 return text;
}
const WF_STATUS_LABELS={in_progress:'قيد العمل',needs_review:'بانتظار المراجعة',approved:'موافق عليه',rejected:'مرفوض',ready:'جاهز',complete:'مكتمل',archived:'مؤرشف بالدرايف ✓'};
let workflowActionBusy=false;
const deleteArmTimers=new WeakMap();
function wfFormatBytesLabel(bytes){
 const n=Number(bytes);
 if(!Number.isFinite(n)||n<102400)return '';
 const mb=n/(1024*1024);
 return mb>=1024?`${(mb/1024).toFixed(2)} GB`:`${mb>=100?mb.toFixed(0):mb.toFixed(1)} MB`;
}
function wfFormatWorkSizeLabel(work){
 if(!work)return '';
 if(Number.isFinite(Number(work.local_size_bytes))&&Number(work.local_size_bytes)>=102400)return wfFormatBytesLabel(work.local_size_bytes);
 if(Number.isFinite(Number(work.local_size_mb))&&Number(work.local_size_mb)>=0.1)return work.local_size_mb>=1024?`${(work.local_size_mb/1024).toFixed(2)} GB`:`${Number(work.local_size_mb).toFixed(1)} MB`;
 if(Number.isFinite(Number(work.exports_size_bytes))&&Number(work.exports_size_bytes)>=102400)return wfFormatBytesLabel(work.exports_size_bytes);
 return '';
}
function wfFormatDriveTargetLabel(target,archive){
 if(archive&&typeof archive==='object'){
  const lbl=archive.short_label||archive.folder_label||archive.relative_path||'';
  if(lbl)return String(lbl);
 }
 if(target&&typeof target==='object'){
  const lbl=target.short_label||target.label||target.hub_name||target.relative_path||'';
  if(lbl)return String(lbl);
 }
 return '';
}
function wfResolveWorkStatus(work){
 if(!work)return {key:'in_progress',label:WF_STATUS_LABELS.in_progress};
 if(work.is_archived&&work.drive_archive?.local_cleaned)return {key:'archived',label:WF_STATUS_LABELS.archived};
 if(work.decision==='approved')return {key:'approved',label:WF_STATUS_LABELS.approved};
 if(work.decision==='rejected')return {key:'rejected',label:WF_STATUS_LABELS.rejected};
 const st=String(work.workflow_status||'in_progress');
 return {key:st,label:work.workflow_status_ar||WF_STATUS_LABELS[st]||WF_STATUS_LABELS.in_progress};
}
function wfResetFastDeleteButton(btn){
 if(!btn)return;
 const t=deleteArmTimers.get(btn);
 if(t){clearTimeout(t);deleteArmTimers.delete(btn);}
 delete btn.dataset.confirming;
 btn.classList.remove('is-confirming');
 if(btn.dataset.defaultLabel)btn.textContent=btn.dataset.defaultLabel;
}
function wfArmFastDeleteButton(btn,onConfirm){
 if(!btn)return;
 btn.dataset.defaultLabel=btn.textContent||'⌫ حذف سريع';
 btn.onclick=e=>{
  e?.stopPropagation?.();
  if(btn.disabled||workflowActionBusy||lastJob||startingJob||pendingMutations>0)return;
  if(btn.dataset.confirming==='1'){
   wfResetFastDeleteButton(btn);
   Promise.resolve(onConfirm?.()).catch(err=>toast(err?.message||'تعذّر حذف الفيديو'));
   return;
  }
  document.querySelectorAll('.wf-delete.is-confirming').forEach(other=>{if(other!==btn)wfResetFastDeleteButton(other);});
  btn.dataset.confirming='1';
  btn.classList.add('is-confirming');
  btn.textContent='تأكيد الحذف؟';
  const timer=setTimeout(()=>wfResetFastDeleteButton(btn),4500);
  deleteArmTimers.set(btn,timer);
 };
}
function wfApplyWorkPatch(workId,patch){
 if(!P||!Array.isArray(P.work_list))return;
 const row=P.work_list.find(x=>x.id===workId);
 if(!row)return;
 for(const k of ['decision','decision_reason','decision_at','workflow_status','workflow_status_ar','drive_target','drive_archive','local_size_bytes','local_size_mb','exports_size_bytes','exports_size_mb','local_mp4_exists']){
  if(patch[k]!==undefined)row[k]=patch[k];
 }
 if(patch.decision!==undefined)row.approved=patch.decision==='approved';
 if(patch.drive_archive!==undefined)row.is_archived=Boolean(patch.drive_archive&&patch.drive_archive.archived!==false);
 if(patch.local_cleaned!==undefined&&row.drive_archive&&typeof row.drive_archive==='object'){
  row.drive_archive={...row.drive_archive,local_cleaned:Boolean(patch.local_cleaned)};
  if(patch.local_cleaned)row.local_mp4_exists=false;
 }
}
async function wfDecideWork(workId,decision){
 if(!P?.id||!workId)return null;
 if(workflowActionBusy||lastJob||startingJob||pendingMutations>0){toast('انتظر العملية الحالية تخلص');return null}
 workflowActionBusy=true;
 refreshActiveWorkBar(P,true);
 try{
  const res=await api(`/api/review/${encodeURIComponent(P.id)}/${encodeURIComponent(workId)}/decision`,{decision});
  wfApplyWorkPatch(workId,res);
  if(typeof renderWorks==='function')renderWorks();
  refreshActiveWorkBar(P,!!lastJob);
  refreshReviewPageButton(P);
  toast(decision==='approve'?'تمت الموافقة على الفيديو ✓':(decision==='reject'?'تم رفض الفيديو — تگدر تعدّله أو تحذفه':'تم تحديث حالة الفيديو'));
  return res;
 }catch(err){
  toast(err?.message||'تعذّر حفظ قرار المراجعة');
  return null;
 }finally{
  workflowActionBusy=false;
  refreshActiveWorkBar(P,!!lastJob);
  if(typeof renderWorks==='function'&&P)renderWorks();
 }
}
async function wfArchiveWork(workId){
 if(!P?.id||!workId)return null;
 if(workflowActionBusy||lastJob||startingJob||pendingMutations>0){toast('انتظر العملية الحالية تخلص');return null}
 const pid=P.id;
 workflowActionBusy=true;
 refreshActiveWorkBar(P,true);
 try{
  const res=await api('/api/drive/archive',{project_id:pid,work_id:workId,clean_local:true});
  wfApplyWorkPatch(workId,res);
  if(res?.studio_storage)refreshHeaderStorageCounters(P,res.studio_storage);
  if(!dirty&&P?.id===pid){
   try{
    const fresh=await api('/api/project/'+encodeURIComponent(pid));
    if(fresh?.project&&P?.id===pid&&!dirty){P=fresh.project;syncStatusSnapshot(P,fresh.job||activeJob);}
   }catch{}
  }
  if(typeof renderWorks==='function'&&P)renderWorks();
  refreshActiveWorkBar(P,!!lastJob);
  const folder=wfFormatDriveTargetLabel(res?.drive_target,res?.drive_archive)||'Google Drive';
  const freedBytes=Number(res?.freed_bytes)||0;
  const freedStr=freedBytes>0?wfFormatBytesLabel(freedBytes):(Number(res?.freed_mb)>0?`${Number(res.freed_mb).toFixed(1)} MB`:'');
  toast(freedStr?`تمت الأرشفة إلى ${folder} وتنظيف ${freedStr} من الجهاز ✓`:`تمت الأرشفة والتحقق في ${folder} ✓`);
  return res;
 }catch(err){
  toast(err?.message||'تعذّرت الأرشفة إلى Google Drive');
  return null;
 }finally{
  workflowActionBusy=false;
  refreshActiveWorkBar(P,!!lastJob);
  if(typeof renderWorks==='function'&&P)renderWorks();
 }
}
async function wfDeleteWork(workId){
 if(!P?.id||!workId)return null;
 if(workflowActionBusy||lastJob||startingJob||pendingMutations>0){toast('انتظر العملية الحالية تخلص');return null}
 const pid=P.id,deletingActive=workId===P.active_work_id;
 workflowActionBusy=true;
 refreshActiveWorkBar(P,true);
 try{
  const res=await api('/api/work/delete',{project_id:pid,work_id:workId,confirm:true});
  if(res?.studio_storage)refreshHeaderStorageCounters(P,res.studio_storage);
  if(deletingActive){
   dirty=false;
   if(res?.project){
    P=res.project;
    syncStatusSnapshot(P,activeJob);
    if(typeof resetWorkPreview==='function')resetWorkPreview();
    if(typeof render==='function')render();
    if(P.timeline?.length&&typeof select==='function')select(P.timeline[0].id);
    else if(typeof switchTab==='function')switchTab(false);
   }else if(typeof load==='function'){
    await load(pid,res?.active_work_id||null);
   }
  }else if(res?.project&&P?.id===pid){
   if(!dirty)P=res.project;
   else{
    P.work_list=res.project.work_list;
    P.exports=res.project.exports;
    if(res.project.drive_target)P.drive_target=res.project.drive_target;
   }
   syncStatusSnapshot(P,activeJob);
   if(typeof renderWorks==='function')renderWorks();
  }
  const freedBytes=Number(res?.freed_bytes)||0;
  const freedStr=freedBytes>0?wfFormatBytesLabel(freedBytes):(Number(res?.freed_mb)>0?`${Number(res.freed_mb).toFixed(1)} MB`:'0 MB');
  toast(`تم حذف الفيديو وتوفير ${freedStr} — الملفات الأصلية محفوظة`);
  return res;
 }catch(err){
  toast(err?.message||'تعذّر حذف الفيديو');
  return null;
 }finally{
  workflowActionBusy=false;
  window.refreshStudioUI?.(activeJob||{});
 }
}
 let _lastStudioStorage=null;
function refreshHeaderStorageCounters(project,storageOverride=null){
 const st=storageOverride||project?.studio_storage||_lastStudioStorage||null;
 if(st&&typeof st==='object')_lastStudioStorage=st;
 const sText=$('studioStorageText'),sBadge=$('studioStorageBadge');
 if(sText&&st){
  const totalBytes=Number(st.studio_data_bytes ?? st.total_local_bytes);
  const label=Number.isFinite(totalBytes)&&totalBytes>=0?wfFormatBytesLabel(totalBytes):(Number.isFinite(Number(st.studio_data_gb))?`${Number(st.studio_data_gb).toFixed(2)} GB`:'—');
  sText.textContent=`مساحة Sadeq Studio: ${label}`;
  if(sBadge){
   const expGb=Number(st.exports_gb ?? st.total_exports_gb ?? 0);
   const cacheMb=Number(st.cache_and_assets_mb ?? 0);
   sBadge.title=`إجمالي مساحة Sadeq Studio: ${label} · التصديرات: ${expGb.toFixed(2)} GB · الكاش والمكتبات: ${cacheMb.toFixed(1)} MB · اضغط لفتح مكتبة التنظيف والأرشفة`;
  }
 }
 const fBadge=$('headerFileSizeBadge'),fText=$('headerFileSizeText');
 if(!fBadge||!fText)return;
 const w=project?.work_list?.find(x=>x.id===project?.active_work_id);
 if(!project||!w){fBadge.hidden=true;return;}
 fBadge.hidden=false;
 const isCleaned=Boolean(w.is_archived&&w.drive_archive?.local_cleaned&&!w.local_mp4_exists);
 const latestB=Number(w.latest_export_size_bytes)||0;
 const expB=Number(w.exports_size_bytes)||0;
 const locB=Number(w.local_size_bytes)||0;
 const archB=Number(w.drive_archive?.size_bytes)||0;
 fBadge.classList.remove('is-cleaned','is-empty');
 if(isCleaned&&expB===0){
  fBadge.classList.add('is-cleaned');
  const archStr=archB>0?` (${wfFormatBytesLabel(archB)} بالدرايف)`:'';
  fText.textContent='حجم الملف: منظّف محلياً ✓';
  fBadge.title=`النسخة المحلية منظّفة لتوفير المساحة${archStr}`;
 }else if(latestB>0){
  const latestStr=wfFormatBytesLabel(latestB);
  fText.textContent=`حجم الملف: ${latestStr}`;
  const extra=expB>latestB?` · كل نسخ هذا الفيديو: ${wfFormatBytesLabel(expB)}`:'';
  fBadge.title=`حجم أحدث ملف MP4 لهذا الفيديو: ${latestStr}${extra}`;
 }else if(expB>0||locB>0){
  const szStr=wfFormatBytesLabel(expB>0?expB:locB);
  fText.textContent=`حجم الملف: ${szStr}`;
  fBadge.title=`الحجم المحلي الإجمالي لملفات هذا الفيديو: ${szStr}`;
 }else{
  fBadge.classList.add('is-empty');
  fText.textContent='حجم الملف: بدون تصدير';
  fBadge.title='لم يُصدَّر ملف MP4 لهذا الفيديو بعد';
 }
}
async function fetchStudioStorageFootprint(refresh=false){
 try{
  const st=await api('/api/storage'+(refresh?'?refresh=1':''));
  if(st&&typeof st==='object')refreshHeaderStorageCounters(P,st);
 }catch{}
}
function refreshActiveWorkBar(project,running=false){
 refreshHeaderStorageCounters(project);
 const bar=$('activeWorkBar');if(!bar)return;
 const w=project?.work_list?.find(x=>x.id===project?.active_work_id);
 if(!project||!w){bar.hidden=true;return;}
 bar.hidden=false;
 const titleEl=$('activeWorkBarTitle');
 if(titleEl){titleEl.textContent=w.title||'فيديو بدون اسم';titleEl.title=w.title||'';}
 const stEl=$('activeWorkStatusBadge');
 if(stEl){
  const st=wfResolveWorkStatus(w);
  stEl.textContent=st.label;
  stEl.dataset.status=st.key;
 }
 const drvEl=$('activeWorkDriveBadge');
 const target=w.drive_target||project.drive_target||null;
 const driveLabel=wfFormatDriveTargetLabel(target,w.drive_archive);
 const sizeLabel=wfFormatWorkSizeLabel(w);
 const isCleaned=Boolean(w.is_archived&&w.drive_archive?.local_cleaned);
 if(drvEl){
  if(driveLabel||sizeLabel){
   drvEl.replaceChildren();
   drvEl.classList.toggle('is-hub',Boolean(target?.is_existing_hub));
   drvEl.classList.toggle('is-archived',Boolean(w.is_archived));
   if(driveLabel){drvEl.append(studioEl('span','',`${w.is_archived?'✓ ':'☁ '}${driveLabel}`));}
   if(isCleaned){
    if(driveLabel)drvEl.append(studioEl('span','aw-dot','·'));
    drvEl.append(studioEl('span','aw-cleaned-tag','محلي منظّف'));
   }else if(sizeLabel){
    if(driveLabel)drvEl.append(studioEl('span','aw-dot','·'));
    drvEl.append(refBdi(sizeLabel));
   }
   drvEl.title=w.drive_archive?.path||target?.path||target?.relative_path||driveLabel;
   drvEl.hidden=false;
  }else{drvEl.hidden=true;}
 }
 const busy=!!running||workflowActionBusy||startingJob||pendingMutations>0;
 const appBtn=$('activeWorkApproveBtn'),rejBtn=$('activeWorkRejectBtn'),drvBtn=$('activeWorkDriveBtn'),delBtn=$('activeWorkDeleteBtn');
 if(appBtn){
  const on=w.decision==='approved';
  appBtn.classList.toggle('is-active',on);
  appBtn.setAttribute('aria-pressed',String(on));
  appBtn.disabled=busy;
 }
 if(rejBtn){
  const on=w.decision==='rejected';
  rejBtn.classList.toggle('is-active',on);
  rejBtn.setAttribute('aria-pressed',String(on));
  rejBtn.disabled=busy;
 }
 if(drvBtn){
  const hasExport=Boolean((w.export_count||0)>0||w.latest_export||latestWorkExport(project));
  drvBtn.classList.toggle('is-active',isCleaned);
  drvBtn.textContent=isCleaned?'✓ مؤرشف بالدرايف':(w.is_archived&&w.local_mp4_exists!==false?'☁ تنظيف المحلي':'☁ درايف + تنظيف');
  drvBtn.title=!hasExport?'صدّر الفيديو أولاً قبل الأرشفة للدرايف':(isCleaned?`مؤرشف ومنظّف في ${driveLabel||'Google Drive'}`:`أرشفة إلى ${driveLabel||'Google Drive'} وتنظيف الملف المحلي بعد التحقق`);
  drvBtn.disabled=busy||!hasExport||isCleaned;
 }
 if(delBtn){
  if(delBtn.dataset.workId!==w.id){wfResetFastDeleteButton(delBtn);delBtn.dataset.workId=w.id;}
  delBtn.disabled=busy;
 }
}
window.studioWorkflow={
 decideWork:wfDecideWork,
 archiveWork:wfArchiveWork,
 deleteWork:wfDeleteWork,
 refreshActiveWorkBar,
 refreshHeaderStorageCounters,
 fetchStudioStorageFootprint,
 formatDriveTargetLabel:wfFormatDriveTargetLabel,
 formatWorkSizeLabel:wfFormatWorkSizeLabel,
 formatBytesLabel:wfFormatBytesLabel,
 resolveWorkStatus:wfResolveWorkStatus,
 armFastDeleteButton:wfArmFastDeleteButton
};
window.refreshStudioToolbar=function(project,j={}){refreshReviewPageButton(project);refreshExportQaButton(project,!!j?.running);refreshRefGatewayApplyControls(project,!!j?.running);refreshActiveWorkBar(project,!!j?.running);};
window.refreshStudioUI=function(j={}){$('createVideo').disabled=!P||!!j.running||pendingMutations>0;if($('preflightBtn'))$('preflightBtn').disabled=!P||!!j.running||pendingMutations>0;window.refreshStudioToolbar?.(P,j);$('studioWorkCount').textContent=P?.work_list?.length||0;window.refreshStylePackBadge?.(P);const steps=['analysis','planning','layers','render'];const index=steps.indexOf(j.stage);$('creationStages').hidden=j.kind!=='create';document.querySelectorAll('[data-job-stage]').forEach((el,i)=>{el.classList.toggle('current',i===index&&j.running);el.classList.toggle('complete',j.stage==='done'||i<index)});};
(function initStudioUI(){
 // View controls never call markDirty or persist into the project's plan.
 const icon=paths=>`<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
 const switcher=document.createElement('select');switcher.id='projectSwitcher';switcher.setAttribute('aria-label','اختار المشروع');document.querySelector('.project-title').prepend(switcher);
 const syncProjects=()=>{switcher.replaceChildren(...[...document.querySelectorAll('.project-btn')].map(button=>{const option=document.createElement('option');option.value=button.dataset.id;option.textContent=button.childNodes[0].textContent.replace(/^◈\s*/,'').trim();option.selected=button.classList.contains('active');return option}));switcher.disabled=!switcher.options.length};
 new MutationObserver(syncProjects).observe($('projects'),{childList:true});syncProjects();switcher.onchange=task(()=>load(switcher.value));
 const icons={film:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',works:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',audio:'<path d="M9 18V5l12-2v13M9 9l12-2"/><ellipse cx="6" cy="18" rx="3" ry="3"/><ellipse cx="18" cy="16" rx="3" ry="3"/>',review:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',focus:'<path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5"/>',keyboard:'<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 13h.01M10 13h.01M14 13h.01M18 13h.01M8 16h8"/>',export:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',spark:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z"/>'};
 for(const [name,label] of [['editor','المونتاج'],['works','فيديوات المشروع'],['audio','الصوت والتعليق'],['review','تحليل السوق والنتائج']]){
  const button=document.querySelector(`[data-studio-view="${name}"]`),count=button.querySelector('span');
  button.innerHTML=icon(icons[{editor:'film',works:'works',audio:'audio',review:'review'}[name]])+label;
  if(count)button.append(count);
 }
 if($('openHubBtn'))$('openHubBtn').innerHTML=icon(icons.works)+'مركز الفيديوهات';
 $('export').innerHTML=icon(icons.export)+'تصدير الفيديو';
 $('createVideo').innerHTML=icon(icons.spark)+'فيديو بالإيجنت';
 $('showShortcuts').innerHTML=icon(icons.keyboard)+'الاختصارات';
 function focusEditor(enabled){document.body.classList.toggle('studio-focus',enabled);$('focusEditor').setAttribute('aria-pressed',String(enabled));$('focusEditor').innerHTML=icon(icons.focus)+(enabled?'اللوحات':'تركيز');try{localStorage.setItem('studio-focus',String(enabled))}catch{}if(P)requestAnimationFrame(()=>renderTimeline())}
 let focus=false;try{focus=localStorage.getItem('studio-focus')==='true'}catch{}
 focusEditor(focus);$('focusEditor').onclick=()=>focusEditor(!document.body.classList.contains('studio-focus'));
 $('captionsPanel').addEventListener('toggle',()=>applyTimelineHeight());
 window.updateExportSummary=()=>{const res=$('exportResolution').selectedOptions[0]?.textContent||'1080p';const eng=$('renderer').value==='hybrid'?' · هجين':'';$('exportSettingSummary').textContent=`${res.split(' · ')[0]} · ${$('exportFps').value} fps${eng}`};
 ['exportResolution','exportFps','renderer'].forEach(id=>$(id).addEventListener('change',()=>requestAnimationFrame(window.updateExportSummary)));
 document.addEventListener('pointerdown',e=>{if(!e.target?.closest?.('#exportOptions')&&$('exportOptions'))$('exportOptions').open=false;if(!e.target?.closest?.('#studioToolsMenu')&&$('studioToolsMenu'))$('studioToolsMenu').open=false;if(!e.target?.closest?.('.wf-delete.is-confirming'))document.querySelectorAll('.wf-delete.is-confirming').forEach(wfResetFastDeleteButton);});
 const closeToolsMenu=()=>{if($('studioToolsMenu'))$('studioToolsMenu').open=false;};
 const shortcuts=document.createElement('dialog');shortcuts.id='shortcutsDialog';shortcuts.setAttribute('aria-labelledby','shortcutsTitle');
 shortcuts.innerHTML='<div class="panel-title"><b id="shortcutsTitle">اختصارات التعديل</b><button id="closeShortcuts" type="button" aria-label="إغلاق الاختصارات">إغلاق</button></div><dl>'+[['تشغيل / إيقاف','Space'],['حفظ التعديلات','⌘ / Ctrl + S'],['تراجع','⌘ / Ctrl + Z'],['إعادة','⌘ / Ctrl + Shift + Z'],['حذف المحدد','Backspace / Delete'],['تقسيم عند المؤشر','S'],['تكبير / تصغير التايم لاين','+ / −'],['عرض التايم لاين كله','F'],['محاذاة تلقائية','N'],['تقديم / تأخير فريم','← / →'],['تقديم / تأخير 10 فريمات','Shift + ← / →'],['تحديد أكثر من طبقة','Shift + Click']].map(([label,key])=>`<div><dt>${label}</dt><dd>${key}</dd></div>`).join('')+'</dl><p>أثناء الكتابة، اختصارات الحذف والتراجع تشتغل على النص. دبل كلك على طبقة النص حتى تعدّلها مباشرة.</p>';
 document.body.append(shortcuts);$('showShortcuts').onclick=()=>shortcuts.showModal();$('closeShortcuts').onclick=()=>shortcuts.close();
 const timelineTools=document.querySelector('.timeline-tools');
 const editTools=document.createElement('div'),viewTools=document.createElement('div');editTools.className=viewTools.className='studio-tool-group';editTools.setAttribute('aria-label','إضافة وتعديل');viewTools.setAttribute('aria-label','عرض التايم لاين');
 ['openMotionBank','addTextLayer','addImageLayer','addIconLayer','layerFile','splitClip','duplicateClip'].forEach(id=>editTools.append($(id)));
 [...timelineTools.children].forEach(el=>viewTools.append(el));timelineTools.append(editTools,viewTools);

 document.querySelectorAll('[data-studio-view]').forEach(el=>el.onclick=()=>studioViewTo(el.dataset.studioView));studioViewTo('editor');
 document.addEventListener('click',e=>{if(e.target.closest('#openVoiceTrack'))studioViewTo('audio')});
 if($('workTitle'))$('workTitle').addEventListener('input',()=>{if($('activeWorkBarTitle'))$('activeWorkBarTitle').textContent=$('workTitle').value||'فيديو بدون اسم';});
 if($('activeWorkApproveBtn'))$('activeWorkApproveBtn').onclick=()=>P?.active_work_id&&wfDecideWork(P.active_work_id,'approve');
 if($('activeWorkRejectBtn'))$('activeWorkRejectBtn').onclick=()=>P?.active_work_id&&wfDecideWork(P.active_work_id,'reject');
 if($('activeWorkDriveBtn'))$('activeWorkDriveBtn').onclick=()=>P?.active_work_id&&wfArchiveWork(P.active_work_id);
 if($('activeWorkDeleteBtn'))wfArmFastDeleteButton($('activeWorkDeleteBtn'),()=>P?.active_work_id&&wfDeleteWork(P.active_work_id));
 fetchStudioStorageFootprint(false);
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
 if($('exportQaBtn'))$('exportQaBtn').onclick=task(()=>{closeToolsMenu();return runExportQa();});
 if($('exportQaRefresh'))$('exportQaRefresh').onclick=task(()=>runExportQa());
 if($('exportQaClose'))$('exportQaClose').onclick=()=>$('exportQaDialog')?.close();
 if($('preflightBtn'))$('preflightBtn').onclick=task(()=>{closeToolsMenu();return runPreflightSheet();});
 if($('preflightRefresh'))$('preflightRefresh').onclick=task(()=>runPreflightSheet());
 if($('preflightClose'))$('preflightClose').onclick=()=>$('preflightDialog').close();
 if($('refGatewayBtn'))$('refGatewayBtn').onclick=()=>{closeToolsMenu();openRefGatewayDialog();};
 if($('refGatewayClose'))$('refGatewayClose').onclick=()=>$('refGatewayDialog')?.close();
 if($('refGatewayCancel'))$('refGatewayCancel').onclick=()=>$('refGatewayDialog')?.close();
 $('refGatewayDialog')?.addEventListener('cancel',e=>{if(refAnalyzeBusy||refApplyBusy)e.preventDefault();});
 document.querySelectorAll('[name="refGatewaySourceMode"]').forEach(el=>el.onchange=()=>syncRefGatewaySourceMode(el.value));
 if($('refGatewayPickFile'))$('refGatewayPickFile').onclick=task(async()=>{const picked=await api('/api/pick',{folder:false});if(picked?.path&&$('refGatewayPath')){$('refGatewayPath').value=picked.path;syncRefGatewaySourceMode('path');}});
 if($('refGatewayForm'))$('refGatewayForm').onsubmit=e=>runRefGatewayAnalyze(e);
 if($('applyRefStyleBtn'))$('applyRefStyleBtn').onclick=e=>applyRefGatewayStyle(e);
 if($('copyRefReportBtn'))$('copyRefReportBtn').onclick=()=>copyRefGatewayReport();
 if($('refGatewayRefreshHistory'))$('refGatewayRefreshHistory').onclick=()=>loadRefGatewayHistory();
 $('creationForm').onsubmit=async e=>{e.preventDefault();if(creationStep!==2){creationGo(creationStep+1);return}if(creationBusy||startingJob||lastJob)return;creationBusy=true;$('creationSubmit').disabled=true;$('creationClose').disabled=true;$('creationError').textContent='';const pid=creationProject,opts=creationOptions();rememberCreation();try{if(P.id!==pid)throw Error('المشروع تغيّر؛ افتح خيارات الإنشاء من جديد');if(!creationIds.size||!$('creationBrief').value.trim())throw Error('اختار المقاطع واكتب الفكرة أولاً');await startVideoJob('create',async()=>{if(dirty)await save();return api('/api/create-video',{id:pid,work_id:P.active_work_id,base_fingerprint:P.edit_fingerprint,request:$('creationBrief').value.trim(),assets:[...creationIds],settings:opts})});$('creationDialog').close();studioViewTo('editor')}catch(error){$('creationError').textContent=error.message}finally{creationBusy=false;$('creationSubmit').disabled=false;$('creationClose').disabled=false}};
 if(P){if(typeof renderWorks==='function')renderWorks();refreshActiveWorkBar(P,!!lastJob);}
})();
