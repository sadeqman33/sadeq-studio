"""Explicit, user-started in-Studio creation. No changes to existing work edits."""
import copy, json, math, unicodedata, uuid
from pathlib import Path
import style_packs as sp
import style_compiler as sc

DEFAULTS={'preset':'product','pace':'balanced','duration':30,'captions':'pairs','features':True,'icons':True,'motion':'riseUp','font':'Hacen Beirut','position':'lower','audio':'original','ratio':'9:16','resolution':'1080','fps':30,'output':'render','style_pack':None,'renderer':None}
CHOICES={'preset':['product','story','educational','montage'],'pace':['calm','balanced','energetic'],'duration':[15,30,45,60],'captions':['off','words','pairs'],'motion':['plain','riseUp','blurIn','rubberPop'],'font':['Hacen Beirut','Alexandria'],'position':['lower','middle'],'audio':['original','mute'],'ratio':['9:16','16:9'],'resolution':['1080','4k'],'fps':[30,60],'output':['render','draft']}

def settings(raw,data_dir=None):
    if not isinstance(raw,dict) or set(raw)-set(DEFAULTS):raise ValueError('خيارات إنشاء الفيديو غير صالحة')
    value={**DEFAULTS,**raw}
    for key,options in CHOICES.items():
        if isinstance(value[key],bool) or value[key] not in options:raise ValueError('خيار غير صالح: '+key)
    for key in ['features','icons']:
        if not isinstance(value[key],bool):raise ValueError('خيار غير صالح: '+key)
    pack_id=value.get('style_pack')
    if pack_id=='': pack_id=None
    if pack_id is not None and (isinstance(pack_id,bool) or not isinstance(pack_id,str) or not sp.has_style_pack(pack_id,data_dir=data_dir)):
        raise ValueError('خيار غير صالح: style_pack')
    value['style_pack']=pack_id
    rend=value.get('renderer')
    if rend=='': rend=None
    if rend is not None and (isinstance(rend,bool) or not isinstance(rend,str) or rend not in ['hybrid','remotion','hyperframes']):
        raise ValueError('خيار غير صالح: renderer')
    value['renderer']=rend
    return value

def _engine_ready(s,engine):
    if engine=='hybrid': return s.hybrid_ready()
    if engine=='remotion': return s.rm.ready()
    if engine=='hyperframes': return s.hf.ready()
    return False

def _transcripts_ready(p,ids,s):
    known={a['id']:a for a in p['assets']}
    for aid in ids:
        a=known[aid]
        rec=s.current_video_record(p,a)
        status=(rec or {}).get('transcript',{}).get('status')
        if status in ('transcribed','no_audio','no_speech_detected'): continue
        if a.get('audio') is False: continue
        return False
    return True

def prepare(p,d):
    import server as s
    if p.get('active_work_id')!=d.get('work_id') or s.edit_fingerprint(p)!=d.get('base_fingerprint'):raise ValueError('الفيديو تغيّر؛ حدّث الصفحة قبل الإنشاء')
    if p.get('memory_document_warnings'):raise ValueError('صلّح ملفات ذاكرة المشروع قبل الإنشاء')
    ids=d.get('assets');known={a['id']:a for a in p['assets']}
    if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(not isinstance(i,str) or i not in known for i in ids) or len(set(ids))!=len(ids):raise ValueError('اختار من مقطع إلى 12 مقطع من هالمشروع')
    request=d.get('request','')
    if not isinstance(request,str) or not request.strip() or len(request)>2000:raise ValueError('اكتب فكرة الفيديو، لحد 2000 حرف')
    raw_settings=copy.deepcopy(d.get('settings',{}))
    if isinstance(raw_settings,dict):
        if 'style_pack' in d and 'style_pack' not in raw_settings: raw_settings['style_pack']=d['style_pack']
        if 'renderer' in d and 'renderer' not in raw_settings: raw_settings['renderer']=d['renderer']
    opts=settings(raw_settings,data_dir=s.DATA)
    if opts['style_pack']:
        preferred=opts['renderer'] or ('hybrid' if s.hybrid_ready() else ('remotion' if s.rm.ready() else 'hyperframes'))
        if not _engine_ready(s,preferred):raise ValueError('جهّز محرك الفيديو من إعدادات Studio أولاً')
        return {'request':request.strip(),'assets':ids,'settings':opts,'renderer':preferred,'mode':'style_pack','transcripts_ready':_transcripts_ready(p,ids,s),'fingerprints':{i:s.vl.fingerprint(known[i]) for i in ids}}
    if not s.CODEX:raise ValueError('الإيجنت يحتاج Codex CLI على هالجهاز')
    engine=opts['renderer'] or ('remotion' if s.rm.ready() else ('hyperframes' if s.hf.ready() else 'hybrid'))
    if not _engine_ready(s,engine):raise ValueError('جهّز محرك الفيديو من إعدادات Studio أولاً')
    if not s.typo.FONTS[opts['font']].is_file():raise ValueError('الخط المختار مو موجود على الجهاز')
    return {'request':request.strip(),'assets':ids,'settings':opts,'renderer':engine,'mode':'codex','fingerprints':{i:s.vl.fingerprint(known[i]) for i in ids}}

