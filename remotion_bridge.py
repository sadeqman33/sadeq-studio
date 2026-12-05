"""Original Sadeq timeline adapter for local, pinned Remotion rendering.

Only structured edit data enters our fixed React composition. No generated code,
remote media, cloud deployment or changes to source footage.
"""
import json, math, os, subprocess, sys
from pathlib import Path
import hyperframes_bridge as hf
import layers as ly
import render_settings as rs
import render_runtime as rr

ROOT=Path(__file__).resolve().parent
VERSION='4.0.534'
FPS=30

def local_layer_export_enabled(p,props):
    """Only explicitly configured works use the bounded local fallback."""
    try:
        allowed=json.loads((Path.home()/'.config/sadeq-studio/local-layer-exports.json').read_text())
    except (OSError,ValueError):return False
    if not isinstance(allowed,dict):return False
    ids=allowed.get(p['id'],[])
    if not isinstance(ids,list) or p.get('active_work_id') not in ids:return False
    supported={None,'riseUp','blurIn','wordDrop','rubberPop','scrollReveal','wordPath'}
    return ((props['width'],props['height'],props['fps'])==(2160,3840,60)
            and len(props['clips'])==1 and not props['clips'][0].get('text')
            and all(l.get('type') in ['text','icon'] and l.get('motion')=='fade'
                    and l.get('bankMotion') in supported and l.get('rotation',0)==0
                    for l in props.get('layers',[])))

def ready():
    for package in ['remotion','@remotion/bundler','@remotion/renderer','@remotion/media']:
        file=ROOT/'node_modules'/package/'package.json'
        if not file.exists() or json.loads(file.read_text()).get('version')!=VERSION:return False
    return True

def frame_plan(p):
    """Round cumulative boundaries, so many clips never accumulate timing drift."""
    w,h,fps=rs.dimensions(p)
    elapsed=0; end_frame=0; clips=[]
    for i,c in enumerate(p['timeline']):
        duration=c['end']-c['start']
        if not math.isfinite(duration) or duration<1/fps:raise ValueError('Remotion يحتاج كل مقطع بطول إطار واحد على الأقل حسب الفريمات المختارة')
        elapsed+=duration; boundary=round(elapsed*fps)
        clips.append({**c,'src':f'clip-{i}.mp4','from':end_frame,'frames':boundary-end_frame})
        end_frame=boundary
    if not clips:raise ValueError('ضيف مقاطع للتايم لاين')
    return {'width':w,'height':h,'fps':fps,'durationInFrames':end_frame,
            'clips':clips,'profile':{'colors':p.get('profile',{}).get('colors',[])},
            'typography':p.get('typography',{}),'motion_style':p.get('motion_style','plain')}

def prepare(p,out,probe,command,font,j):
    if not ready():raise ValueError('Remotion يحتاج إعداد: شغّل setup-remotion.command')
    props=frame_plan(p); assets={a['id']:a for a in p['assets']}
    metas=[]
    for c in props['clips']:
        source=Path(assets[c['asset']]['path']); meta=probe(source)
        metas.append((source,meta))
    folder=out/'remotion';public=folder/'public';public.mkdir(parents=True)
    # Private font bytes remain in this local export directory, never in a package.
    (public/'brand.ttf').write_bytes(font.read_bytes())
    for i,(c,(source,meta)) in enumerate(zip(props['clips'],metas)):
        j['message']=f'أجهّز مقاطع Remotion: {i+1} / {len(metas)}'
        duration=c['frames']/props['fps']
        cmd=['ffmpeg','-v','error','-ss',str(c['start']),'-i',str(source)]
        silent=c.get('mute',False) or not meta['audio']
        if silent:cmd+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
        cmd+=['-t',str(duration),'-vf',rr.clip_filter(meta,props['width'],props['height'],props['fps'],pad_tail=True),
              '-map','0:v:0','-map','1:a:0' if silent else '0:a:0','-af','apad',
              '-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p']
        if meta.get('hdr'):cmd+=['-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709']
        cmd+=['-c:a','aac','-ar','48000','-ac','2','-movflags','+faststart','-y',str(public/c['src'])]
        rr.cached_clip(source,public/c['src'],cmd,command,max(180,int(duration*15)),out.parent.parent/'.render-cache/remotion',j)
    props['layers']=ly.freeze(p,public)
    (folder/'props.json').write_text(json.dumps(props,ensure_ascii=False,indent=2))
    (folder/'manifest.json').write_text(json.dumps({'engine':'remotion','version':VERSION,
        'memory_revision':p.get('draft_memory_revision'),'work_id':p.get('active_work_id'),
        'source_clips':p['timeline'],'durationInFrames':props['durationInFrames'],'fps':props['fps']},ensure_ascii=False,indent=2))
    return folder,props

def render(p,out,probe,command,font,j):
    rr.phase(j,'prepare','أجهّز المقاطع؛ أستخدم النسخ المحضّرة إذا ما تغيّرت…')
    folder,props=prepare(p,out,probe,command,font,j)
    log=out/'remotion.log';total=props['durationInFrames']/props['fps']
    rr.phase(j,'bundle',f'أجهّز Remotion {props["width"]}×{props["height"]} · {props["fps"]} فريم…')
    try:
        runner=([sys.executable,str(ROOT/'local_layer_renderer.py'),str(folder)]
                if local_layer_export_enabled(p,props)
                else [hf.node(),str(ROOT/'remotion/render.cjs'),str(folder)])
        env={**hf.environment(),'SADEQ_REMOTION_BUNDLE_CACHE':os.environ.get('SADEQ_REMOTION_BUNDLE_CACHE',str(out.parent.parent/'.render-cache/remotion-bundle'))}
        result=rr.monitored(runner,log,j,
                            max(600,int(total*45)),cwd=ROOT,env=env)
    except subprocess.TimeoutExpired:raise ValueError('تصدير Remotion تجاوز الوقت؛ المسودة والتفاصيل محفوظة')
    if result or not (folder/'video.mp4').exists():
        raise ValueError('Remotion ما كمل التصدير: '+log.read_text(errors='replace')[-1200:])
    rr.phase(j,'audio','أجمع الصوت حسب قصّات التايم لاين وأحفظ الفيديو…')
    # Retain cut/muted source audio independently of React video decoding.
    (folder/'concat.txt').write_text('\n'.join(f"file 'public/{c['src']}'" for c in props['clips']))
    command(['ffmpeg','-v','error','-f','concat','-safe','0','-i',str(folder/'concat.txt'),
             '-vn','-c:a','aac','-ar','48000','-ac','2','-t',str(total),'-y',str(folder/'source-audio.m4a')],180)
    command(['ffmpeg','-v','error','-i',str(folder/'video.mp4'),'-i',str(folder/'source-audio.m4a'),
             '-map','0:v:0','-map','1:a:0','-c','copy','-t',str(total),'-movflags','+faststart',
             '-y',str(out/'final.mp4')],180)
    return props['width'],props['height'],total
