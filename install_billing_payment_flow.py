"""Inline hosted TEST checkout in Smart Billing. Stop Flask before running."""
from pathlib import Path
from datetime import datetime
import shutil
import sys

ROOT = Path(__file__).resolve().parent
MARK = 'BILLING_INLINE_TEST_V1'

def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError('Expected exactly one match: ' + old[:110])
    return s.replace(old, new, 1)

CONTEXT = '''    # BILLING_INLINE_TEST_V1
    @app.context_processor
    def inline_billing_context():
        if request.endpoint != 'billing_page':
            return {}
        result = dict(inline_test_enabled=False, inline_pending=[], inline_other_pending=[], inline_problem='', inline_token='')
        with db() as c:
            if not test_database(c):
                return result
            result['inline_token'] = session.setdefault('rz_test_csrf', secrets.token_urlsafe(32))
            tables = c.execute('SELECT label FROM tables ORDER BY id').fetchall()
            table = request.args.get('table') or (tables[0]['label'] if tables else '')
            try:
                credentials()
                result['inline_test_enabled'] = True
            except PaymentError as e:
                result['inline_problem'] = str(e)
            for row in c.execute("SELECT * FROM rz_test_links WHERE state='PENDING' ORDER BY created_at DESC"):
                r = dict(row)
                if valid_url(r['short_url']):
                    r['qr'] = qr_data(r['short_url'])
                result['inline_pending' if r['table_label'] == table else 'inline_other_pending'].append(r)
        return result

    def payment_return(**kw):
        endpoint = 'billing_page' if request.form.get('inline_billing') == 'yes' else 'payments_page'
        return url_for(endpoint, **kw)

'''
PANEL = '''{% if request.args.get('notice') %}<p class="pos-note" role="status">{{ request.args.get('notice') }}</p>{% endif %}
{% if inline_problem %}<p class="pos-error" role="alert">{{ inline_problem }}</p>{% endif %}
{% if inline_pending %}
<section class="pos-card" style="background:#f5f8f1">
  <h2>Pending online payment · Test Mode</h2>
  <p class="pos-note">This bill is locked. Verify or cancel the existing test checkout before accepting another payment. Do not transfer real money.</p>
  {% for p in inline_pending %}
  <article style="border-top:1px solid #dfe8df;padding:16px 0">
    <h3>Table {{ p.table_label }} · ₹{{ p.grand_total }} · PENDING</h3>
    {% if p.qr %}
    <img src="{{ p.qr }}" width="220" height="220" style="max-width:100%;height:auto;display:block;margin:14px auto" alt="Hosted Razorpay test checkout QR">
    <p class="pos-note">Scan using your phone camera to open the hosted test checkout. This is not a direct UPI app QR.</p>
    <a class="pos-btn" href="{{ p.short_url }}" target="_blank" rel="noopener noreferrer">Open test checkout</a>
    {% endif %}
    <div class="pos-actions" style="margin-top:12px">
      <form method="post" action="{{ url_for('payments_check',ref=p.ref) }}">
        <input type="hidden" name="csrf" value="{{ inline_token }}"><input type="hidden" name="inline_billing" value="yes">
        <button name="action" value="verify">Verify payment &amp; generate receipt</button>
      </form>
      <form method="post" action="{{ url_for('payments_check',ref=p.ref) }}" onsubmit="return confirm('Cancel this unpaid test checkout?')">
        <input type="hidden" name="csrf" value="{{ inline_token }}"><input type="hidden" name="inline_billing" value="yes">
        <button name="action" value="cancel" style="background:#8b4335">Cancel / release unpaid bill</button>
      </form>
    </div>
  </article>
  {% endfor %}
</section>
{% endif %}
{% if inline_other_pending %}<p class="pos-note">Pending payments on other tables: {% for p in inline_other_pending %}<a href="{{ url_for('billing_page',table=p.table_label) }}">{{ p.table_label }}</a>{% if not loop.last %}, {% endif %}{% endfor %}</p>{% endif %}
'''
SCRIPT = '''<script>
(()=>{
  const form=document.getElementById('inline-bill-form');if(!form)return;
  const method=form.elements.payment, confirmBox=form.elements.confirmed;
  const button=document.getElementById('inline-pay-button'), label=document.getElementById('inline-confirm-label');
  const info=document.getElementById('inline-payment-info'), points=form.elements.loyalty_points;
  const preview=document.getElementById('loyalty-preview');
  const online=()=>['OnlineUPI','OnlineCard'].includes(method.value);
  function update(){
    const active=online();
    form.action=active?form.dataset.onlineAction:form.dataset.manualAction;
    confirmBox.disabled=active;confirmBox.required=!active;
    if(active)confirmBox.checked=false;
    label.hidden=active;label.style.display=active?'none':'';
    button.textContent=method.value==='OnlineUPI'?'Generate QR Code (Test Checkout)':method.value==='OnlineCard'?'Generate Card Test Checkout':'Record Payment & Generate Receipt';
    info.textContent=active?'Test checkout only. QR opens a hosted checkout, not a direct UPI app. Rewards earning is supported; redemption requires offline billing. Receipt follows verified payment.':'Confirm actual payment before recording it.';
  }
  method.addEventListener('change',update);update();
  form.addEventListener('submit',e=>{
    update();
    if(!online())return;
    if(Number(points.value)!==0){e.preventDefault();info.textContent='Online test checkout does not redeem points. Set points to zero or choose an offline method.';return;}
    if(!preview.value){e.preventDefault();info.textContent='Review bill total first.';return;}
    form.elements.preview.value=preview.value;
  });
})();
</script>
'''

