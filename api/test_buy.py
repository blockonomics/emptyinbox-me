"""POST /buy, waiting for mail, and the MCP endpoint, against a fake Blockonomics.

    cd api && python -m unittest test_buy
"""
import base64
import json
import os
import threading
import time
import unittest
from unittest import mock

import test_payment_intents as base     # sets the environment before any app import
from config import app, db
from db_models import BtcPaymentIntent, Inbox, Message, UsdtOrder, User
import buy
import waiting

os.environ['SECRET'] = 'mail'


class Base(unittest.TestCase):
    def setUp(self):
        self.api = base.FakeBlockonomics()
        for p in (mock.patch('payments.requests.post', self.api.post),
                  mock.patch('payments.requests.get', self.api.get),
                  mock.patch('buy.MAX_WAIT_SECONDS', 0),
                  mock.patch('waiting.POLL_SECONDS', 0.05),
                  mock.patch('tempmail_api.DOMAIN', 'emptyinbox.me'),
                  mock.patch.dict(os.environ, {'INTENT_MATCH_CALLBACK': 'https://x/intent-callback'})):
            p.start()
            self.addCleanup(p.stop)
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        self.addCleanup(db.session.remove)
        assert base._tmp.replace('\\', '/') in str(db.engine.url).replace('\\', '/')
        db.drop_all()
        db.create_all()
        self.http = app.test_client()

    def buy(self, body=None, key=None, ip='9.9.9.9', **headers):
        headers = {'X-Real-IP': ip, **{k.replace('_', '-'): v for k, v in headers.items()}}
        if key:
            headers['Authorization'] = f'Bearer {key}'
        return self.http.post('/buy', json=body or {}, headers=headers)

    def paid(self, iid='pi_1', status='processing', **kw):
        self.api.pay(iid, status, **kw)
        r = self.http.get(f'/payments/intent-callback?secret=s3cret&id={iid}')
        self.assertEqual(r.status_code, 200)

    def mail(self, to, subject='Your code is 482910', text='Your verification code is 482910.'):
        with app.app_context():
            r = app.test_client().post('/email', headers={'Authorization': 'Bearer mail'}, json={
                'sender': 'a@b.c', 'recipients': [to], 'headers': {'Subject': subject, 'From': 'A <a@b.c>'},
                'text_body': text})
            self.assertEqual(r.status_code, 201)

    def new_inbox(self):
        key = self.http.post('/auth/register', json={}, headers={'X-Real-IP': '8.8.8.8'}).json['api_key']
        address = self.http.post('/inbox', headers={'Authorization': f'Bearer {key}'}).get_data(as_text=True)
        return key, address


