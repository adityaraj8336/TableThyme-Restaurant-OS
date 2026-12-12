'use strict';
const $ = id => document.getElementById(id);
const money = n => '₹' + Number(n).toFixed(2);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url, options={}) {
  const r=await fetch(url,{cache:'no-store',...options});
  let data; try {data=await r.json();} catch {throw new Error('Unexpected server response. Check Flask terminal and login.');}
  if(!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}
const json=(method,data={})=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function say(id,msg,bad=false){const el=$(id); if(el){el.textContent=msg;el.classList.toggle('error',bad);}else if(bad) alert(msg);}
let cart=[];
// Per-tab cart: follows guest navigation, never shared across dining selections.
const guestBag=$('customer-bag'), guestNav=document.querySelector('.tt-bottom-nav');
const cartScope=guestBag?.dataset.cartKey || guestNav?.dataset.cartKey || '';
const cartStorageKey=cartScope ? 'tt_cart_v145c_'+cartScope : '';
function readGuestCart(){try{const a=JSON.parse(sessionStorage.getItem(cartStorageKey)||'[]');return Array.isArray(a)?a.filter(x=>x&&Number.isInteger(x.id)&&Number.isInteger(x.quantity)&&x.quantity>=1&&x.quantity<=20&&Number.isFinite(x.price)&&Array.isArray(x.option_ids||[])).slice(0,100):[];}catch(_){return [];}}
function syncGuestCount(items){const el=$('tt-nav-bag-count');if(el){const n=items.reduce((s,x)=>s+x.quantity,0);el.textContent=n>99?'99+':String(n);el.hidden=!n;}}
function saveGuestCart(){if(cartStorageKey&&guestBag){try{sessionStorage.setItem(cartStorageKey,JSON.stringify(cart));}catch(_){}syncGuestCount(cart);}}
if(cartStorageKey){const saved=readGuestCart();if(guestBag)cart=saved;syncGuestCount(saved);}
function diningReady(){if(guestBag?.dataset.table)return true;const dialog=$('tt-table-dialog');if(dialog&&!dialog.open)dialog.showModal();say('message','Select your dining table first.',true);return false;}
function diningJson(data){const options=json('POST',data);options.headers['X-Dining-CSRF']=guestBag?.dataset.diningCsrf||'';return options;}

function cartKey(x){return JSON.stringify([Number(x.id),(x.option_ids||[]).slice().sort((a,b)=>a-b),x.notes||'']);}
function renderCart(){if(!$('cart'))return;saveGuestCart();$('bag-count').textContent=cart.reduce((s,x)=>s+x.quantity,0);$('cart-total').textContent=money(cart.reduce((s,x)=>s+x.price*x.quantity,0));$('cart').innerHTML=cart.map((x,index)=>`<div class="bag-line"><div><b>${esc(x.name)}</b><small>${money(x.price)} each</small>${x.details?`<small>${esc(x.details)}</small>`:''}${x.notes?`<small>Request: ${esc(x.notes)}</small>`:''}</div><div class="qty"><button type="button" onclick="changeQty(${index},-1)">−</button><b>${x.quantity}</b><button type="button" onclick="changeQty(${index},1)">＋</button></div></div>`).join('')||'Your delicious picks will appear here.';}
function addItem(id,name,price){if(tt15dCartLocked())return;const key=cartKey({id});const x=cart.find(i=>cartKey(i)===key);if(x){if(x.quantity>=20){say('message','Maximum 20 per selection.',true);return;}x.quantity++;}else cart.push({id,name,price,quantity:1});renderCart();}
function changeQty(index,d){if(tt15dCartLocked())return;const x=cart[index];if(!x)return;x.quantity=Math.min(20,x.quantity+d);cart=cart.filter(i=>i.quantity>0);renderCart();}

// Customer food search and voice search
let ttMenuCategory = 'all';

function ttSearchNormalize(value){
    return String(value || '')
        .normalize('NFKC')
        .toLowerCase()
        .replace(/[^\p{L}\p{M}\p{N}]+/gu,' ')
        .trim();
}

function ttApplyFoodSearch(){
    const input = document.getElementById('tt-food-search');
    const grid = document.getElementById('customer-food-grid');
    if(!grid) return;

    const query = ttSearchNormalize(input?.value);
    const words = query.split(/\s+/).filter(Boolean);
    const cards = grid.querySelectorAll('.food-card');

    let count = 0;

    cards.forEach(card => {
        const searchable = ttSearchNormalize([
            card.dataset.searchName,
            card.dataset.searchDescription,
            card.dataset.category,
            card.querySelector('.food-title')?.textContent,
            card.querySelector('.food-info p')?.textContent
        ].join(' '));

        const categoryMatch =
            ttMenuCategory === 'all' ||
            card.dataset.category === ttMenuCategory;

        const searchMatch = words.every(
            word => searchable.includes(word)
        );

        card.hidden = !(categoryMatch && searchMatch);

        if(!card.hidden) count++;
    });

    const status = document.getElementById('tt-search-status');
    const empty = document.getElementById('tt-search-empty');
    const clear = document.getElementById('tt-search-clear');

    if(status){
        status.textContent = query || ttMenuCategory !== 'all'
            ? count + (count === 1 ? ' dish found' : ' dishes found')
            : '';
    }

    if(empty) empty.hidden = count !== 0;
    if(clear) clear.hidden = !input?.value;
}

function filterMenu(category,button){
    ttMenuCategory = category;

    document.querySelectorAll(
        '#customer-category-chips button'
    ).forEach(b => b.classList.remove('active'));

    if(button) button.classList.add('active');

    ttApplyFoodSearch();
}

function ttResetMenuCategory(){
    const all = document.querySelector(
        '#customer-category-chips button'
    );

    filterMenu('all',all);
}

function ttInitFoodSearch(){
    const input = document.getElementById('tt-food-search');
    const clear = document.getElementById('tt-search-clear');
    const mic = document.getElementById('tt-search-mic');
    const voiceStatus = document.getElementById('tt-voice-status');
    const language = document.getElementById('tt-voice-language');
    const grid = document.getElementById('customer-food-grid');

    if(!input || !grid || !mic || !clear ||
       !voiceStatus || !language) return;

    let hadQuery = false;

    function searchChanged(){
        const hasQuery = !!ttSearchNormalize(input.value);

        if(hasQuery && !hadQuery){
            ttResetMenuCategory();
        }

        hadQuery = hasQuery;
        ttApplyFoodSearch();
    }

    input.addEventListener('input',searchChanged);
    input.addEventListener('search',searchChanged);

    clear.addEventListener('click',()=>{
        input.value = '';
        hadQuery = false;
        ttResetMenuCategory();
        input.focus();
    });

    new MutationObserver(ttApplyFoodSearch).observe(grid,{
        childList:true,
        characterData:true,
        subtree:true
    });

    if(document.documentElement.lang.toLowerCase().startsWith('hi')){
        language.value = 'hi-IN';
    }

    const Recognition =
        window.SpeechRecognition ||
        window.webkitSpeechRecognition;

    if(!Recognition){
        mic.disabled = true;
        voiceStatus.textContent =
            'Voice search unavailable. You can type to search.';
        ttApplyFoodSearch();
        return;
    }

    let recognition = null;
    let listening = false;

    function setListening(value){
        listening = value;
        mic.classList.toggle('listening',value);
        mic.setAttribute('aria-pressed',String(value));
        mic.setAttribute(
            'aria-label',
            value ? 'Stop voice search' : 'Start voice search'
        );
        language.disabled = value;
    }

    mic.addEventListener('click',()=>{
        if(listening && recognition){
            recognition.stop();
            return;
        }

        recognition = new Recognition();
        recognition.lang = language.value;
        recognition.continuous = false;
        recognition.interimResults = false;
        recognition.maxAlternatives = 1;

        recognition.onstart = ()=>{
            setListening(true);

            voiceStatus.textContent = language.value === 'hi-IN'
                ? 'सुन रहे हैं... खाने का नाम बोलें'
                : 'Listening... say a dish name';
        };

        recognition.onresult = event=>{
            const result = event.results[event.resultIndex];
            const transcript = result?.[0]?.transcript?.trim();

            if(transcript){
                input.value = transcript;
                hadQuery = false;
                searchChanged();

                voiceStatus.textContent =
                    'You said: ' + transcript;
            }
        };

        recognition.onerror = event=>{
            setListening(false);

            const errors = {
                'not-allowed':
                    'Microphone permission denied. Please enable it.',
                'audio-capture':
                    'Microphone unavailable.',
                'no-speech':
                    'No speech detected. Please try again.',
                'network':
                    'Voice service unavailable. Try typing instead.',
                'service-not-allowed':
                    'Voice search is not allowed by this browser.'
            };

            voiceStatus.textContent =
                errors[event.error] ||
                'Voice search unavailable. Please try again.';
        };

        recognition.onend = ()=>{
            setListening(false);

            if(voiceStatus.textContent.startsWith('Listening') ||
               voiceStatus.textContent.startsWith('सुन रहे')){
                voiceStatus.textContent =
                    'Tap the microphone to speak again';
            }
        };

        try{
            recognition.start();
        }catch(error){
            setListening(false);
            voiceStatus.textContent =
                'Could not start voice search. Please try again.';
        }
    });

    ttApplyFoodSearch();
}

if(document.readyState === 'loading'){
    document.addEventListener(
        'DOMContentLoaded',ttInitFoodSearch
    );
}else{
    ttInitFoodSearch();
}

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
    document.dispatchEvent(new CustomEvent('tt:order-confirmed', {detail:{orderId:d.order_id, total:d.total, table:guestBag.dataset.table}}));
  }catch(e){say('message',`${e.message || 'Connection interrupted'}. Previous order not yet confirmed. Retry / confirm the same order, or ask staff.`,true);}
  finally{clearTimeout(timer);ordering=false;tt15dUpdateCheckout();}
}
if(guestBag){tt15dUpdateCheckout();if(tt15dPending)say('message','Previous order awaiting confirmation. Use Retry / confirm order.',true);}

