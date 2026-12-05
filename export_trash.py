"""Retire exact user-selected export versions to the Mac's recoverable Trash."""
from pathlib import Path
import copy,shutil,time,json,re

def retire(p,data,versions):
 if not isinstance(versions,list) or not versions or len(set(versions))!=len(versions) or any(not isinstance(v,str) or not re.fullmatch('[A-Za-z0-9_-]{1,80}',v) for v in versions):raise ValueError('حدد نسخ تصدير موجودة')
 wanted=set(versions);rows=[e for e in p.get('exports',[]) if e['version'] in wanted]
 if {e['version'] for e in rows}!=wanted:raise ValueError('قائمة التصدير تغيّرت؛ حدّثها')
 root=(data/p['id']/'exports').resolve();files=[]
 for e in rows:
  file=Path(e['path'])
  if file.name!='final.mp4' or not file.resolve().is_relative_to(root):raise ValueError('مسار غير صالح')
  if file.is_file():files.append((file,e['version']+'-final.mp4'))
 trash=Path.home()/'.Trash'/('Sadeq_Rejected_Exports_'+str(time.time_ns()));trash.mkdir(parents=True);moved=[]
 try:
  (trash/'export-records.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
  for file,name in files:
   dest=trash/name;shutil.move(str(file),str(dest));moved.append(dict(original=str(file),trash=str(dest)))
 except BaseException:
  for record in reversed(moved):shutil.move(record['trash'],record['original'])
  raise
 p['exports']=[e for e in p.get('exports',[]) if e['version'] not in wanted]
 return dict(retired=len(rows),moved=moved,trash=str(trash))