class BuyTest(Base):
    def test_whole_purchase_without_an_account(self):
        r = self.buy({'usd': 1})
        self.assertEqual(r.status_code, 402)
        key, order = r.json['api_key'], r.json['order']
        self.assertEqual((r.json['usd'], r.json['inboxes']), (1, 20))
        self.assertEqual(r.json['pay']['address'], order)
        self.assertIn('pay.html?address=' + order, r.json['pay']['pay_url'])
        self.assertEqual(r.json['then']['body'], {'order': order})

        auth = {'Authorization': f'Bearer {key}'}
        self.assertEqual(self.http.post('/inbox', headers=auth).status_code, 402)  # nothing yet
        again = self.buy({'order': order}, key)
        self.assertEqual((again.status_code, again.json['payment_status']), (402, 'not_seen'))
        self.assertEqual(again.json['order'], order)

        self.paid()
        done = self.buy({'order': order}, key)
        self.assertEqual(done.status_code, 200)
        self.assertEqual((done.json['inboxes_added'], done.json['inbox_quota']), (20, 20))
        self.assertEqual(self.http.post('/inbox', headers=auth).status_code, 201)
        # Asking for the receipt again neither charges nor credits.
        self.assertEqual(self.buy({'order': order}, key).json['inbox_quota'], 19)
        self.assertEqual(len(self.api.intents), 1)

    def test_retry_returns_as_soon_as_payment_lands(self):
        r = self.buy()
        with mock.patch('buy.MAX_WAIT_SECONDS', 5):
            timer = threading.Timer(0.4, lambda: self._pay_in_thread())
            timer.start()
            started = time.monotonic()
            uid = db.session.query(User.user_id).scalar()
            with app.test_request_context(headers={'X-Real-IP': '9.9.9.9'}):
                _, code = buy.collect_order(uid, r.json['order'], wait=5)
            timer.join()
        self.assertEqual(code, 200)
        self.assertLess(time.monotonic() - started, 3)

    def _pay_in_thread(self):
        with app.app_context():
            self.api.pay('pi_1', 'processing')
            app.test_client().get('/payments/intent-callback?secret=s3cret&id=pi_1')

    def test_underpayment_is_not_credited(self):
        r = self.buy()
        self.paid(due='2.00', sats=3000)
        again = self.buy({'order': r.json['order']}, r.json['api_key'])
        self.assertEqual((again.status_code, again.json['payment_status']), (402, 'seen'))
        self.assertIn('Do not pay again', again.json['message'])

    def test_order_belongs_to_its_key(self):
        a, b = self.buy().json, self.buy(ip='7.7.7.7').json
        self.assertEqual(self.buy({'order': a['order']}, b['api_key']).status_code, 404)
        self.assertEqual(self.buy({'order': a['order']}).status_code, 401)
        self.assertEqual(self.buy({'order': a['order']}, 'nope').status_code, 401)

    def test_unknown_key_opens_no_second_account(self):
        self.assertEqual(self.buy({'usd': 5}, 'typo').status_code, 401)
        self.assertEqual(db.session.query(User).count(), 0)

    def test_existing_account_is_credited(self):
        db.session.add(User(user_id='u1', username='a', api_key='k1', inbox_quota=3))
        db.session.commit()
        r = self.buy({'usd': 5}, 'k1')
        self.assertEqual(r.json['api_key'], 'k1')
        self.assertEqual(self.buy({'usd': 5}, 'k1').json['order'], r.json['order'])
        self.paid()
        self.assertEqual(self.buy({'order': r.json['order']}, 'k1').json['inbox_quota'], 103)

    def test_bad_requests(self):
        for body in ({'usd': 0}, {'usd': 101}, {'usd': 1.5}, {'usd': True}, {'currency': 'DOGE'},
                     {'bundle': 'x'}):
            self.assertEqual(self.buy(body).status_code, 400, body)
        self.assertEqual(self.http.post('/buy', json=[1], headers={'X-Real-IP': '9.9.9.9'}).status_code, 402)
        self.assertEqual(self.buy(PAYMENT_SIGNATURE='junk').status_code, 400)
        self.assertEqual(self.buy(PAYMENT_SIGNATURE=buy.b64_json([])).status_code, 400)

    def test_failed_quote_leaves_no_account(self):
        self.api.down = True
        self.assertEqual(self.buy().status_code, 502)
        self.assertEqual(db.session.query(User).count(), 0)

    def test_orders_without_account_are_bounded(self):
        codes = [self.buy(ip=f'9.9.9.{i}').status_code for i in range(7)]
        self.assertEqual(codes, [402] * 5 + [429] * 2)
        self.assertEqual(self.buy(ip='5.5.5.5').status_code, 402)
        with mock.patch('buy.BUY_NEW_PER_DAY', 6):
            self.assertEqual(self.buy(ip='4.4.4.4').status_code, 429)

    def test_usdt(self):
        r = self.buy({'usd': 5, 'currency': 'usdt'})
        self.assertEqual(r.status_code, 402)
        pay, key, order = r.json['pay'], r.json['api_key'], r.json['order']
        micro = db.session.query(UsdtOrder.expected_value).scalar()
        self.assertEqual(pay['amount'], f'5.{micro - 5_000_000:06d}')
        self.assertIn(f'uint256={micro}', pay['uri'])

        with mock.patch('buy.monitor_usdt', return_value=app.response_class('{}')) as monitor:
            again = self.buy({'order': order, 'txhash': '0xabc'}, key)
        monitor.assert_called_once_with('0xabc')
        self.assertEqual(again.status_code, 402)

        import payments
        payments.handle_usdt_callback('0xabc', payments.USDT_ADDRESS, 2, micro)
        db.session.commit()
        done = self.buy({'order': order}, key)
        self.assertEqual((done.status_code, done.json['transaction']), (200, '0xabc'))

    def test_x402_client_flow(self):
        r = self.buy({'usd': 5})
        terms = json.loads(base64.b64decode(r.headers['PAYMENT-REQUIRED']))
        offer = terms['accepts'][0]
        self.assertEqual((offer['amount'], offer['payTo']), ('5000', r.json['order']))
        self.assertLess(len(r.headers['PAYMENT-REQUIRED']), 8190)
        self.paid()
        proof = buy.b64_json({'x402Version': 2, 'accepted': offer, 'payload': {'transactionId': 'tx'}})
        done = self.buy({'usd': 5}, PAYMENT_SIGNATURE=proof)
        self.assertEqual(done.status_code, 200)
        self.assertTrue(json.loads(base64.b64decode(done.headers['PAYMENT-RESPONSE']))['success'])
        self.assertEqual(db.session.query(User).count(), 1)


class FunnelTest(Base):
    def test_counts_each_step(self):
        import agent_funnel
        self.buy(X_Client='bot/2')
        self.paid()
        key, address = self.new_inbox()
        self.mail(address)
        got = agent_funnel.funnel(1)
        self.assertEqual(got['bot'], {'accounts': 1, 'ordered': 1, 'paid': 1})
        self.assertEqual(got['unknown'], {'accounts': 1, 'made inbox': 1, 'got mail': 1})
        self.assertEqual(got['ALL']['accounts'], 2)


