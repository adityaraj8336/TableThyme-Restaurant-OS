"""Combined Thyme Rewards installer and mobile lookup / WhatsApp upgrade.
Run with Flask stopped. Original loyalty.py and templates must be present.
No database data is modified by this installer.
"""
from pathlib import Path
from datetime import datetime
import re, shutil, sys

ROOT = Path(__file__).resolve().parent

def replace(s, old, new):
    if s.count(old)!=1: raise ValueError('Unexpected existing code: '+old[:90])
    return s.replace(old,new,1)

def patch_install(a,b,p,h):
    if 'register_loyalty(app, db, login_required)' not in a:
        matches=list(re.finditer(r'''(?m)^if __name__\s*==\s*['"]__main__['"]\s*:''',a))
        if len(matches)!=1: raise ValueError('Expected one server start block in app.py')
        i=matches[0].start();a=a[:i]+'from loyalty import register_loyalty\nregister_loyalty(app, db, login_required)\n\n'+a[i:]
    if 'href="/loyalty/admin"' not in b:
        pattern=r'''{%\s*if\s+session\.get\(['"]role['"]\)\s*==\s*['"]owner['"]\s*%}(?:(?!{%\s*endif\s*%}).)*?<a\b[^>]*href=['"]/dashboard['"][^>]*>.*?</a>'''
        m=re.search(pattern,b,re.S)
        if not m: raise ValueError('Owner navigation not found')
        i=m.end();b=b[:i]+' <a href="/loyalty/admin">Rewards Studio</a>'+b[i:]
    if 'href="/loyalty"' not in b:
        m=re.search(r'''<a\b[^>]*href=['"]/track['"][^>]*>.*?</a>''',b,re.S)
        if not m: raise ValueError('Tracking navigation not found')
        i=m.end();b=b[:i]+' <a href="/loyalty">Rewards</a>'+b[i:]
    if '# LOYALTY_POS_V1' not in p:
        p=replace(p,'CENT = Decimal', 'from loyalty import prepare_reward, record_reward, rules\n# LOYALTY_POS_V1\n\nCENT = Decimal')
        p=replace(p,"history = c.execute('SELECT * FROM pos_invoices ORDER BY id DESC LIMIT 100').fetchall()", "history = c.execute('SELECT * FROM pos_invoices ORDER BY id DESC LIMIT 100').fetchall()\n            reward_rules = rules(c)")
        p=replace(p,"token=token, error=request.args.get('error',''))", "token=token, reward_rules=reward_rules, error=request.args.get('error',''))")
        p=replace(p,'                sub, reduction, gst, grand = totals(lines, discount, tax)', '''                sub, reduction, gst, grand = totals(lines, discount, tax)
                member, reward_discount, points = prepare_reward(c, request.form, sub - reduction)
                reduction += reward_discount
                gst = amount((sub - reduction) * tax / 100)
                grand = sub - reduction + gst
                if member is not None and request.form.get('loyalty_preview') != str(grand):
                    raise ValueError('Bill or reward rules changed. Review the amount before recording payment.')''')
        p=replace(p,"                c.executemany(\"UPDATE orders SET payment_status='PAID' WHERE id=?\",[(i,) for i in ids])", "                c.executemany(\"UPDATE orders SET payment_status='PAID' WHERE id=?\",[(i,) for i in ids])\n                record_reward(c, iid, member, points, reward_discount, sub - reduction)")
        p=replace(p,'        except sqlite3.IntegrityError:', '        except ValueError as e:\n            return fail(str(e))\n        except sqlite3.IntegrityError:')
        p=replace(p,"f\"Discount ({invoice['discount_rate']}%): -₹{invoice['discount_amount']}\"", "f\"Total discount (including rewards if used): -₹{invoice['discount_amount']}\"")
    if 'id="loyalty-points"' not in h:
        h=replace(h,'Discount ({{ invoice.discount_rate }}%):','Total discount (including rewards if used):')
        h=replace(h,'<div class="pos-total" id="pos-totals"', '''<div class="pos-card" style="background:#f5f8f1"><h3>Thyme Rewards (optional)</h3><p class="pos-note">Enter a member's private code with their permission. Leave blank for ordinary bills. {{ reward_rules.redeem_rate }} points = ₹1; maximum reward discount {{ reward_rules.cap }}% after regular discount. Check the member balance before recording payment.</p><div class="pos-fields"><label>Private membership code<input type="password" name="loyalty_code" maxlength="24" autocomplete="off"></label><label>Points to redeem<input id="loyalty-points" name="loyalty_points" type="number" min="0" max="100000000" step="{{ reward_rules.redeem_rate }}" value="0" required data-rate="{{ reward_rules.redeem_rate }}" data-cap="{{ reward_rules.cap }}"></label></div><input type="hidden" id="loyalty-preview" name="loyalty_preview"><p id="loyalty-error" role="status" class="pos-error"></p></div>
<div class="pos-total" id="pos-totals"''')
        h=replace(h,"const gst=Math.floor(((cents-discount)*Math.round(Number(t.value)*100)+5000)/10000);", "const p=document.getElementById('loyalty-points'),rate=Number(p.dataset.rate),points=Number(p.value),reward=points/rate*100;const valid=p.validity.valid&&Number.isInteger(points)&&points%rate===0&&reward<=(cents-discount)*Number(p.dataset.cap)/100;document.getElementById('loyalty-error').textContent=valid?'':'Invalid reward amount or cap exceeded.';p.setCustomValidity('');if(!valid){p.setCustomValidity('Check reward points and discount limit.');document.getElementById('loyalty-preview').value='';return;}const gst=Math.floor(((cents-discount-reward)*Math.round(Number(t.value)*100)+5000)/10000);document.getElementById('loyalty-preview').value=fmt(cents-discount-reward+gst);")
        # Clear prior custom error before evaluating validity on each change.
        h=replace(h,"const valid=p.validity.valid", "p.setCustomValidity('');const valid=p.validity.valid")
        h=replace(h,'Tax: ₹${fmt(gst)}<br><strong>Grand total: ₹${fmt(cents-discount+gst)}', 'Rewards: −₹${fmt(reward)}<br>Tax: ₹${fmt(gst)}<br><strong>Grand total: ₹${fmt(cents-discount-reward+gst)}')
        h=replace(h,"t.addEventListener('input',update);update();", "t.addEventListener('input',update);document.getElementById('loyalty-points').addEventListener('input',update);update();")
    compile(a,'app.py','exec');compile(p,'billing.py','exec');return a,b,p,h


