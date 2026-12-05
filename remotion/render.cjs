// Local Remotion render runner. Fixed entry point; no user code is evaluated.
const crypto=require('crypto'),fs=require('fs'),path=require('path');
const {bundle}=require('@remotion/bundler');
const {renderMedia,selectComposition}=require('@remotion/renderer');
const {concurrency,encoding}=require('./performance.cjs');
const {spawnSync}=require('child_process');

const BUNDLE_INPUTS=['remotion/index.jsx','motion.js','layers.js','bank_motion.js','motion.css','package.json'];
function bundleKey(root){
 const hash=crypto.createHash('sha256');
 for(const rel of BUNDLE_INPUTS){
  const file=path.join(root,rel);
  hash.update(rel+'\0');
  if(fs.existsSync(file))hash.update(fs.readFileSync(file));
 }
 return hash.digest('hex').slice(0,20);
}
function listPublicFiles(publicDir,rel=''){
 if(!fs.existsSync(publicDir))return [];
 const out=[],dir=rel?path.join(publicDir,rel):publicDir;
 for(const ent of fs.readdirSync(dir,{withFileTypes:true})){
  const next=rel?rel+'/'+ent.name:ent.name;
  if(ent.isDirectory())out.push(...listPublicFiles(publicDir,next));
  else if(ent.isFile()){
   const st=fs.statSync(path.join(publicDir,next));
   out.push({name:next,lastModified:Math.round(st.mtimeMs),sizeInBytes:st.size,src:'./public/'+next});
  }
 }
 return out;
}
function materializeServeDir(cacheDir,serveDir,publicDir){
 fs.rmSync(serveDir,{recursive:true,force:true});
 fs.mkdirSync(serveDir,{recursive:true});
 for(const ent of fs.readdirSync(cacheDir,{withFileTypes:true})){
  if(ent.name==='public'||ent.name==='index.html')continue;
  const src=path.join(cacheDir,ent.name),dst=path.join(serveDir,ent.name);
  if(ent.isFile()){try{fs.linkSync(src,dst);}catch{fs.copyFileSync(src,dst);}}
  else if(ent.isDirectory()){fs.cpSync(src,dst,{recursive:true});}
 }
 if(fs.existsSync(publicDir))fs.symlinkSync(publicDir,path.join(serveDir,'public'));
 const template=fs.readFileSync(path.join(cacheDir,'index.html'),'utf8');
 const marker=/<script>window\.remotion_staticFiles\s*=\s*[\s\S]*?<\/script>/;
 if(!marker.test(template))return null;
 const files=listPublicFiles(publicDir);
 const replacement=`<script>window.remotion_staticFiles = ${JSON.stringify(files)}.map((file) => ({...file, src: new URL(file.src, window.location.href).pathname}))</script>`;
 fs.writeFileSync(path.join(serveDir,'index.html'),template.replace(marker,()=>replacement));
 return serveDir;
}
function pruneBundleCache(cacheRoot,keepName,limit=3){
 try{
  const dirs=fs.readdirSync(cacheRoot,{withFileTypes:true})
   .filter(e=>e.isDirectory()&&!e.name.startsWith('.tmp-')&&e.name!==keepName)
   .map(e=>({name:e.name,mtime:fs.statSync(path.join(cacheRoot,e.name)).mtimeMs}))
   .sort((a,b)=>a.mtime-b.mtime);
  for(const old of dirs.slice(0,Math.max(0,dirs.length-(limit-1)))){
   fs.rmSync(path.join(cacheRoot,old.name),{recursive:true,force:true});
  }
 }catch{}
}

