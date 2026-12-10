"""Keep one Razorpay checkout option visible and preserve test-only safety.
Run in Restaurant_OS_Premium with Flask stopped. No DB or backend changes.
"""
from pathlib import Path
from datetime import datetime
import shutil
import sys

ROOT = Path(__file__).resolve().parent
MARK = '<!-- PAYMENT_DROPDOWN_V3 -->'
OLD = '''<option>Cash</option>{% if inline_test_enabled %}<option value="OnlineUPI">UPI (QR test checkout)</option><option value="OnlineCard">Card (online test checkout)</option>{% endif %}<option value="UPI">UPI (offline confirmation)</option><option value="Card">Card (offline machine)</option>'''
NEW = '''<!-- PAYMENT_DROPDOWN_V3 -->
<option value="Cash">Cash</option>
<option value="UPI">UPI - Offline Confirmation</option>
<option value="DirectUPI" disabled>UPI - Online QR (Live setup required)</option>
<option value="Card">Card - POS Machine</option>
<option value="OnlineUPI" {% if not inline_test_enabled %}disabled{% endif %}>Razorpay - Online Payment (Test)</option>'''
HINT = '''<p class="pos-note">Direct UPI app scanning requires live QR API integration and is not yet enabled. {% if inline_test_enabled %}Razorpay Test generates one hosted checkout QR, not a direct UPI QR. Do not transfer real money.{% elif inline_problem %}Razorpay Test is unavailable: {{ inline_problem }}{% else %}To enable Razorpay Test, start Flask using the separate payment test database.{% endif %}</p>'''

def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Expected exactly one match: ' + old[:100])
    return text.replace(old, new, 1)

def patch(text):
    if MARK in text:
        return text
    if 'BILLING_INLINE_TEST_V1' not in text or 'id="inline-bill-form"' not in text:
        raise ValueError('Existing inline payment integration not found. No changes made.')
    text = once(text, OLD, NEW)
    text = once(text, NEW+'</select></label></div>', NEW+'</select></label></div>\n'+HINT)
    text = once(text, "const online=()=>['OnlineUPI','OnlineCard'].includes(method.value);", "const online=()=>method.value==='OnlineUPI';")
    text = once(text, "method.value==='OnlineUPI'?'Generate QR Code (Test Checkout)':method.value==='OnlineCard'?'Generate Card Test Checkout':'Record Payment & Generate Receipt'", "online()?'Generate Razorpay QR (Test)':'Record Payment & Generate Receipt'")
    return text

def main():
    p=ROOT/'templates/billing.html'
    tmp=None
    try:
        old=p.read_text(encoding='utf-8')
        new=patch(old)
        if new==old:
            print('Payment dropdown already updated. No changes.'); return 0
        backup=ROOT/('billing_dropdown_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.html')
        shutil.copy2(p,backup)
        tmp=p.with_name(p.name+'.dropdown.tmp')
        tmp.write_text(new,encoding='utf-8')
        tmp.replace(p)
        print('Payment dropdown updated successfully.')
        print('Backup:',backup.name)
        print('Direct UPI QR remains disabled until live integration is configured.')
        return 0
    except (OSError,ValueError) as exc:
        print('STOP:',exc); return 1
    finally:
        if tmp is not None and tmp.exists(): tmp.unlink()

if __name__=='__main__': sys.exit(main())