def patch_upgrade(p, a, b, m):
    if '# THYME_LOYALTY_PHONE_V2' not in p:
        p = replace(p, 'import hashlib, re, secrets', 'import hashlib, re, secrets\nfrom urllib.parse import urlencode\n# THYME_LOYALTY_PHONE_V2')
        p = replace(p, 'from flask import abort,', 'from flask import jsonify, abort,')
        p = replace(p, 'def prepare_reward(c, form, net):', '''def normalize_phone(raw):
    phone = re.sub(r'[\\s()-]', '', str(raw))
    if phone.startswith('+91'): phone = phone[3:]
    elif len(phone)==12 and phone.startswith('91'): phone=phone[2:]
    return phone if re.fullmatch(r'[6-9][0-9]{9}', phone) else None

def prepare_reward(c, form, net):''')
        start=p.index('    if not code:\n',p.index('def prepare_reward'))
        end=p.index('    r=rules(c); rate=',start)
        p=p[:start]+'''    phone_raw=form.get('loyalty_phone','').strip()
    m=None
    if phone_raw:
        phone=normalize_phone(phone_raw)
        if not phone or form.get('loyalty_consent')!='yes':
            raise ValueError('Enter a valid member mobile number and confirm customer consent.')
        m=c.execute('SELECT * FROM loyalty_members WHERE phone=? AND active=1',(phone,)).fetchone()
        if not m: raise ValueError('No active member for this number. Clear the number for an ordinary bill.')
    if code:
        if not re.fullmatch(r'[A-Za-z0-9_-]{24}',code): raise ValueError('Invalid membership code.')
        by_code=c.execute('SELECT * FROM loyalty_members WHERE code_hash=? AND active=1',(digest(code),)).fetchone()
        if not by_code or (m is not None and m['id']!=by_code['id']):
            raise ValueError('Invalid code or code does not match the mobile number.')
        m=by_code
    if pts and not code: raise ValueError('Private membership code required to redeem points.')
    if m is None: return None, Decimal('0.00'), 0
'''+p[end:]
        p=replace(p,"message=''; code=''; error=''", "message=''; code=''; error=''; share_url=''")
        p=replace(p,"                        message='Member enrolled. Give the private code directly to the member; it is shown only once.'",'''                        message='Member enrolled. Give the private code directly to the member; it is shown only once.'
                        text='TABLE & THYME | Thyme Rewards\\nWelcome! Your private membership code: '+code+'\\nKeep it safe. Use it to view or redeem points. Do not share with anyone except authorized restaurant staff when redeeming.'
                        share_url='https://wa.me/91'+phone+'?'+urlencode({'text':text})''')
        p=replace(p,'message=message,code=code,error=error)', 'message=message,code=code,error=error,share_url=share_url)')
        p=replace(p,"    @app.route('/loyalty',methods=['GET','POST'])",'''    @app.post('/loyalty/admin/lookup')
    @login_required('owner')
    def loyalty_lookup():
        data=request.get_json(silent=True)
        csrf=session.get('billing_csrf','')
        if not isinstance(data,dict) or not csrf or not secrets.compare_digest(csrf,str(data.get('csrf',''))): abort(403)
        phone=normalize_phone(data.get('phone',''))
        if not phone or data.get('consent') is not True:
            return jsonify(error='Valid phone and customer consent required.'),400
        with db() as c:
            m=c.execute('SELECT points,earned FROM loyalty_members WHERE phone=? AND active=1',(phone,)).fetchone()
            r=rules(c)
        response=jsonify(found=False) if m is None else jsonify(found=True,points=m['points'],tier='Platinum' if m['earned']>=1500 else 'Gold' if m['earned']>=500 else 'Silver',value=m['points']//r['redeem_rate'])
        response.headers['Cache-Control']='no-store'
        return response

    @app.route('/loyalty',methods=['GET','POST'])''')
    if 'id="loyalty-whatsapp-v2"' not in a:
        a=replace(a,'<p><code>{{ code }}</code></p>', '''<p><code>{{ code }}</code></p>{% if share_url %}<p><a id="loyalty-whatsapp-v2" href="{{ share_url }}" target="_blank" rel="noopener noreferrer" style="display:inline-block;background:#197547;color:white;border-radius:9px;padding:11px 15px;text-decoration:none" onclick="return confirm('Has the customer requested their private membership code on WhatsApp? Verify the number before sending.')">Send code via WhatsApp</a></p><small>Opens a message to the enrolled mobile number. Staff must press Send. Share only with the member.</small>{% endif %}''')
    if 'id="loyalty-phone-v2"' not in b:
        anchor='<label>Private membership code<input type="password" name="loyalty_code" maxlength="24" autocomplete="off"></label>'
        b=replace(b,anchor,'''<label>Member mobile (optional)<input id="loyalty-phone-v2" type="tel" name="loyalty_phone" maxlength="20" autocomplete="off" placeholder="10-digit mobile"></label><label style="display:flex;align-items:center;gap:6px"><input id="loyalty-consent-v2" type="checkbox" name="loyalty_consent" value="yes" style="width:18px;height:18px"> Member agrees to look up and credit rewards</label><label>Private membership code (required to redeem points)<input type="password" name="loyalty_code" maxlength="24" autocomplete="off"></label>''')
        b=replace(b,'<p id="loyalty-error"', '''<p id="loyalty-lookup-status" role="status" aria-live="polite" class="pos-note">Enter a member number to see available rewards.</p><p id="loyalty-error"''')
        b=replace(b,'Enter a member\'s private code with their permission. Leave blank for ordinary bills.', 'With consent, enter the member mobile to earn points. Private code is needed to redeem points. Leave both blank for ordinary bills.')
        i=b.rfind('{% endblock %}')
        if i<0: raise ValueError('Billing scripts block missing')
        b=b[:i]+'''<script>
(()=>{
 const phone=document.getElementById('loyalty-phone-v2');if(!phone)return;
 const form=phone.closest('form'), consent=document.getElementById('loyalty-consent-v2'), status=document.getElementById('loyalty-lookup-status'), code=form.elements.loyalty_code, points=form.elements.loyalty_points;
 let timer, seq=0, verified=false;
 function normalized(){let v=phone.value.trim().replace(/[\\s()-]/g,'');if(v.startsWith('+91'))v=v.slice(3);else if(v.length===12&&v.startsWith('91'))v=v.slice(2);return /^[6-9][0-9]{9}$/.test(v)?v:'';}
 async function lookup(n,run){
   try{const r=await fetch('/loyalty/admin/lookup',{method:'POST',headers:{'Content-Type':'application/json'},cache:'no-store',body:JSON.stringify({phone:n,consent:true,csrf:form.elements.csrf.value})});const d=await r.json();if(run!==seq)return;if(!r.ok)throw Error(d.error||'Lookup failed');verified=d.found===true;status.textContent=verified?'Member found · '+d.tier+' · '+d.points+' points · ₹'+d.value+' reward value (bill limit applies).':'No active member found. Clear the number for an ordinary bill.';}
   catch(e){if(run===seq)status.textContent='Lookup failed. Try again or use the private code without a phone number.';}
 }
 function changed(){clearTimeout(timer);seq++;verified=false;code.value='';points.value='0';points.dispatchEvent(new Event('input'));if(!phone.value.trim()){status.textContent='Optional. Leave blank for ordinary bills or use the private code.';return;}const n=normalized();if(!n){status.textContent='Enter a valid 10-digit mobile number.';return;}if(!consent.checked){status.textContent='Confirm customer consent to look up rewards.';return;}status.textContent='Checking membership…';const run=seq;timer=setTimeout(()=>lookup(n,run),350);}
 phone.addEventListener('input',changed);consent.addEventListener('change',changed);
 form.addEventListener('submit',e=>{if(phone.value.trim()&&(!consent.checked||!verified)){e.preventDefault();status.textContent='Confirm consent and wait for a successful member lookup, or clear the number.';}else if(Number(points.value)>0&&!code.value.trim()){e.preventDefault();status.textContent='Enter the customer private code to redeem points.';code.focus();}});
})();
</script>
'''+b[i:]
    if 'id="thyme-rewards-entry-v2"' not in m:
        anchor='<div class="section-head">'
        m=replace(m,anchor,'''<div id="thyme-rewards-entry-v2" style="margin:16px 0;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:#eef5e9;padding:14px 18px;border-radius:14px;color:#214c3b"><span><b>✦ Thyme Rewards / रिवॉर्ड्स</b><br><small>Earn points on paid bills / बिल पर अंक कमाएँ</small></span><a href="/loyalty" style="background:#214c3b;color:white;padding:10px 15px;border-radius:9px;text-decoration:none">Check points / अंक देखें</a></div>
<div class="section-head">''')
    compile(p,'loyalty.py','exec')
    return p,a,b,m


