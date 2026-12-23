(()=>{
  const root=document.getElementById('labels');if(!root)return;
  const $=id=>document.getElementById(id),count=$('lb-count'),grid=$('lb-grid'),print=$('lb-print'),max=Number(root.dataset.max);
  let start=LABELS.start,file=null,turn=0,timer;
  const kind=()=>root.querySelector('[name=kind]:checked').value,sheet=()=>LABELS.sheets[$('lb-sheet').value];
  const total=()=>Math.max(1,Math.min(max,Math.round(Number(count.value)||1)));
  const options=()=>new URLSearchParams({kind:kind(),sheet:$('lb-sheet').value,width:$('lb-width').value,height:$('lb-height').value,start,count:total()});
  const phone=/iPhone|iPad|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)?'iphone':/Android/.test(navigator.userAgent)?'android':'';
  const stickers=n=>n===1?'ستيكر واحد':n===2?'ستيكرين':`${n} ${n<=10?'ستيكرات':'ستيكر'}`;
  function guide(device){root.querySelectorAll('[data-guide]').forEach(list=>list.hidden=list.dataset.guide!==device);
    root.querySelectorAll('[data-device]').forEach(button=>button.classList.toggle('on',button.dataset.device===device))}
  function draw(){
    const a4=kind()==='a4',n=total(),s=sheet(),cells=s.cols*s.rows;start=Math.min(start,cells);
    root.querySelectorAll('[data-for]').forEach(part=>part.hidden=part.dataset.for!==kind());
    if(a4){
      grid.style.gridTemplateColumns=`repeat(${s.cols},1fr)`;grid.style.aspectRatio='210/297';
      grid.replaceChildren(...Array.from({length:cells},(_,i)=>{const cell=document.createElement('button');cell.type='button';cell.setAttribute('aria-label',`ستيكر ${i+1}`);
        cell.className=i<start-1?'used':i<start-1+n?'now':'';cell.onclick=()=>{start=i+1;refresh()};return cell}));
    }
    const pages=Math.ceil((start-1+n)/cells);
    $('lb-summary').textContent=a4?`رح يطلع ${stickers(n)} على ${pages===1?'ورقة وحدة':pages===2?'ورقتين':pages+' ورقات'}، من عند الستيكر رقم ${start}.`:`رح يطلع ${stickers(n)} ورا بعض، مقاس الواحد ${$('lb-width').value} × ${$('lb-height').value} ملم.`;
    print.textContent=`اطبع ${stickers(n)}`;
  }
  async function load(){
    const mine=++turn,query=options();
    try{
      const [look,pdf]=await Promise.all([fetch(`${root.dataset.preview}?${query}`).then(r=>r.json()),fetch(`${root.dataset.file}?${query}`).then(r=>{if(!r.ok||r.redirected)throw 0;return r.blob()})]);
      if(mine!==turn)return;
      const box=$('lb-sticker');box.style.aspectRatio=`${look.width}/${look.height}`;
      box.replaceChildren(...look.lines.map(line=>{const row=document.createElement('span');row.textContent=line;row.style.fontSize=`${look.font/look.width*100}cqw`;return row}));
      $('lb-size').textContent=`الحجم الحقيقي: ${look.width} × ${look.height} ملم`;
      file=new File([pdf],'stickers.pdf',{type:'application/pdf'});
      $('lb-open').href=`${root.dataset.file}?${query}`;$('lb-open').hidden=false;print.disabled=false;
    }catch(e){if(mine===turn)$('lb-summary').textContent='ما قدرنا نجهّز الستيكرات. تأكد من الإنترنت وحدّث الصفحة.'}
  }
  function refresh(){file=null;print.disabled=true;$('lb-done').hidden=true;draw();clearTimeout(timer);timer=setTimeout(load,250)}
  const save=printed=>fetch(root.dataset.setup,{method:'POST',body:new URLSearchParams([...options(),['printed',printed?'1':'0']])}).then(r=>r.json());
  print.onclick=async()=>{
    if(!file)return;
    save(false).catch(()=>{});
    if(phone&&navigator.canShare&&navigator.canShare({files:[file]})){
      try{await navigator.share({files:[file]})}catch(e){if(e.name==='AbortError')return;window.open($('lb-open').href,'_blank')}
    }else if(phone){window.open($('lb-open').href,'_blank')}
    else{
      document.getElementById('lb-frame')?.remove();
      const frame=document.createElement('iframe');frame.id='lb-frame';frame.style.cssText='position:fixed;width:1px;height:1px;opacity:0;border:0;inset-inline-start:0;bottom:0';
      frame.onload=()=>{try{frame.contentWindow.focus();frame.contentWindow.print()}catch(e){window.open($('lb-open').href,'_blank')}};
      frame.src=URL.createObjectURL(file);document.body.append(frame);
    }
    $('lb-done').hidden=false;$('lb-done').scrollIntoView({block:'nearest',behavior:'smooth'});
  };
  root.querySelectorAll('[data-printed]').forEach(button=>button.onclick=async()=>{
    if(button.dataset.printed==='1'){try{start=(await save(true)).next}catch(e){}refresh();$('lb-summary').textContent='ممتاز. البرنامج حفظ اختياراتك'+(kind()==='a4'?'، والمرة الجاي بيبلّش من أول ستيكر فاضي.':'.')}
    else $('lb-done').hidden=true;
  });
  root.querySelectorAll('[data-step]').forEach(button=>button.onclick=()=>{count.value=Math.max(1,Math.min(max,total()+Number(button.dataset.step)));refresh()});
  root.querySelectorAll('[data-device]').forEach(button=>button.onclick=()=>guide(button.dataset.device));
  root.querySelectorAll('[name=kind],#lb-sheet').forEach(input=>input.addEventListener('change',refresh));
  [count,$('lb-width'),$('lb-height')].forEach(input=>input.addEventListener('input',refresh));
  $('lb-sheet').addEventListener('change',()=>{start=1;refresh()});
  $('lb-fresh').onclick=()=>{start=1;refresh()};
  guide(phone||'computer');draw();load();
})();