(async()=>{
 const folder=path.resolve(process.argv[2]),root=path.resolve(__dirname,'..');
 const props=JSON.parse(fs.readFileSync(path.join(folder,'props.json'),'utf8'));
 const workers=concurrency(props.width,props.height);
 const report=data=>console.log('SADEQ_RENDER '+JSON.stringify(data));
 const ffmpeg=path.join(root,'node_modules','@remotion','compositor-darwin-'+process.arch,'ffmpeg');
 const native=process.platform==='darwin'&&process.env.SADEQ_RENDER_HARDWARE!=='0'&&fs.existsSync(ffmpeg)&&
  spawnSync(ffmpeg,['-v','error','-i',path.join(folder,'public',props.clips[0].src),'-frames:v','1','-an','-c:v','h264_videotoolbox','-f','null','-'],{
   timeout:10000,env:{...process.env,DYLD_LIBRARY_PATH:path.dirname(ffmpeg)}
  }).status===0;
 report({phase:'bundle',concurrency:workers,encoding_mode:native?'videotoolbox':'software'});
 const publicDir=path.join(folder,'public');
 const cacheRoot=path.resolve(process.env.SADEQ_REMOTION_BUNDLE_CACHE||path.join(folder,'..','..','..','.render-cache','remotion-bundle'));
 const key=bundleKey(root),cacheDir=path.join(cacheRoot,key),serveDir=path.join(folder,'bundle');
 const bundleStarted=Date.now();
 let bundleCacheHit=false,serveUrl=null;
 if(fs.existsSync(path.join(cacheDir,'bundle.js'))&&fs.existsSync(path.join(cacheDir,'index.html'))){
  serveUrl=materializeServeDir(cacheDir,serveDir,publicDir);
  if(serveUrl){bundleCacheHit=true;try{const now=new Date();fs.utimesSync(cacheDir,now,now);}catch{}}
 }
 if(!serveUrl){
  fs.mkdirSync(cacheRoot,{recursive:true});
  const tmpDir=path.join(cacheRoot,`.tmp-${process.pid}-${Date.now()}-${Math.random().toString(16).slice(2,8)}`);
  try{
   await bundle({entryPoint:path.join(__dirname,'index.jsx'),rootDir:root,
    publicDir,outDir:tmpDir,enableCaching:true,
    symlinkPublicDir:true,askAIEnabled:false,keyboardShortcutsEnabled:false});
   fs.rmSync(path.join(tmpDir,'public'),{recursive:true,force:true});
   try{fs.renameSync(tmpDir,cacheDir);}
   catch{
    if(fs.existsSync(path.join(cacheDir,'bundle.js')))fs.rmSync(tmpDir,{recursive:true,force:true});
    else{fs.rmSync(cacheDir,{recursive:true,force:true});fs.renameSync(tmpDir,cacheDir);}
   }
   pruneBundleCache(cacheRoot,key,3);
   serveUrl=materializeServeDir(cacheDir,serveDir,publicDir);
  }finally{fs.rmSync(tmpDir,{recursive:true,force:true});}
  if(!serveUrl){
   serveUrl=await bundle({entryPoint:path.join(__dirname,'index.jsx'),rootDir:root,
    publicDir,outDir:serveDir,enableCaching:true,
    symlinkPublicDir:true,askAIEnabled:false,keyboardShortcutsEnabled:false});
  }
 }
 const bundleSeconds=(Date.now()-bundleStarted)/1000;
 const chrome=process.env.SADEQ_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
 const browserExecutable=fs.existsSync(chrome)?chrome:undefined;
 const composition=await selectComposition({serveUrl,id:'SadeqTimeline',inputProps:props,browserExecutable});
 let last=0;
 const renderStarted=Date.now();let framesDone=null;
 const render=quality=>renderMedia({composition,serveUrl,inputProps:props,codec:'h264',
  outputLocation:path.join(folder,'video.mp4'),browserExecutable,concurrency:workers,
  pixelFormat:'yuv420p',...quality,muted:true,logLevel:'warn',
  onProgress:({progress,renderedFrames,encodedFrames})=>{
   const now=Date.now();if(now-last<500&&progress<1)return;last=now;
   if(progress===1&&framesDone===null)framesDone=Date.now();
   report({phase:renderedFrames<props.durationInFrames?'frames':'encode',progress:Math.round(progress*1000)/10,
    rendered_frames:renderedFrames,encoded_frames:encodedFrames,total_frames:props.durationInFrames});
  }});
 try{await render(encoding(props.width,props.height,props.fps,native));}
 catch(error){
  if(!native||!/(videotoolbox|hardware|encoder|ffmpeg)/i.test(error.message))throw error;
  console.warn('Native encoder unavailable; retrying with software H.264.',error.message);
  report({phase:'frames',progress:0,encoding_mode:'software'});
  await render(encoding(props.width,props.height,props.fps,false));
 }
 fs.writeFileSync(path.join(folder,'runner-timing.json'),JSON.stringify({bundleSeconds,bundleCacheHit,renderSeconds:(Date.now()-renderStarted)/1000,postFramesSeconds:framesDone===null?null:(Date.now()-framesDone)/1000}));
 // Dedicated one-shot process: renderMedia has finalized the MP4. Let its
 // asynchronous cleanup run, then release lingering bundler/network timers.
 await new Promise(resolve=>setTimeout(resolve,250));
 process.exit(0);
})().catch(e=>{console.error(e);process.exit(1);});
