"""Opt-in local raster export for full-clip Arabic product works.
Uses the saved independent layer geometry and Sadeq Bank's entry curves.
No network, source mutation, generated speech, cuts, speed changes or agent code.
"""
from pathlib import Path
import json,sys,math,subprocess,time,hashlib
from PIL import Image,ImageDraw,ImageFont,ImageFilter
import arabic_reshaper
from bidi.algorithm import get_display

def clamp(x):return max(0.,min(1.,x))
def ease(x):return 1-(1-clamp(x))**3
def spring(x):return 1. if x>=1 else 1-math.exp(-7*x)*math.cos(11*x)
def report(**kw):print('SADEQ_RENDER '+json.dumps(kw),flush=True)
def karaoke_sprite(l,font,w):
 em=font.size;tokens=l['karaoke'];gap=font.getlength(' ');padx=em*.10
 shaped=[get_display(arabic_reshaper.reshape(z['text'])) for z in tokens]
 widths=[font.getlength(z)+2*padx for z in shaped];tw=sum(widths)+gap*(len(tokens)-1)
 if tw>l['width']*w/100:raise ValueError('الكابشن الملون تجاوز عرض طبقته')
 d=ImageDraw.Draw(Image.new('RGBA',(1,1)));bbox=d.textbbox((0,0),' '.join(shaped),font=font,anchor='ms',stroke_width=2)
 pad=round(em*.4)+20;size=(round(tw)+2*pad,bbox[3]-bbox[1]+2*pad);baseline=pad-bbox[1];positions=[];right=pad+tw
 for width in widths:positions.append(right-width/2);right-=width+gap
 states=[]
 for active in [-1]+list(range(len(tokens))):
  im=Image.new('RGBA',size);shadow=Image.new('RGBA',size);sd=ImageDraw.Draw(shadow)
  for x,word in zip(positions,shaped):sd.text((x,baseline+4),word,font=font,anchor='ms',fill='#000000CC',stroke_width=4,stroke_fill='#000000CC')
  im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(8)));dr=ImageDraw.Draw(im)
  for i,(x,word,width) in enumerate(zip(positions,shaped,widths)):
   dr.text((x,baseline),word,font=font,anchor='ms',fill=l.get('highlightColor','#B8EBFF') if i==active else l.get('color','#FFFFFF'),stroke_width=2,stroke_fill='#171717DD')
  states.append(im)
 return states,(size[0]/2,size[1]/2)

class FeatureWords:
 """RTL whole-word sprites using the native Bank's exact stagger clocks.
 Only feature titles opt in; source-timed subtitle sprites are untouched.
 """
 def __init__(self,l,font):
  self.layer=l;self.em=font.size;words=l['text'].split();self.words=words
  shapes=[get_display(arabic_reshaper.reshape(word)) for word in words]
  widths=[font.getlength(word) for word in shapes];space=font.getlength(' ');tw=sum(widths)+space*(len(words)-1)
  d=ImageDraw.Draw(Image.new('RGBA',(1,1)));bbox=d.textbbox((0,0),get_display(arabic_reshaper.reshape(l['text'])),font=font,anchor='mm',stroke_width=2)
  pad=round(self.em*1.35)+30;self.size=(math.ceil(tw+2*pad),bbox[3]-bbox[1]+2*pad);self.width,self.height=self.size;self.anchor=(self.width/2,pad-bbox[1]);right=(self.width+tw)/2;self.sprites=[]
  for shape,width in zip(shapes,widths):
   x=right-width/2;right-=width+space;at=(x,self.anchor[1]);im=Image.new('RGBA',self.size);sh=Image.new('RGBA',self.size)
   ImageDraw.Draw(sh).text((x,at[1]+4),shape,font=font,anchor='mm',fill='#000000CC',stroke_width=4,stroke_fill='#000000CC');im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
   ImageDraw.Draw(im).text(at,shape,font=font,anchor='mm',fill=l.get('color','#FFFFFF'),stroke_width=2,stroke_fill='#171717DD');self.sprites.append(im)
 def frame(self,local,span):
  result=Image.new('RGBA',self.size);n=len(self.words)
  for i,sprite in enumerate(self.sprites):
   q=clamp((local-i*span*.6/n)/max(.001,span*.4));p=ease(q);dx=dy=0
   if self.layer['bankMotion']=='scrollReveal':alpha=.12+.88*p
   else:alpha=p;dx=(1-p)*.5*self.em;dy=-math.sin(p*math.pi)*.25*self.em
   im=sprite
   if alpha<.9999:im=sprite.copy();im.putalpha(im.getchannel('A').point([round(v*alpha) for v in range(256)]))
   result.alpha_composite(im,(round(dx),round(dy)))
  return result

