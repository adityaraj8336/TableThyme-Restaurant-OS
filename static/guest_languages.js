(()=>{
'use strict';
if(!['/','/track'].includes(location.pathname))return;
const root=document.querySelector('main.page');if(!root)return;
// English remains the source of truth. No cart data, attributes used by checkout, or user notes are changed.
const rows=[
["Paneer & Main Course", "पनीर के मुख्य व्यंजन"],
["Vegetable Main Course", "सब्ज़ियों के मुख्य व्यंजन"],
["Indian Breads", "रोटी और पराठे"],
["Dal", "दाल"],
["Thali", "थाली"],
["Half", "आधा"],
["Full", "पूरा"],
["Portion", "मात्रा"],
["Photo unavailable", "फोटो उपलब्ध नहीं है"],
["Feedback", "प्रतिक्रिया"],  
["Thyme Rewards", "थाइम रिवॉर्ड्स"],
["Earn points on paid bills", "बिल पर रिवॉर्ड अंक कमाएँ"],
["Check points", "रिवॉर्ड अंक देखें"],  
["Menu", "मेन्यू"],
["Track Order", "ऑर्डर ट्रैक करें"],
["FRESHLY MADE, ALWAYS", "हमेशा ताज़ा बना"],
["A little taste", "थोड़ा सा स्वाद"],
["of", "का"],
["happiness.", "खुशियों का।"],
["Thoughtfully made favourites, crafted with love and served fresh to your table.", "प्यार से तैयार पसंदीदा व्यंजन, सीधे आपकी टेबल पर।"],
["Made fresh to order　 ♡ Made with care", "ऑर्डर पर ताज़ा　 ♡ प्यार से बना"],
["Your table, your favourites", "आपकी टेबल, आपकी पसंद"],
["OUR KITCHEN", "हमारी रसोई"],
["Explore the menu", "मेन्यू देखें"],
["Pick your cravings. We'll take care of the rest.", "अपनी पसंद चुनें, बाकी हम संभालेंगे।"],
["⌂ Dining at", "⌂ आपकी टेबल"],
["All favourites", "सभी पसंदीदा"],
["CHEF'S PICK", "शेफ की पसंद"],
["Pizza", "पिज़्ज़ा"],
["Burgers", "बर्गर"],
["Drinks", "पेय"],
["Desserts", "मिठाई"],
["chinese", "चाइनीज़"],
["Freshly prepared", "ताज़ा बना"],
["◇ View in 3D / AR", "◇ 3D / AR में देखें"],
["Customize", "अपने अनुसार चुनें"],
["Add to bag", "ऑर्डर में जोड़ें"],
["+ Add to bag", "+ ऑर्डर में जोड़ें"],
["YOUR SELECTION", "आपकी पसंद"],
["Your bag 🛍️", "आपका बैग 🛍️"],
["Your delicious picks will appear here.", "आपके चुने हुए व्यंजन यहाँ दिखेंगे।"],
["Your name (optional)", "आपका नाम (वैकल्पिक)"],
["Subtotal", "उप-योग"],
["Place my order →", "ऑर्डर दें →"],
["♡ Freshly prepared after you order", "♡ ऑर्डर के बाद ताज़ा तैयार"],
["🔔 Call waiter", "🔔 वेटर बुलाएँ"],
["🧾 Request bill", "🧾 बिल मँगवाएँ"],
["Call waiter", "वेटर बुलाएँ"],
["Request bill", "बिल मँगवाएँ"],
["Made with love. Served with a smile.", "प्यार से बना, मुस्कान के साथ परोसा।"],
["A GOOD MEAL MAKES A GOOD DAY", "अच्छा खाना, अच्छा दिन"],
["No available items yet.", "अभी कोई व्यंजन उपलब्ध नहीं है।"],
["YOUR SMART FOOD CONCIERGE", "आपका स्मार्ट फूड असिस्टेंट"],
["Find your perfect bite.", "अपनी पसंद का स्वाद पाएँ।"],
["Find dishes that suit your taste, appetite and budget.", "अपने स्वाद, भूख और बजट के अनुसार व्यंजन चुनें।"],
["Total food budget (₹)", "कुल बजट (₹)"],
["Craving", "क्या खाने का मन है?"],
["Surprise me", "कुछ नया सुझाएँ"],
["Something filling", "पेट भरने वाला"],
["Refreshing", "ताज़गीभरा"],
["Sweet cravings", "कुछ मीठा"],
["Taste", "स्वाद"],
["Any taste", "कोई भी स्वाद"],
["Spicy", "तीखा"],
["Sweet", "मीठा"],
["Cheesy", "चीज़ वाला"],
["Savory", "नमकीन"],
["High Protein", "अधिक प्रोटीन"],
["Diet", "आहार"],
["Any", "कोई भी"],
["Vegetarian", "शाकाहारी"],
["Vegan", "वीगन"],
["Non-vegetarian", "मांसाहारी"],
["Find my food", "खाना सुझाएँ"],
["Use recent served orders from this browser", "इस ब्राउज़र के हाल के परोसे गए ऑर्डर इस्तेमाल करें"],
["Finding your favourites…", "पसंदीदा व्यंजन खोज रहे हैं…"],
["Budget includes your current bag, before discounts and tax. Diet filters use staff-verified labels only; ask staff about allergens.", "बजट में आपका वर्तमान बैग शामिल है, छूट और कर से पहले। आहार फ़िल्टर स्टाफ द्वारा सत्यापित लेबल पर आधारित हैं; एलर्जी के लिए स्टाफ से पूछें।"],
["Choose your preferences. All options are optional.", "अपनी पसंद चुनें। सभी विकल्प वैकल्पिक हैं।"],
["Loading customization options…", "विकल्प लोड हो रहे हैं…"],
["Size", "आकार"],
["Crust", "क्रस्ट"],
["Extra toppings", "अतिरिक्त टॉपिंग"],
["Standard / no change", "सामान्य / बिना बदलाव"],
["Regular", "रेगुलर"],
["Large", "बड़ा"],
["Thin crust", "पतला क्रस्ट"],
["Cheese burst", "चीज़ बर्स्ट"],
["Extra cheese", "अतिरिक्त चीज़"],
["Extra paneer", "अतिरिक्त पनीर"],
["Extra vegetables", "अतिरिक्त सब्ज़ियाँ"],
["Special instructions (subject to kitchen confirmation; not an allergy guarantee)", "विशेष निर्देश (रसोई की पुष्टि आवश्यक; एलर्जी सुरक्षा की गारंटी नहीं)"],
["e.g. Less oil, no onion", "जैसे कम तेल, बिना प्याज़"],
["Cancel", "रद्द करें"],
["Close", "बंद करें"],
["Total:", "कुल:"],
["Out of stock", "स्टॉक में नहीं"],
["Invalid combination.", "अमान्य विकल्प।"],
["Track your order.", "अपना ऑर्डर ट्रैक करें।"],
["From our kitchen to your table, follow every delicious step.", "रसोई से आपकी टेबल तक हर चरण देखें।"],
["Only recent orders placed in this browser are shown. Tracking expires 24 hours after each order.", "सिर्फ इस ब्राउज़र के हाल के ऑर्डर दिखेंगे। ट्रैकिंग 24 घंटे बाद समाप्त होती है।"],
["Loading your orders…", "ऑर्डर लोड हो रहे हैं…"],
["No tracked orders yet", "अभी कोई ट्रैक किया गया ऑर्डर नहीं"],
["Explore menu", "मेन्यू देखें"],
["Confirmed", "पुष्टि हुई"],
["Preparing", "तैयार हो रहा है"],
["Ready", "तैयार"],
["Served", "परोसा गया"],
["NEW", "नया"],
["PREPARING", "तैयार हो रहा है"],
["READY", "तैयार"],
["SERVED", "परोसा गया"],
["CANCELLED", "रद्द"],
["PAID", "भुगतान हुआ"],
["UNPAID", "भुगतान बाकी"],
["Back to menu", "मेन्यू पर लौटें"],
["Order subtotal:", "ऑर्डर उप-योग:"],
["Payment:", "भुगतान:"],
["Final bill may include discounts or tax.", "अंतिम बिल में छूट या कर हो सकता है।"],
["● Live · Updated", "● लाइव · अपडेट"],
["Connection lost · Retrying…", "कनेक्शन टूटा · पुनः प्रयास…"],
["Connecting…", "कनेक्ट हो रहा है…"]
];
const dict=new Map(rows.map(r=>[r[0],r.slice(1)]));const langs=['hi'];let language='en';try{language=localStorage.getItem('tt_guest_language')||'en';}catch(_){}if(!['en',...langs].includes(language)){language='en';try{localStorage.setItem('tt_guest_language','en');}catch(_){}}
let items=[];const source=new WeakMap(),attrs=new WeakMap();
const select=document.createElement('select');select.id='guest-language';select.setAttribute('aria-label','Menu language');for(const [v,t] of [['en','English'],['hi','हिन्दी']])select.add(new Option(t,v));select.value=language;
const bar=document.createElement('div');bar.className='guest-language-bar';const label=document.createElement('label');label.htmlFor=select.id;label.textContent='🌐 Language';bar.append(label,select);root.prepend(bar);
const css=document.createElement('style');css.textContent='.guest-language-bar{display:flex;justify-content:flex-end;align-items:center;gap:10px;padding:10px 0;color:#214c3b}.guest-language-bar select{width:auto;max-width:100%;padding:9px 14px;border:1px solid #b8caba;border-radius:12px;background:#fff;color:#214c3b}.guest-language-bar label{font-weight:600;font-size:14px}.guest-language-bar{direction:ltr}';document.head.append(css);
function word(s){return dict.get(s)?.[langs.indexOf(language)]||s;}
function translate(s, parent){if(language==='en')return s;const core=s.trim();if(!core)return s;let out=word(core);if(out===core){
  // Dish names and descriptions are only translated in known display areas, never in data attributes.
  const item=items.find(x=>x.lang===language&&((parent.matches('h3,.bag-line b,.cu-dialog h2,.rec-item h3')&&x.original_name===core)||(parent.matches('.food-info > p')&&x.original_description===core)));
  if(item)out=parent.matches('.food-info > p')?item.description||core:item.name||core;
  if(parent.matches('.food-title small')){const [category,...rest]=core.split(' · ');out=[word(category),...rest.map(word)].join(' · ');}
  if(parent.closest('.cu-dialog')&&parent.matches('label span')){out=core.replace(/^([^ (·]+(?: [^ (·]+)*?)(?= \(| · |$)/,m=>word(m)).replace(' · Out of stock',' · '+word('Out of stock'));}
  if(parent.matches('.tr-items li span')){const m=core.match(/^(\d+ × )(.+?)( · .*)?$/);if(m){const x=items.find(x=>x.lang===language&&x.original_name===m[2]);if(x?.name)out=m[1]+x.name+(m[3]||'');}}
  if(parent.matches('.tr-total p,.tr-total strong,#tr-live,.cu-dialog h3')){for(const k of ['Order subtotal:','Payment:','UNPAID','PAID','Final bill may include discounts or tax.','● Live · Updated','Total:'])out=out.replace(k,word(k));}
 }
 return s.replace(core,()=>out);
}
function updateText(n){const p=n.parentElement;if(!p||p.closest('script,style,textarea,.guest-language-bar')||p.closest('#message,#tr-feedback')||p.matches('option:not([value])'))return;
 // Preserve arbitrary notes and raw server messages; only translate cart names, not customer-entered instructions.
 if(p.closest('.bag-line')&&!p.matches('.bag-line > div > b'))return;
 const prev=source.get(n);const raw=prev&&prev.last===n.nodeValue?prev.raw:n.nodeValue;const next=translate(raw,p);source.set(n,{raw,last:next});if(n.nodeValue!==next)n.nodeValue=next;
}
function scan(){document.documentElement.lang=language;root.dir='ltr';for(const d of document.querySelectorAll('.cu-dialog')){d.dir='ltr';d.lang=language;}
 const areas=[root,...document.querySelectorAll('.cu-dialog'),...Array.from(document.querySelectorAll('nav a')).filter(a=>['/','/track','/feedback'].includes(new URL(a.href,location.href).pathname))];
 for(const area of areas){const w=document.createTreeWalker(area,NodeFilter.SHOW_TEXT);while(w.nextNode())updateText(w.currentNode);for(const input of area.querySelectorAll('[placeholder]')){const old=attrs.get(input)||input.getAttribute('placeholder');attrs.set(input,old);const val=word(old);if(input.placeholder!==val)input.placeholder=val;}}
}
let pending=false;const queue=()=>{if(pending)return;pending=true;requestAnimationFrame(()=>{pending=false;scan();});};
const observer=new MutationObserver(queue);observer.observe(document.body,{subtree:true,childList:true,characterData:true});select.addEventListener('change',()=>{language=select.value;try{localStorage.setItem('tt_guest_language',language);}catch(_){}scan();});
scan();fetch('/api/customer/languages',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(d=>{if(Array.isArray(d.items))items=d.items;scan();}).catch(()=>{});
})();