class WaitTest(Base):
    def test_returns_when_mail_arrives(self):
        key, address = self.new_inbox()
        timer = threading.Timer(0.4, self.mail, [address])
        timer.start()
        started = time.monotonic()
        r = self.http.get(f'/messages?inbox={address}&wait=10', headers={'Authorization': f'Bearer {key}'})
        timer.join()
        self.assertEqual([m['code'] for m in r.json], ['482910'])
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(waiting._waiting)

    def test_too_many_waiters_get_an_early_answer(self):
        key, address = self.new_inbox()
        with mock.patch('waiting.MAX_WAITERS_PER_KEY', 0):
            started = time.monotonic()
            r = self.http.get(f'/messages?inbox={address}&wait=10', headers={'Authorization': f'Bearer {key}'})
        self.assertEqual(r.json, [])
        self.assertLess(time.monotonic() - started, 2)

    def test_max_age(self):
        key, address = self.new_inbox()
        db.session.add(Message(id='old', inbox=address, subject='s', content=b'{}',
                               timestamp=int(time.time()) - 600))
        db.session.commit()
        get = lambda q: self.http.get(f'/messages?{q}', headers={'Authorization': f'Bearer {key}'}).json
        self.assertEqual(len(get('')), 1)
        self.assertEqual(get('max_age=300'), [])

    def test_errors_are_json(self):
        for r, code in ((self.http.post('/inbox'), 401), (self.http.get('/nope'), 404),
                        (self.http.get('/inbox'), 405)):
            self.assertEqual(r.status_code, code)
            self.assertIn('llms.txt', r.json['docs_url'])


class McpTest(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch('mcp_http.MAX_WAIT_SECONDS', 5)     # tools wait this minus 5
        p.start()
        self.addCleanup(p.stop)

    def rpc(self, method, params=None, key=None):
        return self.http.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}},
                              headers={'X-Real-IP': '9.9.9.9', **({'Authorization': f'Bearer {key}'} if key else {})})

    def call(self, name, key=None, **args):
        r = self.rpc('tools/call', {'name': name, 'arguments': args}, key).json['result']
        return json.loads(r['content'][0]['text']), r['isError']

    def test_protocol(self):
        r = self.rpc('initialize', {'protocolVersion': '2025-06-18', 'clientInfo': {'name': 'x'}}).json['result']
        self.assertEqual(r['protocolVersion'], '2025-06-18')
        self.assertEqual(len(self.rpc('tools/list').json['result']['tools']), 6)
        self.assertEqual(self.rpc('nope').json['error']['code'], -32601)
        self.assertEqual(self.rpc('tools/call', {'name': 'nope'}).json['error']['code'], -32602)
        self.assertEqual(self.http.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'}).status_code, 202)
        self.assertEqual(self.http.post('/mcp', data='x').status_code, 400)
        self.assertEqual(self.http.get('/mcp').status_code, 405)
        self.assertEqual(db.session.query(User).count(), 0)     # listing tools opens no account

    def test_mail_that_beat_the_wait_is_found(self):
        made, _ = self.call('create_inbox')
        self.mail(made['email'])
        for how in ({'api_key': made['api_key']}, {'key': made['api_key']}):
            got, err = self.call('wait_for_message', inbox=made['email'], **how)
            self.assertFalse(err)
            self.assertEqual(got['code'], '482910')
        got, _ = self.call('wait_for_message', made['api_key'], inbox=made['email'], since=got['timestamp'])
        self.assertEqual(got['result'], 'no_mail_yet')
        self.assertEqual(self.call('account', made['api_key'])[0]['inboxes_left'], 4)
        self.assertEqual(len(self.call('list_messages', made['api_key'])[0]), 1)

    def test_mistakes_are_explained(self):
        made, _ = self.call('create_inbox')
        for name, args in (('wait_for_message', {}), ('wait_for_message', {'inbox': 'x@y.z'}),
                           ('wait_for_message', {'inbox': 5}), ('check_order', {'order': 'nope'}),
                           ('buy_inboxes', {'usd': 500}), ('list_messages', {'limit': True})):
            body, err = self.call(name, made['api_key'], **args)
            self.assertTrue(err, name)
            self.assertNotIn('Internal', body['error'])
        self.assertTrue(self.call('account')[1])
        self.assertTrue(self.call('account', 'bad')[1])

    def test_sale(self):
        made, _ = self.call('create_inbox')
        key = made['api_key']
        for _ in range(4):
            self.assertFalse(self.call('create_inbox', key)[1])
        out, err = self.call('create_inbox', key)
        self.assertTrue(err)
        self.assertIn('$5 for 100', out['message'])
        order, err = self.call('buy_inboxes', key)
        self.assertFalse(err)
        self.assertIn('pay.html', order['pay']['pay_url'])
        self.assertFalse(self.call('check_order', key, order=order['order'])[0]['paid'])
        self.paid()
        self.assertTrue(self.call('check_order', key, order=order['order'])[0]['paid'])
        self.assertFalse(self.call('create_inbox', key)[1])


if __name__ == '__main__':
    unittest.main()
