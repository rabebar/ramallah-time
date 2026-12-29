/* قراءة الرقم المطبوع: نقص الجزء المحدد، نكبّره ونوضحه، ثم نقرأ الأرقام فقط. كل ذلك على الهاتف نفسه. */
const OCR=(()=>{
  const BASE=new URL('static/ocr/',document.baseURI.replace(/[^/]*([?#].*)?$/,'')).href;
  let engine=null,busy=Promise.resolve(),places=2;
  const wait=(p,s)=>Promise.race([p,new Promise((_,no)=>setTimeout(()=>no(Error('timeout')),s*1000))]);
  function start(){
    return engine||(engine=(async()=>{
      if(!self.Tesseract)await new Promise((ok,no)=>{const e=document.createElement('script');e.src=BASE+'tesseract.min.js';e.onload=ok;e.onerror=()=>no(Error('script'));document.head.append(e)});
      const w=await Tesseract.createWorker('eng',1,{workerPath:BASE+'worker.min.js',corePath:BASE.slice(0,-1),langPath:BASE.slice(0,-1),workerBlobURL:false,errorHandler:()=>{}});
      await w.setParameters({tessedit_char_whitelist:'0123456789.,',tessedit_pageseg_mode:'7'});
      return w;
    })().catch(e=>{engine=null;throw e}));
  }
  /* نقص الجزء، نوحّد الإضاءة، ونفصل الأشكال السوداء. حافة الورقة وبقايا الأسطر المجاورة تُحذف،
     والرقم المقطوع عند طرف المربع يُعلَّم حتى لا يُحفظ ناقصاً. */
  function cut(im,b,level=.8){
    const W=im.naturalWidth||im.videoWidth||im.width,H=im.naturalHeight||im.videoHeight||im.height;
    const x0=Math.max(0,b.x*W),y0=Math.max(0,b.y*H),sw=Math.max(8,Math.min(W,(b.x+b.w)*W)-x0),sh=Math.max(8,Math.min(H,(b.y+b.h)*H)-y0),k=Math.min(4,Math.max(.2,120/sh));
    const w=Math.max(8,Math.round(sw*k)),h=Math.max(8,Math.round(sh*k)),c=document.createElement('canvas');c.width=w;c.height=h;
    const g=c.getContext('2d',{willReadFrequently:true});g.fillStyle='#fff';g.fillRect(0,0,w,h);g.drawImage(im,x0,y0,sw,sh,0,0,w,h);
    const raw=c.toDataURL('image/jpeg',.8),d=g.getImageData(0,0,w,h).data,v=new Float32Array(w*h),I=new Float64Array((w+1)*(h+1));
    for(let i=0;i<v.length;i++)v[i]=(d[i*4]*3+d[i*4+1]*6+d[i*4+2])/10;
    for(let y=0;y<h;y++){let s=0;for(let x=0;x<w;x++){s+=v[y*w+x];I[(y+1)*(w+1)+x+1]=I[y*(w+1)+x+1]+s}}
    const R=Math.round(h*.42),n=new Float32Array(w*h),ink=new Uint8Array(w*h);
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){const l=Math.max(0,x-R),r=Math.min(w,x+R+1),t=Math.max(0,y-R),q=Math.min(h,y+R+1),m=(I[q*(w+1)+r]-I[t*(w+1)+r]-I[q*(w+1)+l]+I[t*(w+1)+l])/((r-l)*(q-t)),i=y*w+x;
      n[i]=v[i]/Math.max(12,m);ink[i]=n[i]<level?1:0}
    const parts=[],lab=new Int32Array(w*h),st=[];
    for(let i=0;i<ink.length;i++)if(ink[i]&&!lab[i]){
      const id=parts.length+1,o={id,x0:w,x1:0,y0:h,y1:0,n:0};st.push(i);lab[i]=id;
      while(st.length){const j=st.pop(),x=j%w,y=(j-x)/w;o.n++;if(x<o.x0)o.x0=x;if(x>o.x1)o.x1=x;if(y<o.y0)o.y0=y;if(y>o.y1)o.y1=y;
        for(let a=-1;a<2;a++)for(let e=-1;e<2;e++){const X=x+a,Y=y+e;if(X>=0&&Y>=0&&X<w&&Y<h){const z=Y*w+X;if(ink[z]&&!lab[z]){lab[z]=id;st.push(z)}}}}
      o.h=o.y1-o.y0+1;o.w=o.x1-o.x0+1;parts.push(o);
    }
    return{raw,w,h,n,lab,parts};
  }
  /* الرقم الأقرب إلى وسط المربع: أشكال متجاورة على سطر واحد */
  function pick(m,all){
    const {w,h}=m,big=m.parts.filter(o=>o.h>=h*.14&&o.n>12&&o.w<o.h*3),edge=o=>o.y0<=1||o.y1>=h-2;
    const body=big.filter(o=>!(edge(o)&&(o.h>=h*.93||o.h<h*.38)));
    if(!body.length)return null;
    const far=o=>Math.hypot(((o.x0+o.x1)/2-w/2)*(all?0:1),((o.y0+o.y1)/2-h/2)*2.2),seed=[...body].sort((a,b)=>far(a)-far(b))[0],row=[seed];
    const mates=body.filter(o=>o!==seed&&o.h>seed.h*.6&&o.h<seed.h*1.6&&Math.min(o.y1,seed.y1+0)-Math.max(o.y0,seed.y0)>-seed.h*.35);
    for(let more=true;more;){more=false;for(const o of mates)if(!row.includes(o)){
      const near=row.find(r=>Math.max(o.x0,r.x0)-Math.min(o.x1,r.x1)<seed.h*1.5&&Math.min(o.y1,r.y1)-Math.max(o.y0,r.y0)>Math.min(o.h,r.h)*.55);
      if(near){row.push(o);more=true}}}
    row.sort((a,b)=>a.x0-b.x0);
    const L=row[0].x0,Rr=row[row.length-1].x1,T=Math.min(...row.map(o=>o.y0)),B=Math.max(...row.map(o=>o.y1)),hh=seed.h;
    const keep=new Set(row.map(o=>o.id));
    for(const o of m.parts)if(o.h<hh*.5&&o.n>=4&&o.x0>=L-hh*.4&&o.x1<=Rr+hh*.4&&o.y1>T&&o.y0<B+hh*.3)keep.add(o.id); // النقطة والفاصلة
    const clipped=row.some(o=>o.x0<=1||o.x1>=w-2||edge(o))||m.parts.some(o=>!keep.has(o.id)&&(o.x0<=1||o.x1>=w-2)&&!edge(o)&&o.h>hh*.5&&(L-o.x1<hh*.5&&L>o.x1||o.x0-Rr<hh*.5&&o.x0>Rr));
    const P=18,k=Math.min(3,Math.max(.4,52/hh)),c0=document.createElement('canvas'),cw=Rr-L+1+2,ch=B-T+1+Math.round(hh*.3);c0.width=cw;c0.height=ch;
    const g0=c0.getContext('2d'),D=g0.createImageData(cw,ch);
    for(let y=0;y<ch;y++)for(let x=0;x<cw;x++){const X=x+L-1,Y=y+T;let t=255;
      if(X>=0&&X<w&&Y<h){const i=Y*w+X;let on=keep.has(m.lab[i]);if(!on&&!m.lab[i])for(const e of[-1,1,-w,w])if(keep.has(m.lab[i+e])){on=true;break}if(on)t=Math.max(0,Math.min(255,(m.n[i]-.45)/.45*255))}
      const j=(y*cw+x)*4;D.data[j]=D.data[j+1]=D.data[j+2]=t;D.data[j+3]=255}
    g0.putImageData(D,0,0);
    const c=document.createElement('canvas');c.width=cw*k+2*P;c.height=ch*k+2*P;const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.imageSmoothingQuality='high';g.drawImage(c0,P,P,cw*k,ch*k);
    return{c,count:row.length,clipped};
  }
  function parse(data,p){
    const all=(data.words||[]).map(x=>x.text).join(''),t=all.replace(/^[.,]+|[.,]+$/g,'').replace(/,(?=\d{3}(\D|$))/g,'').replace(',','.');
    const v=(t.match(/\./g)||[]).length>1?0:Math.round((parseFloat(t)||0)*1000)/1000,digits=t.replace(/\D/g,'').length;
    let c=v?Math.min(...data.words.map(x=>x.confidence)):0;
    if(digits!==p.count)c=Math.min(c,55); // عدد الأرقام المقروءة يخالف عدد الأشكال: قراءة مشكوك فيها
    if(p.clipped)c=Math.min(c,35);
    if(/\.\d$|\.\d{4,}$/.test(t)||places<3&&/\.\d{3}$/.test(t))c=Math.min(c,60);
    if(places>2&&/,\d{3}$/.test(all))c=Math.min(c,55); // 12,750 بالدينار: فاصلة آلاف أم كسر؟
    return{t,v:v<1e6?v:0,c};
  }
  function read(im,b,near){
    const job=async()=>{
      const w=await start(),cx=b.x+b.w/2,cy=b.y+b.h/2;let best=null;
      // near: ضغطة إصبع. إن خرج الرقم مقطوعاً نوسّع المربع، وإن ازدحم نضيّقه
      for(const f of near?[1,1.7,.7]:[1]){
        const z={w:Math.min(1,b.w*f),h:Math.min(1,b.h*(near&&f<1?.85:near&&f>1?1.25:1))};z.x=cx-z.w/2;z.y=cy-z.h/2;
        const m=cut(im,z),p=pick(m,!near),o=p?parse((await w.recognize(p.c)).data,p):{t:'',v:0,c:0};
        if(o.v>0&&o.c>55){ // قراءة ثانية بمقاس ووضوح مختلفين: إن اختلفت القراءتان لا نثق بأي منهما
          const y={w:Math.min(1,z.w*1.12),h:Math.min(1,z.h*1.18)};y.x=cx-y.w/2;y.y=cy-y.h/2;
          const p2=pick(cut(im,y,.7),!near),o2=p2?parse((await w.recognize(p2.c)).data,p2):{v:0};
          if(o2.v!==o.v)o.c=50;
        }
        if(!best||o.v>0&&o.c>best.c)best={...o,raw:m.raw,box:z};
        if(best.c>85)break;
      }
      return best;
    };
    const mine=busy.catch(()=>{}).then(()=>wait(job(),60));busy=mine;return mine;
  }
  return{read,start,get ready(){return !!engine},set places(n){places=n}};
})();