def clean(text):
    return ' '.join(''.join(ch for ch in text if not unicodedata.category(ch).startswith('P')).split())

def speech_layers(p,clip,record,opts,offset):
    transcript=(record or {}).get('transcript',{})
    if transcript.get('status')=='no_speech_detected':return []
    if transcript.get('status')!='transcribed':raise ValueError('الكابشن يحتاج تفريغ كلام ناجح؛ جرّب التفريغ أو اختار بدون كابشن')
    words=[]
    for segment in transcript.get('segments',[]):
        if segment['end']<=clip['start'] or segment['start']>=clip['end']:continue
        if not segment.get('words'):raise ValueError('التفريغ ما بيه توقيت كلمات؛ أعد التفريغ أو اختار بدون كابشن')
        for item in segment['words']:
            a=max(clip['start'],float(item['start']));b=min(clip['end'],float(item['end']));text=clean(str(item.get('text','')))
            if text and math.isfinite(a+b) and b>a:
                # A timestamp can contain multiple tokens; split without inventing words.
                tokens=text.split();step=(b-a)/len(tokens)
                words.extend((token,offset+a-clip['start']+k*step,offset+a-clip['start']+(k+1)*step) for k,token in enumerate(tokens))
    rows=[];size=2 if opts['captions']=='pairs' else 1
    while words:
        group=[words.pop(0)]
        if size==2 and words and 0<=words[0][1]-group[-1][2]<.35:group.append(words.pop(0))
        row=text_layer(' '.join(w[0] for w in group),group[0][1],group[-1][2],opts)
        row.update(name='كابشن آلي · '+row['text'],track='caption',fontSize=54,y=68,width=66,motion='fade',enterDuration=min(.12,(row['end']-row['start'])/3),exitDuration=min(.1,(row['end']-row['start'])/3))
        row.pop('bankMotion',None);rows.append(row)
    return rows

def text_layer(text,start,end,opts):
    row={'id':uuid.uuid4().hex[:12],'type':'text','name':'ميزة · '+text[:80],'track':'title','text':text,'start':start,'end':end,'x':50,'y':64 if opts['position']=='lower' else 48,'width':62,'font':opts['font'],'fontSize':66,'color':'#ffffff','motion':'plain','enterDuration':.32,'exitDuration':.18,'exitMotion':'fade','enabled':True}
    if opts['motion']!='plain':row['bankMotion']=opts['motion']
    return row

