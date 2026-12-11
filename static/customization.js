(()=>{
 const grid=document.getElementById('customer-food-grid');if(!grid)return;
 const make=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
 const dialog=make('dialog');dialog.className='cu-dialog';dialog.setAttribute('aria-label','Customize your meal');document.body.append(dialog);
 const css=make('style');css.textContent='.cu-dialog{width:min(520px,92vw);max-height:85vh;overflow:auto;border:1px solid #c6d9c5;border-radius:22px;padding:24px;background:#fffdf8;color:#214c3b;box-shadow:0 16px 60px #1234}.cu-dialog::backdrop{background:#10291f80}.cu-dialog h2{margin-top:0}.cu-dialog fieldset{border:1px solid #d8e3d7;border-radius:12px;padding:12px;margin:12px 0}.cu-dialog label{display:flex;gap:8px;align-items:center;margin:9px 0}.cu-dialog textarea{width:100%;box-sizing:border-box;border:1px solid #b8caba;border-radius:8px;padding:10px}.cu-dialog button,.cu-trigger{border:1px solid #214c3b;border-radius:10px;color:#214c3b;background:#f0f6ec;padding:9px 12px;cursor:pointer;font-weight:600}.cu-trigger{width:100%;margin:7px 0}.cu-dialog .cu-primary{background:#214c3b;color:white}.cu-dialog .cu-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}';document.head.append(css);
 let generation=0;
 async function open(id){
   const run=++generation;dialog.replaceChildren(make('p','Loading customization options…'));if(!dialog.open)dialog.showModal();
   const close=()=>{generation++;dialog.close();};
   try{const r=await fetch('/api/customer/customizations/'+id,{cache:'no-store'});const d=await r.json();if(run!==generation||!dialog.open)return;if(!r.ok)throw Error(d.error||'Could not load options');
   dialog.replaceChildren(make('h2',d.name),make('p','Choose your preferences. All options are optional.'));
   const choices=[];
   for(const g of d.groups){const field=make('fieldset');field.append(make('legend',g.name));if(g.mode==='single'){const label=make('label'),none=make('input');none.type='radio';none.name='cu-'+g.id;none.checked=true;label.append(none,make('span','Standard / no change'));field.append(label);}
   for(const o of g.options){const label=make('label'),input=make('input');input.type=g.mode==='single'?'radio':'checkbox';input.name='cu-'+g.id;input.disabled=!o.in_stock;const delta=o.price_cents/100;label.append(input,make('span',o.name+(delta?' ('+(delta>0?'+':'−')+money(Math.abs(delta))+')':'')+(o.in_stock?'':' · Out of stock')));field.append(label);choices.push({input,o,g});}dialog.append(field);}
   const note=make('textarea');note.maxLength=200;note.rows=3;note.placeholder='e.g. Less oil, no onion';note.setAttribute('aria-label','Special instructions');dialog.append(make('p','Special instructions (subject to kitchen confirmation; not an allergy guarantee)'),note);
   const total=make('h3'), feedback=make('p'), actions=make('div');actions.className='cu-actions';feedback.setAttribute('role','status');const add=make('button','Add to bag'), cancel=make('button','Cancel');add.type=cancel.type='button';add.className='cu-primary';cancel.onclick=close;actions.append(add,cancel);dialog.append(total,feedback,actions);
   const selected=()=>choices.filter(x=>x.input.checked);const value=()=>Math.round(Number(d.price)*100)+selected().reduce((s,x)=>s+x.o.price_cents,0);
   function update(){total.textContent='Total: '+money(value()/100);add.disabled=value()<0||selected().length>20;feedback.textContent=add.disabled?'Invalid combination.':'';}dialog.onchange=update;update();
   add.onclick=()=>{if(typeof tt15dCartLocked==="function"&&tt15dCartLocked()){feedback.textContent="Confirm your previous order first.";return;}const options=selected();const ids=options.map(x=>x.o.id).sort((a,b)=>a-b);const notes=note.value.trim();const details=options.map(x=>x.g.name+': '+x.o.name).join('; ');const key=JSON.stringify([d.id,ids,notes]);const existing=cart.find(x=>cartKey(x)===key);if(existing&&existing.quantity>=20){feedback.textContent='Maximum 20 per selection.';return;}if(existing)existing.quantity++;else cart.push({id:d.id,name:d.name,price:value()/100,quantity:1,option_ids:ids,notes,details});renderCart();close();};
   }catch(e){if(run!==generation||!dialog.open)return;dialog.replaceChildren(make('p',e.message));const b=make('button','Close');b.onclick=close;dialog.append(b);}
 }
 dialog.addEventListener('close',()=>generation++);
 for(const b of grid.querySelectorAll('.add-btn')){const id=Number((b.getAttribute('onclick')||'').match(/addItem\(\s*(\d+)/)?.[1]);if(!id)continue;const trigger=make('button','✦ Customize');trigger.type='button';trigger.className='cu-trigger';trigger.onclick=()=>open(id);b.before(trigger);}
})();
