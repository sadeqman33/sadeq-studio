/* Pure overlay interval operations. Timing estimates never claim ASR alignment. */
(function(root){
 function split(layer,time,id){if(!(time>layer.start&&time<layer.end))throw Error('حط المؤشر داخل مدة الطبقة');return [{...layer,end:time},{...layer,id,start:time}].map(l=>{if(!l.karaoke)return l;const words=l.karaoke.filter(w=>w.start<l.end&&w.end>l.start).map(w=>({...w,start:Math.max(w.start,l.start),end:Math.min(w.end,l.end)}));if(words.length)return {...l,text:words.map(w=>w.text).join(' '),karaoke:words};const copy={...l};delete copy.karaoke;delete copy.highlightColor;return copy;});}
 function words(layer,ids){
  const words=(layer.text||'').trim().split(/\s+/u).filter(Boolean);if(words.length<2)throw Error('اكتب جملة بيها كلمتين على الأقل');
  const total=words.reduce((n,w)=>n+Array.from(w).length,0);let at=layer.start;
  return words.map((text,i)=>{const end=i===words.length-1?layer.end:at+(layer.end-layer.start)*Array.from(text).length/total;const l={...layer,id:ids[i],text,name:text,start:at,end};delete l.karaoke;delete l.highlightColor;at=end;return l});
 }
 const api={split,words};if(typeof module!=='undefined')module.exports=api;else root.TimelineTools=api;
})(typeof window!=='undefined'?window:globalThis);