def render(folder):
 folder=Path(folder);p=json.loads((folder/'props.json').read_text());w,h,fps,n=p['width'],p['height'],p['fps'],p['durationInFrames'];clips=p['clips'];assert len(clips)==1 and clips[0]['from']==0 and not clips[0].get('text')
 assert (w,h,fps)==(2160,3840,60),'This bounded fallback is for the current portrait 4K60 works only.'
 y0=0;rh=h;public=folder/'public';layers=[x for x in p['layers'] if x.get('enabled',True)];prepared=[]
 for l in layers:
  assert l.get('rotation',0)==0 and l.get('bankMotion') in [None,'riseUp','blurIn','wordDrop','rubberPop','scrollReveal','wordPath'] and l.get('motion')=='fade',('Unsupported layer in local fallback',l['id'])
  em=round(l.get('fontSize',64)*w/1080);x=l['x']*w/100;y=l['y']*h/100-y0
  if l['type']=='text':
   f=ImageFont.truetype(str(public/('layer-alexandria.ttf' if l.get('font')=='Alexandria' else 'layer-hacen.ttf')),em)
   text=get_display(arabic_reshaper.reshape(l['text']));pad=math.ceil(em*.45)+20;stroke=2
   d=ImageDraw.Draw(Image.new('RGBA',(1,1)));a,b,c,e=d.textbbox((0,0),text,font=f,anchor='mm',stroke_width=stroke)
   if c-a>l['width']*w/100+4:
    raise ValueError('النص يحتاج التفاف أسطر؛ قصّره أو وسّع طبقته قبل هذا التصدير المحلي')
   im=Image.new('RGBA',(c-a+pad*2,e-b+pad*2));at=(pad-a,pad-b)
   sh=Image.new('RGBA',im.size);ImageDraw.Draw(sh).text((at[0],at[1]+4),text,font=f,anchor='mm',fill='#000000CC',stroke_width=4,stroke_fill='#000000CC');sh=sh.filter(ImageFilter.GaussianBlur(8));im.alpha_composite(sh)
   ImageDraw.Draw(im).text(at,text,font=f,anchor='mm',fill=l.get('color','#FFFFFF'),stroke_width=stroke,stroke_fill='#171717DD')
   # Preserve the font's actual middle anchor, as used in source preflight.
   anchor=(pad-a,pad-b)
  else:
   assert l['type']=='icon';side=round(l['width']*w/100);im=Image.open(public/l['src']).convert('RGBA').resize((side,side),Image.Resampling.LANCZOS);anchor=(side/2,side/2)
  if l.get('karaoke'):im,anchor=karaoke_sprite(l,f,w)
  elif l['type']=='text' and l.get('bankMotion') in ['scrollReveal','wordPath']:im=FeatureWords(l,f);anchor=im.anchor
  prepared.append((l,im,anchor,x,y,em))
 # Derive the overlay region from actual sprites plus the largest entry move,
 # scale and blur. Manual position edits therefore cannot be silently clipped.
 if prepared:
  lo=min(y-anchor[1]*1.12-em-60 for l,im,anchor,x,y,em in prepared)
  hi=max(y+((im[0] if isinstance(im,list) else im).height-anchor[1])*1.12+em+60 for l,im,anchor,x,y,em in prepared)
  y0=max(0,math.floor(lo/2)*2);rh=max(2,min(h-y0,math.ceil((hi-y0)/2)*2))
  prepared=[(l,im,anchor,x,y-y0,em) for l,im,anchor,x,y,em in prepared]
 ffmpeg_log=folder/'local-compositor-ffmpeg.log'
 cmd=['ffmpeg','-nostdin','-v','error','-y','-threads','2','-f','rawvideo','-pixel_format','rgba','-video_size',f'{w}x{rh}','-framerate',str(fps),'-i','pipe:0','-threads','2','-i',str(public/clips[0]['src']),'-filter_complex_threads','2','-filter_complex',f'[0:v]format=yuva420p[g];[1:v]fps={fps}:start_time=0,tpad=stop_mode=clone:stop_duration=0.05[b];[b][g]overlay=0:{y0}:shortest=1:format=yuv420[v]','-map','[v]','-an','-frames:v',str(n),'-r',str(fps),'-c:v','h264_videotoolbox','-b:v','80M','-pix_fmt','yuv420p','-movflags','+faststart',str(folder/'video.mp4')]
 start=time.monotonic();cache={};last=-1
 report(phase='frames',progress=0,rendered_frames=0,encoded_frames=0,total_frames=n,concurrency=1,encoding_mode='videotoolbox')
 with ffmpeg_log.open('wb') as log:
  proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=log)
  try:
   for frame in range(n):
    t=frame/fps;active=[z for z in prepared if z[0]['start']<=t<z[0]['end']];steady=all(t-z[0]['start']>=z[0].get('enterDuration',.22) and z[0]['end']-t>=z[0].get('exitDuration',.15) and not any(0<=t-word['start']<.065 for word in z[0].get('karaoke',[])) for z in active);key=tuple((z[0]['id'],next((i for i,word in enumerate(z[0].get('karaoke',[])) if word['start']<=t<word['end']),-1)) for z in active)
    raw=cache.get(key) if steady else None
    if raw is None:
     canvas=Image.new('RGBA',(w,rh))
     for l,original,anchor,x,y,em in active:
      d=max(.05,l['end']-l['start']);local=t-l['start'];incoming=min(l.get('enterDuration',.22),d/2);outgoing=min(l.get('exitDuration',.15),d/2);alpha=min(1. if incoming==0 else ease(local/incoming),1. if outgoing==0 else ease((d-local)/outgoing))*l.get('opacity',1)
      k=clamp(local/max(.001,incoming));q=ease(k);scale=1.;dy=0.;dx=0.;rotation=0.;blur=0.;bank=l.get('bankMotion')
      if bank=='riseUp':dy=(1-q)*.65*em
      elif bank=='blurIn':scale=1+.1*(1-q);blur=(1-q)*.25*em
      elif bank=='wordDrop':dy=-(1-spring(k))*.9*em
      elif bank=='rubberPop':scale=.65+.35*spring(k)
      elif bank=='wordPath':dx=(1-q)*.75*em;dy=-math.sin(q*math.pi)*.35*em;rotation=(1-q)*-8
      if isinstance(original,list):
       wi=next((i for i,word in enumerate(l['karaoke']) if word['start']<=t<word['end']),-1)
       im=original[wi+1]
       if wi>=0:
        word=l['karaoke'][wi];kword=clamp((t-word['start'])/min(.065,(word['end']-word['start'])/3))
        if kword<1:im=Image.blend(original[0],im,kword)
      elif isinstance(original,FeatureWords):im=original.frame(local,incoming)
      else:im=original
      if abs(scale-1)>.0001:im=im.resize((max(1,round(im.width*scale)),max(1,round(im.height*scale))),Image.Resampling.LANCZOS)
      if abs(rotation)>.001:im=im.rotate(-rotation,resample=Image.Resampling.BICUBIC,center=anchor)
      if blur>.04:im=im.filter(ImageFilter.GaussianBlur(blur))
      if alpha<.9999:
       im=im.copy();im.putalpha(im.getchannel('A').point([round(v*alpha) for v in range(256)]))
      if bank=='riseUp' and q<.9999:
       im=im.copy();mask=im.getchannel('A');cut=round((1-q)*im.height);ImageDraw.Draw(mask).rectangle((0,0,im.width,cut),fill=0);im.putalpha(mask)
      xx=round(x-anchor[0]*scale+dx);yy=round(y-anchor[1]*scale+dy);canvas.alpha_composite(im,(xx,yy))
     raw=canvas.tobytes()
     if steady:
      cache[key]=raw
      if len(cache)>10:cache.pop(next(iter(cache)))
    proc.stdin.write(raw)
    if frame%60==0 or frame==n-1:report(phase='frames',progress=round((frame+1)/n*95,1),rendered_frames=frame+1,encoded_frames=frame+1,total_frames=n)
   proc.stdin.close();rc=proc.wait()
   if rc:raise RuntimeError(ffmpeg_log.read_text()[-2200:])
  except BaseException:
   if proc.poll() is None:proc.terminate();proc.wait()
   raise
 m=json.loads((folder/'manifest.json').read_text());m.update(actual_renderer='local_pillow_ffmpeg',motion_model='Sadeq Bank native scrollReveal/wordPath whole-word stagger and curves; riseUp/blurIn/wordDrop/rubberPop lockups; source-timed two-word karaoke with active glyph color (no background)',video_decoding='ffmpeg_full_source',overlay_geometry='saved_independent_layers',source_footage_untouched=True);(folder/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2));(folder/'local-compositor.json').write_text(json.dumps(dict(actual_renderer='local_pillow_ffmpeg',region=[0,y0,w,rh],frames=n,fps=fps,seconds=time.monotonic()-start,whole_source=True,motion_note=m['motion_model'],ffmpeg=cmd),ensure_ascii=False,indent=2))
 report(phase='encode',progress=100,rendered_frames=n,encoded_frames=n,total_frames=n)
if __name__=='__main__':render(sys.argv[1])
