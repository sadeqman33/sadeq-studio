"""Local acoustic comparison; cosine scores are NOT identity probabilities."""
import argparse,json,subprocess,sys
from pathlib import Path
import numpy as np,torch

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--reference',action='append',required=True);ap.add_argument('--candidate',action='append',required=True);ap.add_argument('--output',required=True);a=ap.parse_args()
 from resemblyzer import VoiceEncoder,preprocess_wav
 torch.set_num_threads(2);encoder=VoiceEncoder(device='cpu')
 def embed(p):
  raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',p,'-map','0:a:0','-vn','-ac','1','-ar','16000','-f','f32le','-'],timeout=120)
  wav=np.frombuffer(raw,dtype=np.float32).copy()
  if len(wav)<16000:raise ValueError('Need at least one second of audio')
  peak=max(float(np.max(np.abs(wav))),1.0);wav=wav/peak
  processed=preprocess_wav(wav,source_sr=16000)
  return encoder.embed_utterance(processed)
 refs=np.stack([embed(p) for p in a.reference]);centroid=refs.mean(axis=0);centroid/=np.linalg.norm(centroid)
 rows=[]
 for p in a.candidate:
  e=embed(p);scores=refs@e
  rows.append({'file':str(Path(p).resolve()),'cosine_to_reference_centroid':round(float(e@centroid),5),'cosine_per_reference':[round(float(v),5) for v in scores]})
 out={'engine':'Resemblyzer 0.1.4','references':a.reference,'reference_cross_similarity':np.round(refs@refs.T,5).tolist(),'results':rows,'limitations':['Not an identity probability or verification decision.','Model works best on English; Iraqi accent quality is not assessed.','Similarity cannot establish human-perceived naturalness or whether words were pronounced correctly.'],'listened_by_assistant':False}
 Path(a.output).write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
