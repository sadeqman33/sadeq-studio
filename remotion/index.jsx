// Original Sadeq composition: structured clips and plain text, never agent JSX.
import React,{useEffect,useState} from 'react';
import {AbsoluteFill,Composition,Sequence,cancelRender,continueRender,delayRender,getInputProps,registerRoot,staticFile,useCurrentFrame,useVideoConfig} from 'remotion';
import {Video} from '@remotion/media';
import motion from '../motion.js';
import layerStyles from '../layers.js';
import bank from '../bank_motion.js';
import {Img} from 'remotion';
import '../motion.css';

const lum=c=>{const n=parseInt(c.slice(1),16);return .2126*(n>>16)+.7152*((n>>8)&255)+.0722*(n&255);};

const Caption=({clip,project,index})=>{
 const frame=useCurrentFrame(),{fps,width,height}=useVideoConfig();
 const scale=Math.min(width,height)/1080;
 const style={setProperty(key,value){this[key]=value;}};
 motion.apply({style,dataset:{}},clip,project,frame/fps,clip.frames/fps);
 delete style.setProperty;
 const academy=project.typography?.style==='academy';
 const colors=(project.profile.colors||[]).filter(c=>/^#[a-f0-9]{6}$/i.test(c));
 const dark=colors.length?colors.reduce((a,b)=>lum(b)<lum(a)?b:a):'#2B0710';
 const brightest=colors.length?colors.reduce((a,b)=>lum(b)>lum(a)?b:a):'#ffffff';
 const light=lum(brightest)>140?brightest:'#ffffff';
 const hook=academy&&index===0;
 if(academy){style.color='#fff';style['--brand-dark']=dark;}
 const lines=hook?(clip.text||'').split('\n'):null;
 return <div className={'caption '+(hook?'academy-hook':'')} data-motion={motion.mode(clip,project)} style={{position:'absolute',left:academy?'8%':'7%',right:'12%',fontFamily:'Brand',fontSize:(academy?(hook?88:68):78)*scale,fontWeight:academy?(hook?850:750):400,lineHeight:academy?(hook?1.4:1.35):1.45,textAlign:'center',direction:'rtl',whiteSpace:'pre-wrap',overflowWrap:'anywhere',textShadow:academy?'0 3px 12px #000,0 0 5px #000':'0 2px 8px #000,0 0 3px #000',...style}}>
  {hook?<>
   <small className="academy-tag" style={{display:'table',margin:`0 auto ${16*scale}px`,padding:`${4*scale}px ${18*scale}px`,background:dark,color:'#fff',border:'1px solid #ffffff60',borderRadius:`${8*scale}px`,fontSize:`${26*scale}px`,fontWeight:600,textShadow:'none'}}>الأكاديمية · AI</small>
   {lines[0]}
   {lines.length>1?<><br/><span className="hook-accent" style={{display:'inline-block',background:dark,padding:`0 ${18*scale}px ${10*scale}px`,borderRadius:`${12*scale}px`,borderBottom:`${5*scale}px solid ${light}`,textShadow:'none'}}>{lines.slice(1).join(' ')}</span></>:null}
  </>:clip.text}
  {academy&&!hook?<span className="academy-bar" style={{display:'block',width:`${84*scale}px`,height:`${8*scale}px`,borderRadius:`${4*scale}px`,background:dark,boxShadow:'0 0 0 1px #ffffff80',margin:`${12*scale}px auto 0`}}/>:null}
 </div>;
};

const Layer=({layer,index,offset})=>{const frame=useCurrentFrame()+offset,{fps,width,height}=useVideoConfig();return <div style={{...layerStyles.style(layer,frame/fps,width,height),zIndex:10+index}}>{layer.type==='text'?(bank.runs(layer,frame/fps)?.map((r,i)=><span key={i} style={r.style}>{r.text}</span>)??layer.text):<Img src={staticFile(layer.src)} style={{width:'100%',display:'block'}}/>}</div>;};

const Timeline=(project)=>{
 const [handle]=useState(()=>delayRender('Loading local Arabic font'));
 useEffect(()=>{
  let mounted=true;
  const brandDesc=project.typography?.font==='Alexandria'||project.typography?.style==='academy'?{weight:'100 900'}:undefined;
  const font=new FontFace('Brand',`url(${staticFile('brand.ttf')})`,brandDesc);
  const fonts=[font,...[...new Set((project.layers||[]).filter(l=>l.type==='text').map(l=>l.font))].map(name=>new FontFace(name==='Alexandria'?'LayerAlexandria':'LayerHacen',`url(${staticFile(name==='Alexandria'?'layer-alexandria.ttf':'layer-hacen.ttf')})`,name==='Alexandria'?{weight:'100 900'}:undefined))];
  Promise.all(fonts.map(f=>f.load())).then(loaded=>{loaded.forEach(f=>document.fonts.add(f));if(mounted)continueRender(handle);}).catch(cancelRender);
  return ()=>{mounted=false;};
 },[handle]);
 return <AbsoluteFill style={{backgroundColor:'#000'}}>{project.clips.map((clip,i)=><Sequence key={i} from={clip.from} durationInFrames={clip.frames}>
  <AbsoluteFill><Video src={staticFile(clip.src)} muted objectFit="contain" style={{width:'100%',height:'100%'}}/></AbsoluteFill>
  {clip.text?<Caption clip={clip} project={project} index={i}/>:null}
 </Sequence>)}{(project.layers||[]).map((l,i)=>{
  // Mount only active layers. Preserve absolute timing for motion/exit states.
  const from=Math.floor(l.start*project.fps),end=Math.ceil(l.end*project.fps);
  return <Sequence key={l.id} from={from} durationInFrames={Math.max(1,end-from)} layout="none"><Layer layer={l} index={i} offset={from}/></Sequence>;
 })}</AbsoluteFill>;
};

const Root=()=>{
 const p=getInputProps();
 return <Composition id="SadeqTimeline" component={Timeline} width={p.width||1080} height={p.height||1920} fps={p.fps||30} durationInFrames={p.durationInFrames||30} defaultProps={p}/>;
};
registerRoot(Root);
