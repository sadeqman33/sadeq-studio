"""Launch this local copy while reusing the existing private project registry."""
from pathlib import Path
import argparse,json,os,subprocess,sys,urllib.request
ROOT=Path(__file__).resolve().parent

def _load_runtime_config(config_path=None):
    config=Path(config_path) if config_path is not None else (Path.home()/'.config/sadeq-studio/runtime.json')
    if not config.is_file():
        return {}
    try:
        raw=json.loads(config.read_text(encoding='utf-8'))
        return raw if isinstance(raw,dict) else {}
    except (OSError,ValueError,TypeError):
        return {}

def resolve_data_dir(env=None,config_path=None,root=None):
    cur_env=os.environ if env is None else env
    base_root=ROOT if root is None else Path(root)
    if cur_env.get('SADEQ_DATA_DIR'):
        return Path(cur_env['SADEQ_DATA_DIR']).expanduser()
    cfg=_load_runtime_config(config_path)
    cfg_data=cfg.get('data_dir')
    if isinstance(cfg_data,str) and cfg_data.strip():
        return Path(cfg_data.strip()).expanduser()
    cfg_root=cfg.get('runtime_root')
    if isinstance(cfg_root,str) and cfg_root.strip():
        original=Path(cfg_root.strip()).expanduser()
        if (original/'data').is_dir():
            return original/'data'
    return base_root/'data'

def settings(env=None,config_path=None,root=None):
    out_env=os.environ.copy() if env is None else dict(env)
    base_root=ROOT if root is None else Path(root)
    cfg=_load_runtime_config(config_path)
    cfg_root=cfg.get('runtime_root')
    original=Path(cfg_root.strip()).expanduser() if isinstance(cfg_root,str) and cfg_root.strip() else None
    if not out_env.get('SADEQ_DATA_DIR'):
        out_env['SADEQ_DATA_DIR']=str(resolve_data_dir(env=out_env,config_path=config_path,root=base_root))
    for key,relative in [('SADEQ_ASR_PYTHON','.venv-asr/bin/python'),('SADEQ_CUTOUT_PYTHON','.venv-cutout/bin/python'),('SADEQ_CUTOUT_MODEL','models/selfie_segmenter.tflite')]:
        if out_env.get(key):continue
        for base in [base_root,original]:
            if base and (base/relative).exists():out_env[key]=str(base/relative);break
    return out_env

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');args=ap.parse_args();env=settings()
    if args.check:
        print(json.dumps({'app':'Sadeq Studio','root':str(ROOT),'data_dir':env['SADEQ_DATA_DIR'],'data_exists':Path(env['SADEQ_DATA_DIR']).is_dir(),'asr':Path(env.get('SADEQ_ASR_PYTHON','/missing')).exists(),'cutout':Path(env.get('SADEQ_CUTOUT_PYTHON','/missing')).exists(),'node_modules':(ROOT/'node_modules').is_dir()},ensure_ascii=False,indent=2));return
    url='http://127.0.0.1:8794/'
    running=False
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'api/health',timeout=3) as response:
            running=bool(json.load(response).get('studio_version'))
    except (OSError,ValueError):pass
    if running:
        if not env.get('SADEQ_NO_BROWSER'):subprocess.run(['open',url],check=False)
        return
    print('Sadeq Studio · http://127.0.0.1:8794/',flush=True)
    process=subprocess.Popen([sys.executable,str(ROOT/'server.py'),'--port','8794'],cwd=ROOT,env=env)
    try:
        if not env.get('SADEQ_NO_BROWSER'):subprocess.run(['open',url],check=False)
        raise SystemExit(process.wait())
    except KeyboardInterrupt:
        process.terminate();process.wait()

if __name__=='__main__':main()
