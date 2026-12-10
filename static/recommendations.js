(()=>{
 const by=id=>document.getElementById(id), root=by('rec-widget'); if(!root)return;
 const form=by('rec-form'), results=by('rec-results'), status=by('rec-status'), combo=by('rec-combo');
 const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
 const currency=n=>'₹'+Number(n).toFixed(2);
 // Existing menu is the source of eligible items, including its inventory filter.
 const menu=()=>new Map([...document.querySelectorAll('#customer-food-grid .add-btn')].map(b=>[Number((b.getAttribute('onclick')||'').match(/addItem\(\s*(\d+)/)?.[1]),b]).filter(([id])=>Number.isInteger(id)&&id>0));
 let busy=false;
 async function refresh(){if(busy)return;busy=true;const submit=form.querySelector('button');submit.disabled=true;results.replaceChildren();combo.replaceChildren();combo.hidden=true;status.textContent='Finding your favourites…';try{
 const current=menu();if(typeof cart==='undefined')throw Error('Cart unavailable. Refresh this page.');
 const response=await fetch('/api/customer/recommendations',{method:'POST',headers:{'Content-Type':'application/json'},cache:'no-store',body:JSON.stringify({budget:by('rec-budget').value,mood:by('rec-mood').value,taste:by('rec-taste').value,diet:by('rec-diet').value,history:by('rec-history').checked,menu_ids:[...current.keys()],cart:cart.map(({id,quantity,option_ids})=>({id,quantity,option_ids:option_ids||[]}))})});
 const d=await response.json();if(!response.ok)throw Error(d.error||'Unable to load recommendations.');if(!d.enabled){root.hidden=true;return;}
 status.textContent=d.remaining<0?'Your bag already exceeds your budget.':`Remaining food budget: ${currency(d.remaining)}${d.items.length?'':' · No matching dishes. Try another preference or ask staff.'}`;
 for(const x of d.items){const item=make('article',undefined,'rec-item');item.append(make('h3',x.name),make('strong',currency(x.price)),make('p',x.reason));const b=make('button','+ Add to bag');b.type='button';b.addEventListener('click',()=>{const target=menu().get(x.id);if(target&&!target.disabled){target.click();refresh();}else status.textContent='Item unavailable. Refresh menu.';});item.append(b);results.append(item);}
 if(d.combo.length===2){combo.hidden=false;combo.append(make('strong','Smart pairing: '+d.combo.map(x=>x.name).join(' + ')),make('p','Together: '+currency(d.combo.reduce((s,x)=>s+x.price,0))));}
 }catch(e){status.textContent=e.message;}finally{busy=false;submit.disabled=false;}}
 form.addEventListener('submit',e=>{e.preventDefault();refresh();});
 fetch('/api/customer/recommendations/settings',{cache:'no-store'}).then(r=>r.json()).then(d=>{root.hidden=!d.enabled;}).catch(()=>{});
})();