async function callStaff(type){if(!diningReady())return;try{await api('/api/call',diningJson({table:$('customer-bag').dataset.table,type}));say('message',type==='BILL'?'Bill request sent!':'Waiter notified!');}catch(e){say('message',e.message,true);}}
// Stage 14.8 performance
let role='owner',ordersTimer,callsTimer,ordersLoading=false,callsLoading=false;
const ttBoardHtml=new WeakMap();
function ttSetBoard(el,html){if(el&&ttBoardHtml.get(el)!==html){el.innerHTML=html;ttBoardHtml.set(el,html);}}
// Keep the visible four-second cadence; avoid hidden-tab polling.
function ttPollOrders(){if(!document.hidden)refreshOrders();}
function ttPollCalls(){if(!document.hidden)refreshCalls();}
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(ordersTimer)refreshOrders();if(callsTimer)refreshCalls();}});
function orderCard(o,r){const status=String(o.status);const action=(s,label)=>`<button onclick="setStatus(${Number(o.id)},'${s}')">${label}</button>`;let buttons='';if(['owner','kitchen'].includes(r)&&status==='NEW')buttons+=action('PREPARING',r==='owner'?'Accept':'Start');if(['owner','kitchen'].includes(r)&&status==='PREPARING')buttons+=action('READY','Ready ✓');if(['owner','waiter'].includes(r)&&status==='READY')buttons+=action('SERVED','Served ✓');if(r==='owner'&&!['SERVED','CANCELLED'].includes(status))buttons+=action('CANCELLED','Cancel order');if(r==='owner'&&o.payment_status!=='PAID'&&status!=='CANCELLED')buttons+=`<button class="green-btn" onclick="paid(${Number(o.id)})">Mark paid</button>`;return `<article class="ticket"><div class="ticket-head"><b>#${esc(o.id)} · ${esc(o.table_label)}</b><span class="status ${esc(status.toLowerCase())}">${esc(status)}</span></div><p>${o.items.map(i=>`${esc(i.quantity)} × ${esc(i.item_name)}${i.notes?` <small>${esc(i.notes)}</small>`:''}`).join('<br>')}</p><b>${money(o.total)}</b><small>${esc(o.created_at)} · ${esc(o.payment_status)}</small><div class="actions">${buttons}</div></article>`;}
async function refreshOrders(){if(ordersLoading)return;ordersLoading=true;try{const a=await api('/api/orders');if(role==='owner'){ $('count').textContent=a.length;$('sales').textContent=money(a.filter(o=>o.status!=='CANCELLED').reduce((s,o)=>s+o.total,0));$('pending').textContent=a.filter(o=>['NEW','PREPARING'].includes(o.status)).length;$('paid-sales').textContent=money(a.filter(o=>o.payment_status==='PAID'&&o.status!=='CANCELLED').reduce((s,o)=>s+o.total,0));ttSetBoard($('orders'),a.map(o=>orderCard(o,role)).join('')||'No orders yet.');}else if(role==='kitchen'){for(const s of ['NEW','PREPARING','READY'])ttSetBoard($('col-'+s),a.filter(o=>o.status===s).map(o=>orderCard(o,role)).join('')||'All clear');}else ttSetBoard($('orders'),a.filter(o=>['READY','SERVED'].includes(o.status)).map(o=>orderCard(o,role)).join('')||'Nothing waiting to be served.');}catch(e){say(role==='owner'?'admin-message':'order-message',e.message,true);}finally{ordersLoading=false;}}
function startOrders(r){role=r;clearInterval(ordersTimer);refreshOrders();ordersTimer=setInterval(ttPollOrders,4000);}
async function setStatus(id,status){try{if(status==='CANCELLED'&&!confirm('Cancel this order?'))return;await api(`/api/orders/${id}/status`,json('POST',{status}));await refreshOrders();}catch(e){say(role==='owner'?'admin-message':'order-message',e.message,true);}}
async function paid(id){try{await api(`/api/orders/${id}/payment`,json('POST'));await refreshOrders();}catch(e){say('admin-message',e.message,true);}}
async function refreshCalls(){if(callsLoading||!$('calls'))return;callsLoading=true;try{const a=await api('/api/calls');ttSetBoard($('calls'),a.map(c=>`<article class="ticket"><b>${esc(c.table_label)} · ${esc(c.call_type)}</b><small>${esc(c.created_at)}</small><button class="green-btn" onclick="resolveCall(${Number(c.id)})">Resolve ✓</button></article>`).join('')||'No open calls.');}catch(e){say('order-message',e.message,true);}finally{callsLoading=false;}}
function loadCalls(){clearInterval(callsTimer);refreshCalls();callsTimer=setInterval(ttPollCalls,4000);}
async function resolveCall(id){try{await api(`/api/calls/${id}/resolve`,json('POST'));await refreshCalls();}catch(e){say('order-message',e.message,true);}}
let menuCache=[],previewUrl=null;
function imageUrl(name){return '/static/uploads/'+encodeURIComponent(name);}
function emoji(category){const c=String(category).toLowerCase();return c.includes('pizza')?'🍕':c.includes('burger')?'🍔':c.includes('drink')?'🥤':c.includes('dessert')?'🍰':c.includes('chinese')?'🥡':'🍽️';}
function releasePreview(){if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=null;}}
function showPreview(url){$('menu-image-preview').src=url;$('menu-image-preview-box').hidden=false;}
function restorePreview(){releasePreview();const old=menuCache.find(x=>String(x.id)===$('menu-item-id').value);if(old?.image)showPreview(imageUrl(old.image));else{$('menu-image-preview').removeAttribute('src');$('menu-image-preview-box').hidden=true;}}
async function loadMenuAdmin(){if(!$('menu-admin'))return;try{const [items,cats]=await Promise.all([api('/api/menu'),api('/api/categories')]);menuCache=items;const select=$('menu-category'),previous=select.value;select.replaceChildren(new Option('Select category',''));cats.forEach(c=>select.add(new Option(c.name,c.id)));if(cats.some(c=>String(c.id)===previous))select.value=previous;$('menu-admin').innerHTML=items.map(i=>`<div class="menu-row"><div class="thumb">${i.image?`<img src="${imageUrl(i.image)}" alt="${esc(i.name)}" class="admin-menu-thumb" loading="lazy" decoding="async" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><span hidden>${emoji(i.category)}</span>`:`<span>${emoji(i.category)}</span>`}</div><div class="item-info"><b>${esc(i.name)}</b><small>${esc(i.category)}</small></div><b>${money(i.price)}</b><label class="toggle"><input type="checkbox" ${i.available?'checked':''} onchange="toggleItem(${Number(i.id)},this.checked)"> Available</label><div class="actions"><button onclick="editMenuItem(${Number(i.id)})">Edit</button><button onclick="archiveMenuItem(${Number(i.id)})">Archive</button></div></div>`).join('')||'No menu items yet.';}catch(e){say('admin-message',e.message,true);}}
function showMenuForm(){hideCategoryForm();const f=$('menu-form');f.reset();$('menu-item-id').value='';$('menu-form-title').textContent='Add New Item';f.hidden=false;say('menu-form-message','');restorePreview();$('menu-name').focus();}
function hideMenuForm(){if($('menu-form')){$('menu-form').hidden=true;releasePreview();}}
function editMenuItem(id){const i=menuCache.find(x=>x.id===id);if(!i)return;showMenuForm();$('menu-form-title').textContent='Edit Menu Item';$('menu-item-id').value=i.id;$('menu-name').value=i.name;$('menu-category').value=i.category_id;$('menu-price').value=i.price;$('menu-description').value=i.description||'';restorePreview();}
async function toggleItem(id,available){try{await api(`/api/menu/${id}/availability`,json('POST',{available}));say('admin-message','Availability updated.');}catch(e){say('admin-message',e.message,true);}await loadMenuAdmin();}
async function archiveMenuItem(id){if(!confirm('Archive this item? It will disappear from the customer menu.'))return;try{await api(`/api/menu/${id}`,{method:'DELETE'});say('admin-message','Item archived. Tick Available to restore it.');await loadMenuAdmin();}catch(e){say('admin-message',e.message,true);}}
function showCategoryForm(){hideMenuForm();$('category-form').hidden=false;say('category-message','');$('new-category-name').focus();}
function hideCategoryForm(){if($('category-form'))$('category-form').hidden=true;}
async function addCategory(e){e.preventDefault();const button=e.currentTarget.querySelector('button[type=submit]');button.disabled=true;try{const d=await api('/api/categories',json('POST',{name:$('new-category-name').value.trim()}));$('new-category-name').value='';await loadMenuAdmin();hideCategoryForm();say('admin-message',`Category ${d.name} added successfully.`);}catch(err){say('category-message',err.message,true);}finally{button.disabled=false;}}
function validFile(file){return /\.(jpe?g|png|webp)$/i.test(file.name)&&file.size<=5*1024*1024;}
function setupForms(){const input=$('menu-image'), form=$('menu-form');if(!form)return;input.addEventListener('change',()=>{const file=input.files[0];restorePreview();if(!file)return;if(!validFile(file)){input.value='';say('menu-form-message','Choose a JPG, PNG or WEBP up to 5 MB.',true);return;}previewUrl=URL.createObjectURL(file);showPreview(previewUrl);say('menu-form-message','Image selected. Click Save Item to upload it.');});$('menu-image-preview').addEventListener('error',()=>say('menu-form-message','Image preview could not be decoded. Try a different photo.',true));form.addEventListener('submit',async e=>{e.preventDefault();const button=form.querySelector('button[type=submit]');button.disabled=true;const id=$('menu-item-id').value;const data=new FormData();for(const [key,field] of [['name','menu-name'],['category_id','menu-category'],['price','menu-price'],['description','menu-description']])data.append(key,$(field).value.trim());const file=input.files[0];try{if(file){if(!validFile(file))throw Error('Choose a valid image of at most 5 MB.');data.append('image',file);}say('menu-form-message','Saving item…');await api(id?`/api/menu/${id}`:'/api/menu',{method:id?'PUT':'POST',body:data});hideMenuForm();await loadMenuAdmin();say('admin-message','Item saved successfully! Refresh the customer menu to see changes.');}catch(err){say('menu-form-message',err.message,true);}finally{button.disabled=false;}});$('category-form').addEventListener('submit',addCategory);}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',setupForms);else setupForms();

