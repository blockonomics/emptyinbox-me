"""Payment intent purchases, against a fake Blockonomics.

    cd api && python -m unittest test_payment_intents
"""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

# Before any app import: config reads these once.
_tmp = tempfile.mkdtemp()
os.environ['EMPTYINBOX_DB_URI'] = 'sqlite:///' + os.path.join(_tmp, 'test.db').replace('\\', '/')
os.environ['BLOCKONOMICS_CALLBACK_SECRET'] = 's3cret'
os.environ['BLOCKONOMICS_API_KEY'] = 'key'

from config import app, db
from db_models import BtcPaymentIntent, User
import reconcile
import tempmail_api  # registers every route

AUTH = {'Authorization': 'Bearer k1'}


class Response:
    def __init__(self, data, code=200):
        self.data, self.status_code, self.ok, self.text = data, code, code < 400, str(data)

    def json(self):
        return self.data


class FakeBlockonomics:
    """The parts of the v2 API that the app calls."""
    def __init__(self):
        self.intents, self.sats, self.down, self.refuse_quote = {}, 5000, False, False
        self.quotes = {}            # per intent, those with a payment

    def post(self, url, json=None, **kw):
        if self.down:
            raise ConnectionError('down')
        if url.endswith('/v2/payment_intents'):
            iid = f'pi_{len(self.intents) + 1}'
            self.intents[iid] = {'id': iid, 'amount': json['amount'], 'currency': json['currency'],
                                 'status': 'unpaid', 'due_amount': json['amount']}
            self.last_create = json
            return Response({'data': self.intents[iid]})
        if self.refuse_quote:
            return Response({'error': 1079}, 409)
        iid = url.rsplit('/', 1)[1]
        return Response({'data': {'address': f'bc1q{iid}', 'crypto': 'BTC', 'crypto_amount': str(self.sats),
                                  'expires_timestamp': int(time.time()) + 300}})

    def get(self, url, **kw):
        if self.down:
            raise ConnectionError('down')
        iid, _, sub = url.split('/v2/payment_intents/')[1].partition('/')
        if sub == 'payment_quotes':
            assert kw['params'] == {'filter': 'paid'}
            return Response({'data': self.quotes.get(iid, [])})
        return Response({'data': self.intents[iid]})

    def pay(self, iid, status, due='0.00', crypto='BTC', sats=5000):
        self.intents[iid].update(status=status, due_amount=due)
        self.quotes[iid] = [{'crypto': crypto, 'paid_crypto_amount': str(sats), 'txid': 'tx' + iid,
                             'status': 'unconfirmed' if status == 'processing' else 'confirmed'}]


class PaymentIntentTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeBlockonomics()
        for p in (mock.patch('payments.requests.post', self.api.post),
                  mock.patch('payments.requests.get', self.api.get),
                  mock.patch.dict(os.environ, {'INTENT_MATCH_CALLBACK': 'https://x/intent-callback'})):
            p.start()
            self.addCleanup(p.stop)
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        self.addCleanup(db.session.remove)
        assert _tmp.replace('\\', '/') in str(db.engine.url).replace('\\', '/')
        db.drop_all()
        db.create_all()
        db.session.add(User(user_id='u1', username='a', api_key='k1', inbox_quota=0))
        db.session.commit()
        self.http = app.test_client()

    def quote(self, usd=5, code=201):
        r = self.http.post('/payments/quote', json={'usd': usd}, headers=AUTH)
        self.assertEqual(r.status_code, code, r.data)
        return r.json

    def callback(self, iid='pi_1', secret='s3cret', code=200):
        r = self.http.get('/payments/intent-callback', query_string={'secret': secret, 'id': iid, 'status': 'paid'})
        self.assertEqual(r.status_code, code)

    def credits(self):
        db.session.expire_all()
        return db.session.get(User, 'u1').inbox_quota

    def row(self, iid='pi_1'):
        db.session.expire_all()
        return db.session.query(BtcPaymentIntent).filter_by(intent_id=iid).one()

    def age(self, **kw):
        for k, v in kw.items():
            setattr(self.row(), k, datetime.utcnow() - v)
        db.session.commit()

    def test_quote_shape(self):
        q = self.quote(5)
        self.assertEqual((q['quota'], q['address'], q['amount_satoshis']), (100, 'bc1qpi_1', 5000))
        self.assertEqual(q['bip21'], 'bitcoin:bc1qpi_1?amount=0.00005000')
        self.assertEqual(self.api.last_create['amount'], '5.00')
        public = self.http.get('/payments/pay/bc1qpi_1').json
        self.assertEqual(public['intent_id'], 'pi_1')
        self.assertFalse(public['expired'])

    def test_small_payment_credits_unconfirmed_and_only_once(self):
        self.quote(5)
        self.api.pay('pi_1', 'processing')
        self.callback(); self.callback()
        self.assertEqual(self.credits(), 100)
        self.assertFalse(self.row().settled)
        self.api.pay('pi_1', 'paid')
        self.callback(); self.callback()
        self.assertEqual(self.credits(), 100)
        self.assertTrue(self.row().settled)

    def test_failed_payment_is_not_counted(self):
        self.quote(5)
        self.api.pay('pi_1', 'processing', due='2.50', sats=2500)
        self.api.quotes['pi_1'].insert(0, {'crypto': 'BTC', 'paid_crypto_amount': '5000',
                                           'txid': 'dropped', 'status': 'failed'})
        self.callback()
        self.assertEqual((self.row().received_satoshis, self.row().txid), (2500, 'txpi_1'))

    def test_large_payment_waits_for_confirmation(self):
        self.assertIn('two confirmations', self.quote(40)['how_to_pay'])
        self.api.pay('pi_1', 'processing')
        self.callback()
        self.assertEqual(self.credits(), 0)
        self.api.pay('pi_1', 'paid')
        self.callback()
        self.assertEqual(self.credits(), 800)

    def test_unconfirmed_credit_does_not_stack_past_the_cap(self):
        self.quote(15); self.quote(6)
        for i in ('pi_1', 'pi_2'):
            self.api.pay(i, 'processing')
            self.callback(i)
        self.assertEqual(self.credits(), 300)

    def test_underpaid_then_topped_up(self):
        self.quote(5)
        self.api.pay('pi_1', 'processing', due='2.50', sats=2500)
        self.callback()
        self.api.pay('pi_1', 'underpaid', due='2.50', sats=2500)
        self.callback()
        self.assertEqual((self.credits(), self.row().received_satoshis), (0, 2500))
        self.api.pay('pi_1', 'paid')
        self.callback()
        self.assertEqual(self.credits(), 100)

    def test_sliver_short_is_forgiven(self):
        self.quote(5)
        self.api.pay('pi_1', 'underpaid', due='0.05')
        self.callback()
        self.assertEqual(self.credits(), 100)
        self.assertTrue(self.row().settled)

    def test_callback_claims_are_not_trusted(self):
        self.quote(5)
        self.callback()                      # says paid; the API says unpaid
        self.callback(secret='wrong', code=403)
        self.callback(iid='pi_unknown')
        self.assertEqual(self.credits(), 0)

    def test_non_btc_payment_and_wrong_amount_never_credit(self):
        self.quote(5)
        self.api.pay('pi_1', 'paid', crypto='USDT')
        self.callback()
        self.api.pay('pi_1', 'paid')
        self.api.intents['pi_1']['amount'] = '1.00'
        self.callback()
        self.assertEqual(self.credits(), 0)

    def test_provider_outage_asks_for_a_retry(self):
        self.quote(5)
        self.api.pay('pi_1', 'paid')
        self.api.down = True
        self.callback(code=500)
        self.api.down = False
        self.callback()
        self.assertEqual(self.credits(), 100)

    def test_quote_is_reused_and_repriced(self):
        self.quote(5)
        self.api.sats = 6000
        self.assertEqual(self.quote(5, 200)['amount_satoshis'], 5000)
        self.age(expires_at=timedelta(minutes=1))
        q = self.quote(5, 200)
        self.assertEqual((q['address'], q['amount_satoshis']), ('bc1qpi_1', 6000))
        self.age(expires_at=timedelta(minutes=1))
        self.api.refuse_quote = True
        self.quote(5, 409)
        self.assertEqual(len(self.api.intents), 1)

    def test_reconcile_recovers_a_missed_callback(self):
        self.quote(40)
        self.api.pay('pi_1', 'paid')
        self.assertEqual(reconcile.sync_intents(), set())
        self.assertEqual(self.credits(), 800)

    def test_reconcile_claws_back_then_recredits(self):
        self.quote(5)
        self.api.pay('pi_1', 'processing')
        self.callback()
        self.age(credited_at=timedelta(hours=7))
        self.api.down = True                 # state unknown: leave it alone
        reconcile.revoke_stale_credits(skip_intents=reconcile.sync_intents())
        self.assertEqual(self.credits(), 100)
        self.api.down = False
        reconcile.revoke_stale_credits(skip_intents=reconcile.sync_intents())
        self.assertEqual(self.credits(), 0)
        self.api.pay('pi_1', 'paid')
        self.callback(); self.callback()
        self.assertEqual(self.credits(), 100)

    def new_inbox(self, code=201):
        r = self.http.post('/inbox?format=json', headers=AUTH)
        self.assertEqual(r.status_code, code, r.data)
        return r.json

    def give(self, n):
        db.session.get(User, 'u1').inbox_quota = n
        db.session.commit()

    def test_inboxes_last_30_days_free_or_bought(self):
        self.give(1)
        free = self.new_inbox()
        body = self.new_inbox(402)
        self.assertEqual(body['pricing'], '$5 for 100 inboxes')
        self.assertNotIn('credit', body['message'] + body['pricing'] + body['what_you_get'])
        self.quote(5)
        self.api.pay('pi_1', 'paid')
        self.callback()
        for got in (free, self.new_inbox()):
            left = datetime.fromisoformat(got['expires_at'][:-1]) - datetime.utcnow()
            self.assertEqual(round(left.total_seconds() / 86400), 30)

    def test_one_price_listed_and_old_ids_still_work(self):
        listed = self.http.get('/payments/bundles').json
        self.assertEqual(listed['bundles'], [{'id': 'starter', 'quota': 100, 'usd': 5}])
        for body, quota in (({}, 100), ({'bundle': 'bulk'}, 800), ({'usd': 1}, 20)):
            r = self.http.post('/payments/quote', json=body, headers=AUTH)
            self.assertEqual((r.status_code, r.json['quota']), (201, quota))

    def test_flag_off_keeps_address_quotes(self):
        with mock.patch.dict(os.environ, {'INTENT_MATCH_CALLBACK': ''}), \
                mock.patch('payments.btc_price_usd', return_value=100000.0), \
                mock.patch('payments.new_btc_address', return_value='bc1qold'):
            q = self.quote(5)
        self.assertEqual((q['address'], self.api.intents), ('bc1qold', {}))
        cb = {'secret': 's3cret', 'txid': 't', 'addr': 'bc1qold', 'value': 5000, 'status': 0}
        for _ in range(2):                   # still honoured after the switch
            self.assertEqual(self.http.get('/payments/callback', query_string=cb).status_code, 200)
        self.assertEqual(self.credits(), 100)


if __name__ == '__main__':
    unittest.main()