def assemble(p,result,opts,ids):
    import server as s
    clips=result.get('clips',[])
    if not isinstance(clips,list) or not 1<=len(clips)<=30 or any(c.get('asset') not in ids for c in clips):raise ValueError('الإيجنت لازم يستخدم مقاطعك المختارة فقط')
    candidate=copy.deepcopy(p);tl=[];layers=[];offset=0;known_icons={a['id'] for a in p.get('overlay_assets',[]) if a.get('kind')=='icon'}
    for c in clips:
        icon=c.get('icon','')
        if icon and icon not in known_icons:raise ValueError('أيقونة الإيجنت مو موجودة بالمشروع')
        row={k:v for k,v in c.items() if k!='icon'};row.update(id=uuid.uuid4().hex[:12],mute=opts['audio']=='mute',text='',motion='plain')
        tl.append(row)
    candidate['timeline']=tl;s.validate_timeline(candidate,tl)
    if sum(c['end']-c['start'] for c in tl)>90:raise ValueError('المسودة أطول من 90 ثانية؛ جرّب طلب أقصر')
    for source,clip in zip(clips,tl):
        length=clip['end']-clip['start'];feature=None
        if opts['features'] and source.get('text','').strip():
            feature=text_layer(source['text'].strip(),offset+source['textStart'],offset+source['textEnd'],opts);layers.append(feature)
            if opts['icons'] and source.get('icon'):
                feature.update(x=44,width=38)
                icon={'id':uuid.uuid4().hex[:12],'type':'icon','name':'أيقونة · '+source['text'][:70],'asset':source['icon'],'start':feature['start'],'end':feature['end'],'x':70,'y':feature['y'],'width':12,'motion':'plain','enterDuration':.32,'exitDuration':.18,'exitMotion':'fade','enabled':True}
                if opts['motion']!='plain':icon['bankMotion']=opts['motion']
                layers.append(icon)
        if opts['captions']!='off':
            asset=next(a for a in p['assets'] if a['id']==clip['asset'])
            if asset.get('audio',True):
                for caption in speech_layers(candidate,clip,s.current_video_record(p,asset),opts,offset):
                    spans=[(caption['start'],caption['end'])]
                    if feature:spans=[(a,b) for a,b in [(caption['start'],min(caption['end'],feature['start'])),(max(caption['start'],feature['end']),caption['end'])] if b-a>.06]
                    for a,b in spans:
                        item=copy.deepcopy(caption);item.update(id=uuid.uuid4().hex[:12],start=a,end=b);layers.append(item)
        offset+=length
    candidate.update(layers=s.ly.validate(candidate,layers),ratio=opts['ratio'],renderer=p.get('renderer','remotion'),typography={'font':opts['font'],'style':'classic'},export_settings={'resolution':opts['resolution'],'fps':opts['fps']},motion_style='plain',creation_settings=opts)
    candidate['voiceover']=s.vo.settings(candidate);candidate['voiceover'].update(enabled=False,asset=None,trimStart=0,trimEnd=0,originalGain=1)
    return candidate

def _build_style_pack_clips(p,ids,opts,s):
    known={a['id']:a for a in p['assets']}
    target_dur=float(opts.get('duration',30))
    per_asset_budget=max(2.0,target_dur/max(1,len(ids)))
    clips=[]; used=0.0
    for idx,aid in enumerate(ids):
        a=known[aid]; meta=s.probe(Path(a['path'])); dur=float(meta['duration'])
        if dur<=0.1: continue
        rec=s.current_video_record(p,a)
        t=(rec or {}).get('transcript') or {}
        chosen_start=0.0; chosen_end=min(dur,per_asset_budget)
        if t.get('status')=='transcribed' and t.get('segments'):
            segs=[seg for seg in t['segments'] if isinstance(seg,dict) and float(seg.get('end',0))>float(seg.get('start',0))]
            if segs:
                remaining=max(1.5,target_dur-used)
                chosen_start=max(0.0,float(segs[0]['start'])-0.12)
                chosen_end=min(dur,float(segs[0]['end'])+0.12)
                for seg in segs[1:]:
                    cand_end=min(dur,float(seg['end'])+0.12)
                    if cand_end-chosen_start<=min(remaining,per_asset_budget*1.35):
                        chosen_end=cand_end
                    else:
                        break
        chosen_end=min(dur,max(chosen_start+0.2,chosen_end))
        clip_entry={'id':f'c{idx+1}','asset':aid,'start':round(chosen_start,3),'end':round(chosen_end,3),'mute':opts['audio']=='mute'}
        if opts['pace']=='energetic' and t.get('status')=='transcribed':
            clip_entry['tighten_silences']=True
        clips.append(clip_entry)
        used+=chosen_end-chosen_start
        if used>=target_dur: break
    if not clips: raise ValueError('ما لقينا مدة صالحة داخل المقاطع المختارة')
    return clips