def main():
    names = ('app.py', 'templates/base.html', 'billing.py', 'templates/billing.html',
             'loyalty.py', 'templates/loyalty_admin.html', 'templates/menu.html')
    paths = [ROOT / n for n in names]
    backup = None
    written = []
    try:
        for path in [*paths, ROOT / 'templates/loyalty_guest.html']:
            if not path.is_file() or not path.stat().st_size:
                raise ValueError('Missing or empty: ' + str(path.relative_to(ROOT)))
        old = [p.read_text(encoding='utf-8') for p in paths]
        app, base, billing, bill_html = patch_install(*old[:4])
        loyalty, admin, bill_html, menu = patch_upgrade(old[4], old[5], bill_html, old[6])
        new = [app, base, billing, bill_html, loyalty, admin, menu]
        for name, code in zip(names, new):
            if name.endswith('.py'):
                compile(code, name, 'exec')
        changes = [(p, s) for p, s, original in zip(paths, new, old) if s != original]
        if not changes:
            print('Already installed and upgraded. No changes.')
            return 0
        backup = ROOT / ('loyalty_complete_backup_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
        backup.mkdir()
        for p, _ in changes:
            dest = backup / p.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
        for p, s in changes:
            written.append(p)
            p.write_text(s, encoding='utf-8')
        print('Loyalty installation and upgrade complete. Backup:', backup.name)
        return 0
    except (OSError, ValueError, SyntaxError) as e:
        if backup:
            for p in written:
                shutil.copy2(backup / p.relative_to(ROOT), p)
        print('STOP:', e)
        return 1

if __name__ == '__main__':
    sys.exit(main())
