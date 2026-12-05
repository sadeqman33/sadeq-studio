"""Offline, resumable speech audit. Never modifies input media."""
import argparse,hashlib,json,math,os,subprocess,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
VERSION='voice-reference-audit-1'
EXT={'.mov','.mp4','.mkv','.wav','.mp3','.m4a','.aac','.flac','.aiff','.webm'}
def save(p,d):
 t=p.with_suffix(p.suffix+'.tmp');t.write_text(json.dumps(d,ensure_ascii=False,indent=2));t.replace(p)
def probe(p):
 try:
  d=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=index,codec_type,sample_rate,channels','-of','json',str(p)],timeout=45))
  st=p.stat();return {'source':str(p),'fingerprint':hashlib.sha256(f'{VERSION}|{p.resolve()}|{st.st_size}|{st.st_mtime_ns}'.encode()).hexdigest(),'duration':float(d['format'].get('duration',0)),'streams':d['streams']}
 except Exception as e:return {'source':str(p),'status':'failed_probe','error':str(e)}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',required=True);ap.add_argument('--out',required=True);ap.add_argument('--model',required=True);ap.add_argument('--only-ugc',action='store_true');a=ap.parse_args()
 root=Path(a.root).resolve();out=Path(a.out).resolve();model=Path(a.model).resolve()
 if not root.is_dir() or not (model/'weights.safetensors').is_file():raise ValueError('Source directory and cached local model are required')
 if out==root or root in out.parents:raise ValueError('Output must be outside source library')
 os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
 import numpy as np,torch,mlx_whisper
 from silero_vad import load_silero_vad,get_speech_timestamps
 torch.set_num_threads(1);vad=load_silero_vad();out.mkdir(parents=True,exist_ok=True)
 paths=sorted(p for p in root.rglob('*') if p.is_file() and not p.name.startswith('.') and p.suffix.lower() in EXT and (not a.only_ugc or any(x.name.lower().strip()=='ugc' for x in p.parents if x!=root)))
 with ThreadPoolExecutor(max_workers=4) as pool:inventory=list(pool.map(probe,paths))
 save(out/'inventory.json',inventory);print('Inventory',len(paths),'files',round(sum(x.get('duration',0) for x in inventory)/60,2),'minutes',flush=True)
 def summary():
  states={}
  for x in inventory:states[x.get('status','pending')]=states.get(x.get('status','pending'),0)+1
  save(out/'audit-summary.json',{'total':len(inventory),'states':states,'training_started':False,'listened_by_assistant':False,'all_speakers_verified':False,'model':str(model),'updated_at':time.time()})
 summary()
 for i,item in enumerate(inventory):
  if item.get('status')=='failed_probe':continue
  sid=hashlib.sha256(item['source'].encode()).hexdigest()[:16];dest=out/sid;dest.mkdir(exist_ok=True);report=dest/'analysis.json'
  if report.exists():
   cached=json.loads(report.read_text())
   if cached.get('fingerprint')==item['fingerprint'] and cached.get('status') in ['transcribed','speech_uncertain','no_speech_detected','no_audio']:
    item.update(status=cached['status'],report=str(report));summary();continue
  pcm=dest/'decode.f32'
  try:
   if not any(s['codec_type']=='audio' for s in item['streams']):
    item['status']='no_audio';save(report,item);continue
   subprocess.run(['ffmpeg','-nostdin','-v','error','-i',item['source'],'-map','0:a:0','-vn','-ac','1','-ar','16000','-f','f32le','-y',str(pcm)],check=True,capture_output=True,timeout=max(120,item['duration']*3))
   x=np.memmap(pcm,dtype=np.float32,mode='r');duration=len(x)/16000
   intervals=[]
   for start in range(0,len(x),16000*300):
    for s in get_speech_timestamps(torch.from_numpy(np.array(x[start:start+16000*300])),vad,sampling_rate=16000,threshold=.5,min_speech_duration_ms=250,speech_pad_ms=120):intervals.append(((start+s['start'])/16000,(start+s['end'])/16000))
   peak=float(np.max(np.abs(x))) if len(x) else 0;rms=float(np.sqrt(np.mean(np.square(x,dtype=np.float64)))) if len(x) else 0
   data={**item,'audio_duration':duration,'metrics':{'peak_dbfs':20*math.log10(max(peak,1e-12)),'rms_dbfs':20*math.log10(max(rms,1e-12)),'clipping_fraction':float(np.mean(np.abs(x)>=.999)),'speech_seconds':sum(b-a for a,b in intervals),'dc_offset':float(np.mean(x))},'speech_intervals':intervals,'segments':[],'uncertain':[],'reviewed':False,'listened':False,'speaker_identity':'user-supplied library; individual clips not verified','status':'no_speech_detected'}
   windows=[];lo=hi=None
   for start,end in intervals:
    if lo is not None and start-hi<=1 and end-lo<=28:hi=end
    else:
     if lo is not None:windows.append((max(0,lo-.2),min(duration,hi+.2)))
     lo,hi=start,end
    while hi-lo>28:windows.append((max(0,lo-.2),lo+25));lo+=25
   if lo is not None:windows.append((max(0,lo-.2),min(duration,hi+.2)))
   for start,end in windows:
    raw=mlx_whisper.transcribe(np.array(x[int(start*16000):int(end*16000)]),path_or_hf_repo=str(model),language='ar',word_timestamps=True,condition_on_previous_text=False,temperature=0.,no_speech_threshold=.6,hallucination_silence_threshold=2)
    for s in raw.get('segments',[]):
     t=s.get('text','').strip();sa=max(0,start+s['start']);sb=min(duration,start+s['end'])
     if not t or sb<=sa:continue
     seg={'start':round(sa,3),'end':round(sb,3),'text':t,'avg_logprob':s.get('avg_logprob'),'no_speech_prob':s.get('no_speech_prob'),'words':[],'needs_review':True}
     for w in s.get('words',[]):
      wa=max(sa,start+w['start']);wb=min(sb,start+w['end'])
      if wb>wa:seg['words'].append({'start':round(wa,3),'end':round(wb,3),'text':w['word'].strip(),'probability':w.get('probability')})
     bad=s.get('no_speech_prob',0)>.6 or s.get('avg_logprob',0)<-1 or s.get('compression_ratio',0)>2.4
     data['uncertain' if bad else 'segments'].append(seg)
   if intervals:data['status']='transcribed' if data['segments'] else 'speech_uncertain'
   save(report,data);item.update(status=data['status'],report=str(report));del x
  except Exception as e:item.update(status='failed',error=str(e));save(report,item)
  finally:
   if pcm.exists():pcm.unlink()
   summary()
  print(f"{i+1}/{len(inventory)} {Path(item['source']).name} {item.get('status')}",flush=True)
 save(out/'inventory.json',inventory);summary()
if __name__=='__main__':main()