// Stage 14.5C guest navigation and accessible table dialog.
if(guestBag){
  renderCart();
  const dialog=$('tt-table-dialog');
  document.querySelectorAll('[data-open-table]').forEach(b=>b.addEventListener('click',()=>{if(dialog&&!dialog.open)dialog.showModal();}));
  $('tt-close-table')?.addEventListener('click',()=>dialog.close());
  $('tt-table-form')?.addEventListener('submit',e=>{
    const next=e.submitter?.value;
    if(ordering||tt15dPending){e.preventDefault();say('message','Confirm your previous order before changing tables.',true);return;}
    if(guestBag.dataset.table&&next!==guestBag.dataset.table&&cart.length&&!confirm('Change table and start an empty bag? Existing orders stay at the original table.'))e.preventDefault();
  });
  const setTab=()=>{const bag=location.hash==='#customer-bag';guestNav?.querySelectorAll('[data-tab]').forEach(a=>{if(a.dataset.tab===(bag?'bag':'menu'))a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');});};
  addEventListener('hashchange',setTab);setTab();
  guestNav?.querySelector('[data-tab="bag"]')?.addEventListener('click',()=>{location.hash='customer-bag';});
}


// TT17A_CUSTOMER_PAYMENT_UI
(() => {
  if (!document.getElementById('customer-bag')) return;
  const el = (tag, content, cls) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    if (cls) node.className = cls;
    return node;
  };
  const css = el('style');
  css.textContent = `
    .tt17-pay{box-sizing:border-box;width:min(440px,calc(100% - 24px));max-height:calc(100dvh - 24px);overflow:auto;border:1px solid #d8e1d6;border-radius:24px;background:#fffdf8;color:#214c3b;padding:24px;box-shadow:0 20px 80px #172d2740;font-family:system-ui,sans-serif;text-align:center}
    .tt17-pay::backdrop{background:#10291fa0}
    .tt17-pay *{box-sizing:border-box}.tt17-pay h2{color:#214c3b;font:700 clamp(23px,5vw,30px)/1.15 Georgia,serif;margin:10px 0}.tt17-pay p{color:#53685c;font-size:14px;line-height:1.5;margin:8px 0}.tt17-brand{font-weight:800;letter-spacing:.13em;font-size:12px}.tt17-check{display:grid;place-items:center;background:#e4f0e2;color:#215e40;width:56px;height:56px;margin:16px auto;border-radius:50%;font-size:30px}.tt17-summary{background:#f1f5ed;border-radius:14px;padding:14px;margin:16px 0;text-align:left}.tt17-row{display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:14px;margin:6px 0}.tt17-total{font-weight:750;font-size:23px}.tt17-actions{display:grid;gap:10px;margin-top:18px}.tt17-actions button,.tt17-actions a{display:block;width:100%;border:1px solid #b9cdbb;border-radius:12px;padding:12px;color:#214c3b;background:white;font:600 15px/1.3 system-ui,sans-serif;text-align:center;text-decoration:none;cursor:pointer;min-height:44px}.tt17-actions button:focus-visible,.tt17-actions a:focus-visible{outline:3px solid #ca9655;outline-offset:2px}.tt17-actions .tt17-primary{background:#214c3b;color:white;border-color:#214c3b}.tt17-actions .tt17-primary:disabled{background:#dce6d9;color:#415a47;border-color:#dce6d9;cursor:not-allowed;opacity:1}.tt17-actions small{display:block;font-weight:400;font-size:12px;margin-top:4px}.tt17-pay .tt17-note{font-size:12px}.tt17-close{display:block;margin:0 0 0 auto;background:transparent;border:0;color:#214c3b;font-size:24px;cursor:pointer;min-width:44px;min-height:44px}.tt17-close:focus-visible{outline:2px solid #214c3b}
  `;
  document.head.append(css);
  const dialog = el('dialog', undefined, 'tt17-pay');
  if (typeof dialog.showModal !== 'function') return;
  dialog.setAttribute('aria-labelledby','tt17-pay-title');
  document.body.append(dialog);
  let previousFocus = null;
  dialog.addEventListener('close', () => {if (previousFocus?.isConnected && !previousFocus.disabled) previousFocus.focus();});
  const btn = (label, cls) => { const b=el('button', label, cls);b.type='button';return b; };
  function row(label, value, large=false) {
    const r=el('div',undefined,'tt17-row');
    r.append(el('span',label),el('strong',value,large?'tt17-total':undefined));return r;
  }
  document.addEventListener('tt:order-confirmed', e => {
    try {
      const d=e.detail;
      if (!d || !Number.isInteger(d.orderId) || !Number.isFinite(d.total) || d.total<0) return;
      const close=btn('×','tt17-close');close.setAttribute('aria-label','Close order confirmation');close.onclick=()=>dialog.close();
      const heading=el('h2','Order confirmed!');heading.id='tt17-pay-title';
      const check=el('div','✓','tt17-check');check.setAttribute('aria-hidden','true');
      const summary=el('section',undefined,'tt17-summary');
      summary.append(row('Order','#'+d.orderId),row('Table',String(d.table||'—')),row('This order subtotal',new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(d.total),true));
      const actions=el('div',undefined,'tt17-actions');
      const pay=btn('Pay Now','tt17-primary');pay.disabled=!window.ttCustomerPaymentTest;pay.append(el('small',window.ttCustomerPaymentTest?'TEST mode · no real money':'Online payment not enabled yet'));pay.onclick=()=>{if(window.ttCustomerPaymentTest)location.href='/customer/pay/'+encodeURIComponent(d.orderId);};
      const counter=btn('Pay at Counter');counter.append(el('small','Request your bill from staff'));
      counter.onclick=()=>{dialog.close(); const bag=document.getElementById('customer-bag');bag?.scrollIntoView({block:'center'}); if(typeof callStaff==='function')callStaff('BILL');};
      const dining=btn('Continue Dining');dining.onclick=()=>{dialog.close();const menu=document.getElementById('tt-menu-start')||document.getElementById('customer-food-grid');menu?.scrollIntoView({block:'start'});};
      const track=el('a','Track your order');track.href='/track';
      actions.append(pay,counter,dining,track);
      dialog.replaceChildren(close,el('div','TABLE & THYME','tt17-brand'),check,heading,el('p','Thank you! Your order has been received.'),summary,actions,el('p','Final bill may include other orders, taxes, discounts and rewards. Payment has not been collected by this screen.','tt17-note'));
      if(!dialog.open){previousFocus=document.activeElement;dialog.showModal();close.focus();}
    } catch(err) { console.warn('Order confirmation dialog unavailable',err); }
  });
})();
