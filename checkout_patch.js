// Stage 15D duplicate order protection
let ordering=false;
const tt15dPendingKey=cartStorageKey ? cartStorageKey+'_pending_order_v1' : '';
let tt15dPending=null;
let tt15dStorageOK=true;
let tt15dClosed=!!$('rs-checkout')?.disabled;
if(guestBag){
  try{
    if(!tt15dPendingKey)throw Error('No dining cart scope');
    const saved=sessionStorage.getItem(tt15dPendingKey);
    if(saved){
      const p=JSON.parse(saved);
      if(!p||!/^[a-f0-9]{32}$/.test(p.key)||!p.payload||p.payload.table!==guestBag.dataset.table||!Array.isArray(p.payload.items)||!p.payload.items.length)throw Error('Invalid pending order');
      tt15dPending=p;
      // Restore the exact submitted bag and customer name, not a new request.
      cart=JSON.parse(JSON.stringify(p.payload.items));
      if($('customer'))$('customer').value=p.payload.customer||'';
    }
  }catch(_){tt15dStorageOK=false;}
}
function tt15dUpdateCheckout(closed){
  if(typeof closed==='boolean')tt15dClosed=closed;
  const b=$('rs-checkout');if(!b)return;
  b.disabled=ordering||!tt15dStorageOK||(tt15dClosed&&!tt15dPending);
  b.setAttribute('aria-busy',String(ordering));
  b.textContent=ordering?'Confirming order…':tt15dPending?'Retry / confirm order →':'Place my order →';
  if($('customer'))$('customer').disabled=ordering||!!tt15dPending;
}
function tt15dCartLocked(){
  if(!ordering&&!tt15dPending)return false;
  say('message','Please confirm your previous order before changing your bag.',true);return true;
}
function tt15dSave(p){
  // Persist before sending anything. If storage fails, do not create a new order.
  sessionStorage.setItem(tt15dPendingKey,JSON.stringify(p));tt15dPending=p;
}
function tt15dClear(){sessionStorage.removeItem(tt15dPendingKey);tt15dPending=null;}
async function placeOrder(){
  if(ordering)return;if(!diningReady())return;
  if(!tt15dStorageOK){say('message','Order storage is unavailable. Ask staff for help before placing an order.',true);return;}
  if(tt15dClosed&&!tt15dPending){say('message','The restaurant is closed for new orders.',true);return;}
  if(!tt15dPending&&!cart.length){say('message','Add something to your bag first.',true);return;}
  try{
    if(!tt15dPending){
      const key=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
      tt15dSave({key,payload:JSON.parse(JSON.stringify({table:guestBag.dataset.table,customer:$('customer').value,items:cart}))});
    }
  }catch(_){say('message','Could not save a safe order request. No order was sent. Ask staff for help.',true);return;}
  ordering=true;tt15dUpdateCheckout();say('message','Confirming your order…');
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),30000);
  try{
    const opts=diningJson(tt15dPending.payload);opts.headers['Idempotency-Key']=tt15dPending.key;
    const response=await fetch('/api/orders',{cache:'no-store',...opts,signal:controller.signal});
    const d=await response.json();
    if(!response.ok){
      // Only explicitly confirmed business rejections release the key. Auth,
      // server, conflict and network errors keep the original request intact.
      if(d.order_not_created===true){tt15dClear();say('message',d.error||'Order not placed.',true);return;}
      throw Error(d.error||'Order could not be confirmed');
    }
    if(d.ok!==true||!Number.isInteger(d.order_id)||!Number.isFinite(d.total))throw Error('Invalid order confirmation');
    // Clear bag first; if clearing the pending record fails, retry the same key.
    cart=[];renderCart();tt15dClear();
    say('message',`Order #${d.order_id} ${d.replayed?'confirmed':'placed'}! Total ${money(d.total)} 🎉`);
  }catch(e){say('message',`${e.message || 'Connection interrupted'}. Previous order not yet confirmed. Retry / confirm the same order, or ask staff.`,true);}
  finally{clearTimeout(timer);ordering=false;tt15dUpdateCheckout();}
}
if(guestBag){tt15dUpdateCheckout();if(tt15dPending)say('message','Previous order awaiting confirmation. Use Retry / confirm order.',true);}
