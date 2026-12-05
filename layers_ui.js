/* Manual independent layers: no agent roundtrip for copy, layout or timing. */
let layerSelection=new Set(),groupScaleBase=null;
let selectedLayer=null,layerImportKind='image',replaceLayerId=null;
function renderLayerPreview(){
 if(!P)return;const root=$('layerPreview'),timelineMode=!!$('video').dataset.clip;
 for(const l of P.layers||[]){let node=root.querySelector(`[data-layer-node="${l.id}"]`);if(!node){node=document.createElement('div');node.dataset.layerNode=l.id;node.className='preview-layer';root.append(node);node.ondblclick=e=>{e.stopPropagation();openInlineText(node.dataset.layerNode)};node.onclick=e=>{e.stopPropagation();selectLayerFromClick(l.id,e,false)};node.onpointerdown=e=>startPreviewMove(e,node);}
  if(l.type==='text'){StudioBank.paintText(node,l,globalTime);}else{let img=node.querySelector('img');if(!img){node.replaceChildren();img=document.createElement('img');img.draggable=false;node.append(img)}const src=`/overlay-media/${P.id}/${l.asset}`;if(img.getAttribute('src')!==src)img.src=src;img.alt=(P.overlay_assets||[]).find(a=>a.id===l.asset)?.name||l.name;}
  Object.assign(node.style,StudioLayers.style(l,globalTime,$('frame').clientWidth));const active=timelineMode&&l.enabled!==false&&globalTime>=l.start&&globalTime<l.end;node.style.display=active?'block':'none';node.style.zIndex=10+(P.layers||[]).indexOf(l);node.classList.toggle('layer-selected',layerSelection.has(l.id));node.classList.toggle('layer-locked',!!l.locked);
 }
 for(const node of [...root.children])if(!(P.layers||[]).some(l=>l.id===node.dataset.layerNode))node.remove();updatePreviewSelection();
}
function renderLayersUI(selectionOnly=false){
 if(!P)return;
 if(!selectionOnly)drawLayerTracks();else{for(const b of document.querySelectorAll('[data-layer]')){b.classList.toggle('selected',layerSelection.has(b.dataset.layer));b.setAttribute('aria-pressed',layerSelection.has(b.dataset.layer))}}
 renderLayerPreview();renderCaptionList();syncQuickLayerBar();
}
function selectLayer(id,preview=true,extend=false){
 let l=P?.layers?.find(l=>l.id===id);if(!l)return;if(extend){if(layerSelection.has(id))layerSelection.delete(id);else layerSelection.add(id);if(!layerSelection.size){selectedLayer=null;switchTab(false);renderLayersUI();return}if(!layerSelection.has(id))id=[...layerSelection].at(-1)}else layerSelection=new Set([id]);selectedLayer=id;l=P.layers.find(l=>l.id===id);groupScaleBase=null;playing=false;$('video').pause();$('voicePreview').pause();$('play').textContent='▶';switchTab(true);$('edit').hidden=true;$('layerEdit').hidden=false;$('editTab').textContent='تعديل الطبقة';
 if($('layerBankName'))$('layerBankName').textContent=l.bankMotion?'حركة البنك: '+l.bankMotion:'حركة عادية';
 $('layerName').value=l.name;$('layerText').value=l.text||'';$('layerTextFields').hidden=l.type!=='text';$('layerFont').value=l.font||'Hacen Beirut';$('layerColor').value=l.color||'#ffffff';$('layerFontSize').value=l.fontSize||64;
 for(const [id,key] of [['layerStart','start'],['layerEnd','end'],['layerX','x'],['layerY','y'],['layerWidth','width'],['layerOpacity','opacity'],['layerRotation','rotation']])$(id).value=+l[key].toFixed(2);$('layerMotion').value=l.motion||'plain';$('layerEnabled').checked=l.enabled!==false;
 $('layerEnterDuration').value=l.enterDuration??(l.motion==='plain'?.2:.38);$('layerExitDuration').value=l.exitDuration??.24;$('layerExitMotion').value=l.exitMotion||l.motion||'plain';$('wordifyLayer').hidden=l.type!=='text';$('wordifyHint').hidden=l.type!=='text';$('replaceLayerImage').hidden=l.type==='text';document.querySelectorAll('[data-layer-preset]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.layerPreset===l.motion)));
 if($('layerTrack')){$('layerTrack').value=l.track||'caption';$('layerTrack').closest('label').hidden=l.type!=='text'}
 $('layerKind').textContent=l.type==='text'?'طبقة نص · تعدّلها مباشرة':'طبقة '+(l.type==='icon'?'أيقونة':'صورة')+' · قابلة للتحريك';
 renderGroupEdit();renderLayersUI(true);if(preview&&!extend)seek(Math.min(duration()-.001,l.start+Math.min(.5,(l.end-l.start)/2)));
}
function editLayer(){
 const l=P?.layers?.find(l=>l.id===selectedLayer);if(!l||l.locked||lastJob)return;const start=+$('layerStart').value,end=+$('layerEnd').value;
 const nums={enterDuration:+$('layerEnterDuration').value,exitDuration:+$('layerExitDuration').value,start,end,x:+$('layerX').value,y:+$('layerY').value,width:+$('layerWidth').value,opacity:+$('layerOpacity').value,rotation:+$('layerRotation').value};
 if(!Object.values(nums).every(Number.isFinite)||start<0||end<=start||end>86400||nums.x<0||nums.x>100||nums.y<0||nums.y>100||nums.width<1||nums.width>100||nums.opacity<0||nums.opacity>1||Math.abs(nums.rotation)>180||nums.enterDuration<0||nums.enterDuration>5||nums.exitDuration<0||nums.exitDuration>5)return;
 const size=+$('layerFontSize').value;if(l.type==='text'&&(!Number.isFinite(size)||size<16||size>240))return;
 const nextMotion=$('layerMotion').value;if(nextMotion!==l.motion)delete l.bankMotion;if(l.type==='text'){if(nextMotion==='paper'&&l.motion!=='paper'&&$('layerColor').value==='#ffffff')$('layerColor').value='#211d19';else if(l.motion==='paper'&&nextMotion!=='paper'&&$('layerColor').value==='#211d19')$('layerColor').value='#ffffff'}
 if(l.karaoke){const oldStart=l.start,oldEnd=l.end,tokens=$('layerText').value.trim().split(/\s+/u).filter(Boolean);if(tokens.length===l.karaoke.length){l.karaoke=l.karaoke.map((w,i)=>({...w,text:tokens[i],start:start+(w.start-oldStart)*(end-start)/(oldEnd-oldStart),end:start+(w.end-oldStart)*(end-start)/(oldEnd-oldStart)}));}else{delete l.karaoke;delete l.highlightColor;}}
 Object.assign(l,nums,{name:$('layerName').value,motion:$('layerMotion').value,exitMotion:$('layerExitMotion').value,enabled:$('layerEnabled').checked});if(l.type==='text')Object.assign(l,{track:$('layerTrack').value,text:l.karaoke?l.karaoke.map(w=>w.text).join(' '):$('layerText').value,font:$('layerFont').value,color:$('layerColor').value,fontSize:size});
 advancedRenderer();markDirty();document.querySelectorAll('[data-layer-preset]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.layerPreset===l.motion)));renderLayersUI();renderLayerPreview();
}
function addIndependentLayer(kind,asset=null){
 if(!P?.timeline.length||lastJob){toast('ضيف مقطع فيديو أولاً حتى تنحط الطبقة فوقه');return}if((P.layers||[]).length>=100){toast('وصلت الحد: 100 طبقة');return}
 const total=duration(),start=Math.min(globalTime,Math.max(0,total-.1));const l={id:crypto.randomUUID().replaceAll('-','').slice(0,12),type:kind,name:kind==='text'?'نص جديد':asset.name,start,end:Math.min(total,start+3),x:50,y:kind==='text'?63:40,width:kind==='text'?75:kind==='icon'?15:35,opacity:1,rotation:0,motion:'plain',enabled:true};
 if(kind==='text')Object.assign(l,{text:'اكتب نصك هنا',font:P.typography?.font||'Hacen Beirut',fontSize:64,color:'#ffffff'});else l.asset=asset.id;
 P.layers||=[];P.layers.push(l);advancedRenderer();markDirty();selectLayer(l.id);
}
function bindLayerUI(){
 $('groupX').oninput=editGroupPosition;$('groupY').oninput=editGroupPosition;$('groupScale').oninput=editGroupScale;$('singleLayer').onclick=()=>{if(selectedLayer)selectLayer(selectedLayer,false)};
 $('replaceLayerImage').onclick=()=>{const l=P?.layers?.find(l=>l.id===selectedLayer);if(!l||l.type==='text'||lastJob)return;replaceLayerId=l.id;layerImportKind=l.type;$('layerFile').click()};
 $('addTextLayer').onclick=()=>addIndependentLayer('text');
 for(const [id,kind] of [['addImageLayer','image'],['addIconLayer','icon']])$(id).onclick=()=>{if(!P?.timeline.length){toast('ضيف فيديو للتايم لاين أولاً');return}layerImportKind=kind;replaceLayerId=null;$('layerFile').click()};
 $('layerFile').onchange=task(async()=>{const file=$('layerFile').files[0];if(!file||!P)return;const kind=layerImportKind,replacing=replaceLayerId;pendingMutations++;try{if(file.size>8*1024*1024)throw Error('الصورة أكبر من 8 MB');pendingMutations--;await save();const pid=P.id,wid=P.active_work_id,fp=P.edit_fingerprint;pendingMutations++;const image=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error('ما قدرت أقرأ الصورة'));r.readAsDataURL(file)});if(P.id!==pid||P.active_work_id!==wid)throw Error('الفيديو تغيّر؛ أعد الاستيراد');const r=await api('/api/layer-import',{id:pid,work_id:wid,base_fingerprint:fp,name:file.name,image,kind:kind});if(P.id!==pid||P.active_work_id!==wid)throw Error('الفيديو تغيّر؛ الصورة انحفظت بالمكتبة الأصلية');P=r.project;if(replacing){const l=P.layers.find(l=>l.id===replacing);if(!l)throw Error('الطبقة تغيّرت');l.asset=r.asset.id;markDirty();selectLayer(l.id)}else addIndependentLayer(kind,r.asset);toast('انضافت '+(kind==='icon'?'الأيقونة':'الصورة')+' كطبقة مستقلة؛ احفظ التعديلات');}finally{pendingMutations=Math.max(0,pendingMutations-1);$('layerFile').value=''}});
 for(const id of ['layerName','layerText','layerStart','layerEnd','layerX','layerY','layerWidth','layerOpacity','layerRotation','layerColor','layerFontSize'])$(id).oninput=editLayer;
 for(const id of ['layerTrack','layerMotion','layerFont','layerEnabled','layerEnterDuration','layerExitDuration','layerExitMotion'])$(id).onchange=editLayer;
 $('deleteLayer').onclick=()=>{if(!selectedLayer||lastJob)return;if(selectedLayers().some(l=>l.locked)){toast('افتح قفل الطبقات حتى تحذفها');return}const ids=new Set(layerSelection.size?layerSelection:[selectedLayer]);P.layers=P.layers.filter(l=>!ids.has(l.id));selectedLayer=null;layerSelection.clear();markDirty();$('layerEdit').hidden=true;switchTab(false);renderLayersUI()};
 $('duplicateLayer').onclick=()=>{const l=P?.layers?.find(l=>l.id===selectedLayer);if(!l||l.locked||lastJob||P.layers.length>=100)return;const copy=structuredClone(l);copy.id=crypto.randomUUID().replaceAll('-','').slice(0,12);copy.name+=' · نسخة';P.layers.push(copy);markDirty();selectLayer(copy.id,false)};
 for(const [id,delta] of [['layerForward',1],['layerBack',-1]])$(id).onclick=()=>{if(lastJob||selectedLayers().some(l=>l.locked))return;const i=P?.layers?.findIndex(l=>l.id===selectedLayer),j=i+delta;if(i===undefined||i<0||j<0||j>=P.layers.length)return;[P.layers[i],P.layers[j]]=[P.layers[j],P.layers[i]];markDirty();renderLayersUI()};
}