def patch(p,h):
    if MARK not in p:
        p=once(p,"    @app.get('/payments')",CONTEXT+"    @app.get('/payments')")
        p=once(p,"request.form.get('csrf','')): abort(403)","request.form.get('rz_csrf',request.form.get('csrf',''))): abort(403)")
        # Only redirect the existing payment actions, not the recovery dashboard itself.
        if p.count("url_for('payments_page',table=table,") != 6:
            raise ValueError('Payment redirect anchors differ from supplied addon.')
        p=p.replace("url_for('payments_page',table=table,","payment_return(table=table,")
    if MARK not in h:
        h=once(h,' <a class="pos-btn" href="/payments">Online Payments (Test)</a>','')
        h=once(h,'{% if lines %}', '<!-- BILLING_INLINE_TEST_V1 -->\n'+PANEL+'\n{% if inline_pending %}<p>Resolve the pending online bill above before preparing another bill for this table.</p>{% elif lines %}')
        h=once(h,'''<form method="post" action="{{ url_for('billing_finalize') }}">''','''<form method="post" id="inline-bill-form" action="{{ url_for('billing_finalize') }}" data-manual-action="{{ url_for('billing_finalize') }}" data-online-action="{{ url_for('payments_create') }}" autocomplete="off">
<input type="hidden" name="inline_billing" value="yes"><input type="hidden" name="rz_csrf" value="{{ inline_token }}"><input type="hidden" name="preview" value="">''')
        h=once(h,'<option>Cash</option><option>UPI</option><option>Card</option>','''<option>Cash</option>{% if inline_test_enabled %}<option value="OnlineUPI">UPI (QR test checkout)</option><option value="OnlineCard">Card (online test checkout)</option>{% endif %}<option value="UPI">UPI (offline confirmation)</option><option value="Card">Card (offline machine)</option>''')
        h=once(h,'<label class="pos-confirm"><input type="checkbox" name="confirmed" value="yes" required> I confirm that payment has been received.</label><button type="submit">Record Payment &amp; Generate Receipt</button>', '''<p id="inline-payment-info" class="pos-note" role="status"></p><label class="pos-confirm" id="inline-confirm-label"><input type="checkbox" name="confirmed" value="yes" required> I confirm that payment has been received.</label><button id="inline-pay-button" type="submit">Record Payment &amp; Generate Receipt</button>''')
        h=once(h,'Tax defaults to zero; enter only the rate applicable to your business. Payment is recorded manually, not processed online.','Tax defaults to zero; enter only the rate applicable to your business. Online checkout is available only in the isolated test database.')
        i=h.rfind('{% endblock %}')
        if i<0: raise ValueError('Scripts block missing')
        h=h[:i]+SCRIPT+h[i:]
    compile(p,'payments.py','exec')
    return p,h

def main():
    paths=[ROOT/'payments.py',ROOT/'templates/billing.html']; backup=None; written=[]
    try:
        old=[x.read_text(encoding='utf-8') for x in paths];new=patch(*old)
        if list(new)==old: print('Already installed. No changes.');return 0
        backup=ROOT/('billing_flow_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
        for path in paths:
            dest=backup/path.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
        for path,content in zip(paths,new):
            written.append(path);path.write_text(content,encoding='utf-8')
        print('Inline test payment flow installed. Backup:',backup.name);return 0
    except (OSError,ValueError,SyntaxError) as e:
        if backup:
            for path in written: shutil.copy2(backup/path.relative_to(ROOT),path)
        print('STOP:',e);return 1
if __name__=='__main__':sys.exit(main())