def _run_style_pack(pid,spec,j):
    import server as s
    opts=spec['settings']; ids=spec['assets']
    p=s.project(pid)
    j.update(stage='analysis',message='أتأكد من التفريغ المحلي للمقاطع المختارة…')
    for aid in ids:
        a=next((x for x in p['assets'] if x['id']==aid),None)
        if not a: continue
        rec=s.current_video_record(p,a)
        status=(rec or {}).get('transcript',{}).get('status')
        if status in ('transcribed','no_audio','no_speech_detected'): continue
        meta=s.probe(Path(a['path']))
        if meta.get('audio'):
            s.transcribe_only(pid,aid,j)
    j.update(stage='planning',message='أصرف حزمة الستايل محلياً بدون انتظار إضافي…')
    p=s.project(pid)
    clips=_build_style_pack_clips(p,ids,opts,s)
    total_dur=sum(c['end']-c['start'] for c in clips)
    beats=[]
    if total_dur>=2.0 and opts['pace']!='calm':
        beats.append({'id':'beat_punch_1','macro':'camera_punch_in','clip_id':clips[0]['id'],'scale':1.10,'at':round(min(1.0,total_dur*0.35),3),'hold':round(min(1.2,total_dur*0.4),3)})
    edit_spec={
        'schema_version':sc.EDIT_SPEC_VERSION,
        'style_pack':opts['style_pack'],
        'aspect':opts['ratio'],
        'renderer':spec['renderer'],
        'clips':clips,
        'captions':{
            'enabled':opts['captions']!='off',
            'source':'aligned_transcript',
            'max_words_per_chunk':2 if opts['captions']=='pairs' else 3,
            'y':64.0 if opts['position']=='lower' else 58.0,
        },
        'beats':beats,
    }
    transcripts,media_analysis=s._hydrated_media_for_assets(p,ids)
    compiled=sc.compile_edit_spec(
        edit_spec,
        project_memory=s._style_memory(p),
        aligned_transcripts=transcripts,
        media_analysis=media_analysis,
        data_dir=s.DATA,
    )
    j.update(stage='layers',message='أحفظ المسودة القابلة للتعديل…')
    with s.LOCK:
        latest=s.project(pid)
        if spec['fingerprints']!={a['id']:s.vl.fingerprint(a) for a in latest['assets'] if a['id'] in ids}:
            raise ValueError('ملف مصدر تغيّر أثناء التخطيط؛ أعد الإنشاء')
        candidate=copy.deepcopy(latest)
        candidate.update(
            timeline=compiled['timeline'],
            layers=compiled['layers'],
            v2_clips=compiled.get('v2_clips',[]),
            caption_track=compiled.get('caption_track'),
            audio_tracks=compiled.get('audio_tracks'),
            film_finish=compiled.get('film_finish'),
            style_pack=compiled.get('style_pack'),
            edit_spec=compiled.get('edit_spec'),
            ratio=compiled.get('ratio',opts['ratio']),
            renderer=spec['renderer'],
            typography=s.typo.settings(compiled.get('typography',latest.get('typography'))),
            export_settings={'resolution':opts['resolution'],'fps':opts['fps']},
            motion_style='plain',
            creation_settings=opts,
            draft_reason=spec['request'],
            draft_origin='studio_style_pack',
            draft_memory_revision=s.pm.memory(latest)['revision'],
        )
        candidate['voiceover']=s.vo.settings(candidate);candidate['voiceover'].update(enabled=False,asset=None,trimStart=0,trimEnd=0,originalGain=1)
        s.history(latest);s.works.checkpoint(latest,s.DATA/pid);s.works.begin(candidate,s.DATA/pid,spec['request'][:100]);s.save(candidate)
    j['work_id']=candidate['active_work_id']
    j['compiled_ms']=compiled.get('compile_ms')
    if opts['output']=='render':
        j.update(stage='render',message='المسودة جاهزة؛ أصدّر الفيديو…');s.export(pid,j)
    j.update(stage='done',completion_message='فيديوك جاهز بحزمة الستايل، وكل الطبقات قابلة للتعديل ✅' if opts['output']=='draft' else 'الفيديو وملف MP4 جاهزين بحزمة الستايل ✅')