function selectedLayers(){return (P?.layers||[]).filter(l=>layerSelection.has(l.id))}
function replaceLayerRows(rows){const byId=new Map(rows.map(l=>[l.id,l]));P.layers=P.layers.map(l=>byId.get(l.id)||l)}
function selectLayerFromClick(id,e,preview=true){if(lastJob)return;const extend=e.shiftKey||e.metaKey||e.ctrlKey;if(!extend&&layerSelection.size>1&&layerSelection.has(id)){if(preview){const l=P.layers.find(l=>l.id===id);seek(l.start+Math.min(.5,(l.end-l.start)/2))}return}selectLayer(id,preview,extend)}
function renderGroupEdit(){
 const rows=selectedLayers(),many=rows.length>1;$('groupEdit').hidden=!many;$('singleLayerFields').hidden=many;$('layerForward').hidden=many;$('layerBack').hidden=many;$('duplicateLayer').hidden=many;$('splitLayer').hidden=many;$('deleteLayer').textContent=many?'احذف '+rows.length+' طبقات محددة':'احذف الطبقة';if(!many)return;
 $('groupCount').textContent=rows.length+' طبقات محددة · نصوص وصور وأيقونات';const c=LayerGeometry.centre(rows);$('groupX').value=c.x.toFixed(2);$('groupY').value=c.y.toFixed(2);if(!groupScaleBase){groupScaleBase=structuredClone(rows);const limits=LayerGeometry.limits(rows);$('groupScale').min=Math.ceil(limits.min*100);$('groupScale').max=Math.floor(limits.max*100);$('groupScale').value=100;$('groupScaleValue').textContent='100%'}
}
function editGroupPosition(){if(lastJob||selectedLayers().some(l=>l.locked))return;const rows=selectedLayers();if(rows.length<2)return;const c=LayerGeometry.centre(rows),x=+$('groupX').value,y=+$('groupY').value;if(![x,y].every(Number.isFinite)||$('groupX').value===''||$('groupY').value==='')return;replaceLayerRows(LayerGeometry.move(rows,x-c.x,y-c.y));groupScaleBase=null;markDirty();renderGroupEdit();renderLayersUI()}
function editGroupScale(){if(lastJob||!groupScaleBase||selectedLayers().some(l=>l.locked))return;try{const factor=+$('groupScale').value/100;replaceLayerRows(LayerGeometry.scale(groupScaleBase,factor));$('groupScaleValue').textContent=Math.round(factor*100)+'%';markDirty();renderLayersUI()}catch(e){toast(e.message)}}
