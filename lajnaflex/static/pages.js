document.addEventListener('change',e=>{const ids=e.target.dataset.eye;if(ids)for(const i of ids.split(' '))document.getElementById(i).type=e.target.checked?'text':'password'});
document.addEventListener('submit',e=>{if(e.target.dataset.sent)e.preventDefault();e.target.dataset.sent='1'});
addEventListener('pageshow',()=>document.querySelectorAll('form[data-sent]').forEach(f=>delete f.dataset.sent));