def run(pid,spec,j):
    if spec.get('mode')=='style_pack' or (spec.get('settings') or {}).get('style_pack'):
        return _run_style_pack(pid,spec,j)
    import server as s
    opts=spec['settings'];ids=spec['assets'];j.update(stage='analysis',message='أراجع المقاطع المختارة ومعرفة المشروع…')
    p=s.project(pid)
    needed=set(ids)|set(p.get('approved_reference_ids',[]))
    for a in p['assets']:
        if a['id'] in needed:s.analyze_one(pid,a,j)
    p=s.project(pid)
    if not p.get('analysis_at'):
        with s.LOCK:
            p=s.project(pid);p['knowledge_documents']=s.cache_documents(p);p['analysis_at']=s.time.time();s.save(p)
    if not s.pm.memory(p).get('input_signature'):s.learn_memory(pid,j)
    p=s.project(pid);selected=[a for a in p['assets'] if a['id'] in ids]
    j.update(stage='planning',message='الإيجنت يرتّب القصة والكتابة حسب اختياراتك…')
    text,meta,frames=s.draft_context(p,j,selected);schema=copy.deepcopy(s.PRODUCTION_SCHEMA)
    icons=[{'id':a['id'],'name':a['name']} for a in p.get('overlay_assets',[]) if a.get('kind')=='icon'] if opts['icons'] else []
    schema['properties']['clips']['items']['properties']['icon']={'type':'string','enum':['']+[a['id'] for a in icons]};schema['properties']['clips']['items']['required'].append('icon')
    prompt=s.RULES+'\n'+s.se.RULES+'\nCreate a complete editable cut using only selected source ids. Preserve coherent speech. Respect user settings and saved identity. Duration is a target, not permission to cut a spoken word. Maximum 90 seconds/30 clips. Do not repeat footage to pad duration. Motion is provided by the selected layer preset, no camera moves or generated scenes. Text is a short verified feature label, NOT a speech caption. At most 8 words per feature. Use an empty label when it adds no value. If features=false, ALL text must be empty. textStart/textEnd are relative to each trimmed clip, must satisfy 0 <= textStart < textEnd <= end-start even for empty text. Keep feature durations brief so spoken captions have room. textY=64, motion=plain. Choose an icon ONLY if its meaning is clear and matches the feature, otherwise empty string. No invented assets.\n'+json.dumps({'settings':opts,'request':spec['request'],'profile':p['profile'],'assets':meta,'available_icons':icons},ensure_ascii=False)+'\nSaved evidence:\n'+text
    result=s.ask_agent(pid,prompt,schema,frames,j)
    j.update(stage='layers',message='أجهّز طبقات الكتابة والحركات والكابشن…')
    with s.LOCK:
        latest=s.project(pid)
        if spec['fingerprints']!={a['id']:s.vl.fingerprint(a) for a in latest['assets'] if a['id'] in ids}:raise ValueError('ملف مصدر تغيّر أثناء التخطيط؛ أعد الإنشاء')
        candidate=assemble(latest,result,opts,ids);candidate['renderer']=spec['renderer'];candidate.update(draft_reason=result['reason'],draft_origin='studio_agent',draft_memory_revision=s.pm.memory(latest)['revision'])
        s.history(latest);s.works.checkpoint(latest,s.DATA/pid);s.works.begin(candidate,s.DATA/pid,spec['request'][:100]);s.save(candidate)
    j['work_id']=candidate['active_work_id']
    if opts['output']=='render':
        j.update(stage='render',message='المسودة جاهزة؛ أصدّر الفيديو…');s.export(pid,j)
    j.update(stage='done',completion_message='فيديوك جاهز، وكل الطبقات قابلة للتعديل ✅' if opts['output']=='draft' else 'الفيديو وملف MP4 جاهزين ✅')
