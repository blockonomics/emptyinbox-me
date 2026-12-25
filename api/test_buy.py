"""POST /buy, waiting for mail, and the MCP endpoint, against a fake Blockonomics.

    cd api && python -m unittest test_buy
"""
import base64
import json
import os
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import test_payment_intents as base     # sets the environment before any app import
from config import app, db
from db_models import BtcPaymentIntent, Inbox, Message, UsdtOrder, User
import buy
import waiting

os.environ['SECRET'] = 'mail'
os.environ['THREADED_SERVER'] = '1'
TX = '0x' + 'a' * 64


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
        import payments
        payments._synced.clear()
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
        self.assertEqual(done.json['transaction'], 'txpi_1')
        receipt = json.loads(base64.b64decode(done.headers['PAYMENT-RESPONSE']))
        self.assertEqual(receipt['transaction'], 'txpi_1')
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
        # Buying again while that payment is on its way is how someone pays twice.
        retry = self.buy({'usd': 7}, r.json['api_key'])
        self.assertEqual((retry.json['order'], retry.json['payment_status']), (r.json['order'], 'seen'))
        self.assertNotEqual(self.buy({'usd': 7, 'new': True}, r.json['api_key']).json['order'], r.json['order'])

    def test_expired_order_is_repriced_in_place(self):
        r = self.buy()
        def expire():
            db.session.query(BtcPaymentIntent).update({'expires_at': datetime.utcnow() - timedelta(minutes=1)})
            db.session.commit()
        expire()
        self.api.sats = 6000
        again = self.buy({'order': r.json['order']}, r.json['api_key'])
        self.assertEqual((again.json['order'], again.json['pay']['amount']), (r.json['order'], '0.00006000'))
        self.assertGreater(datetime.fromisoformat(again.json['pay']['expires_at'][:-1]), datetime.utcnow())
        expire()
        self.api.refuse_quote = True
        again = self.buy({'order': r.json['order']}, r.json['api_key'])
        self.assertEqual((again.status_code, again.json['payment_status']), (402, 'expired'))
        self.assertIn('Do not pay now', again.json['message'])

    def test_lost_callback_is_made_up_for(self):
        r = self.buy()
        self.api.pay('pi_1', 'processing')          # and no callback
        self.assertEqual(self.buy({'order': r.json['order']}, r.json['api_key']).status_code, 200)

    def test_reversed_payment(self):
        r = self.buy()
        self.paid()
        db.session.query(BtcPaymentIntent).update({'revoked': True})
        db.session.commit()
        again = self.buy({'order': r.json['order']}, r.json['api_key'])
        self.assertEqual((again.status_code, again.json['error']), (409, 'payment_reversed'))

    def test_parallel_requests_share_one_order(self):
        db.session.add(User(user_id='u1', username='a', api_key='k1', inbox_quota=0))
        db.session.commit()
        for body in ({'usd': 5}, {'usd': 5, 'currency': 'USDT'}):
            orders = []
            def go():
                r = app.test_client().post('/buy', json=body, headers={'Authorization': 'Bearer k1'})
                orders.append(r.json.get('order'))
            threads = [threading.Thread(target=go) for _ in range(8)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual((len(orders), len(set(orders))), (8, 1), orders)

    def test_open_orders_are_bounded(self):
        db.session.add(User(user_id='u1', username='a', api_key='k1', inbox_quota=0))
        db.session.commit()
        codes = [self.buy({'usd': n}, 'k1').status_code for n in range(1, 13)]
        self.assertEqual(codes, [402] * 10 + [429] * 2)
        self.assertEqual(self.buy({'usd': 3}, 'k1').status_code, 402)       # an open one still works

    def test_pay_link(self):
        db.session.add(User(user_id='u1', username='a.b c', api_key='k1', inbox_quota=0))
        db.session.commit()
        r = self.http.post('/inbox', headers={'Authorization': 'Bearer k1'})
        self.assertEqual(r.status_code, 402)
        ref = r.json['pay_link'].split('for=')[1]
        info = self.http.get(f'/buy/for/{ref}')
        self.assertEqual((info.json['account'], info.json['inbox_quota']), ('a.b c', 0))
        for bad in (ref[:-1], ref + '0', 'a.b c.', 'x', 'k1'):
            self.assertEqual(self.http.get(f'/buy/for/{bad}').status_code, 404, bad)
            self.assertEqual(self.http.post(f'/buy/for/{bad}', json={}).status_code, 404, bad)

        order = self.http.post(f'/buy/for/{ref}', json={'usd': 2})
        self.assertEqual(order.status_code, 200)
        self.assertIn('pay.html', order.json['pay']['pay_url'])
        usdt = self.http.post(f'/buy/for/{ref}', json={'usd': 2, 'currency': 'USDT'})
        self.assertEqual(usdt.json['pay']['currency'], 'USDT')
        self.paid()
        done = self.http.post(f'/buy/for/{ref}', json={'order': order.json['order']})
        self.assertEqual((done.json['paid'], done.json['inbox_quota']), (True, 40))
        for answer in (r, info, order, usdt, done):
            self.assertNotIn('k1"', answer.get_data(as_text=True))
        self.assertEqual(self.http.post('/inbox', headers={'Authorization': 'Bearer k1'}).status_code, 201)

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
                     {'bundle': 'x'}, {'bundle': []}, {'usd': float('inf')}, {'usd': 'x'}, {'usd': []}):
            self.assertEqual(self.buy(body).status_code, 400, body)
        self.assertEqual(self.http.post('/buy', json=[1], headers={'X-Real-IP': '9.9.9.9'}).status_code, 402)
        self.assertEqual(self.buy(PAYMENT_SIGNATURE='junk').status_code, 400)
        self.assertEqual(self.buy(PAYMENT_SIGNATURE=buy.b64_json([])).status_code, 400)

    def test_errors_have_a_code_and_a_message(self):
        for body, key, status, code in (({'usd': 500}, None, 400, 'invalid_request'),
                                        ({'usd': 5}, 'nope', 401, 'unauthorized')):
            r = self.buy(body, key)
            self.assertEqual((r.status_code, r.json['error']), (status, code))
            self.assertIn(' ', r.json['message'])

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

        self.assertEqual(self.buy({'order': order, 'txhash': '0xabc'}, key).status_code, 400)
        with mock.patch('buy.monitor_usdt', return_value=buy.error_response('not found')):
            again = self.buy({'order': order, 'txhash': TX}, key)
        self.assertEqual((again.status_code, again.json['payment_status']), (402, 'not_seen'))
        self.assertIn('could not be checked: not found. Do not pay again', again.json['message'])
        with mock.patch('buy.monitor_usdt', return_value=app.response_class('{}')) as monitor:
            again = self.buy({'order': order}, key)             # the hash is remembered
        monitor.assert_called_once_with(TX)
        self.assertEqual((again.status_code, again.json['payment_status']), (402, 'submitted'))
        self.assertEqual(self.buy({'usd': 5, 'currency': 'USDT'}, key).json['order'], order)
        self.assertNotEqual(self.buy({'usd': 5, 'currency': 'USDT', 'new': True}, key).json['order'], order)

        import payments
        payments.handle_usdt_callback(TX, payments.USDT_ADDRESS, 2, micro)
        db.session.commit()
        done = self.buy({'order': order}, key)
        self.assertEqual((done.status_code, done.json['transaction']), (200, TX))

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
        self.assertEqual((r.json, r.headers['Retry-After']), ([], '5'))
        self.assertLess(time.monotonic() - started, 2)
        # Same on a server that would be stopped by one held request.
        with mock.patch.dict(os.environ, {'THREADED_SERVER': ''}):
            started = time.monotonic()
            self.http.get(f'/messages?inbox={address}&wait=10', headers={'Authorization': f'Bearer {key}'})
        self.assertLess(time.monotonic() - started, 2)

    def test_after_tells_mail_of_one_second_apart(self):
        key, address = self.new_inbox()
        get = lambda q: self.http.get(f'/messages?{q}', headers={'Authorization': f'Bearer {key}'})
        with mock.patch('tempmail_api.time.time', return_value=time.time()):
            for code in ('111111', '222222', '333333'):
                self.mail(address, 'Code', f'Your verification code is {code}.')
            newest = get(f'inbox={address.upper()}').json
        self.assertEqual([m['code'] for m in newest], ['333333', '222222', '111111'])
        self.assertEqual([m['code'] for m in get(f'after={newest[2]["id"]}').json], ['333333', '222222'])
        self.assertEqual(get(f'after={newest[0]["id"]}').json, [])
        self.assertEqual(get('after=nope').status_code, 400)
        self.assertEqual(get('since=' + '9' * 30).json, [])

    def test_filters_that_can_never_match(self):
        key, address = self.new_inbox()
        get = lambda q: self.http.get(f'/messages?{q}', headers={'Authorization': f'Bearer {key}'})
        self.assertEqual(get('inbox=typo@emptyinbox.me').status_code, 404)
        db.session.query(Inbox).update({'expires_at': datetime.utcnow() - timedelta(days=1)})
        db.session.commit()
        self.assertEqual(get(f'inbox={address}').status_code, 200)
        self.assertEqual(get(f'inbox={address}&wait=5').status_code, 410)

    def test_parallel_registrations_are_graded_in_turn(self):
        quotas = []
        def go():
            quotas.append(app.test_client().post('/auth/register', json={}, headers={'X-Real-IP': '6.6.6.6'})
                          .json['inbox_quota'])
        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(quotas), [2, 2, 2, 5, 5, 5])
        for body in ([1], {'username': 5}, {'username': ['a']}):
            self.assertLess(self.http.post('/auth/register', json=body, headers={'X-Real-IP': '6.6.7.6'}).status_code, 500)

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
            self.assertEqual([m['code'] for m in got['messages']], ['482910'])
        got, _ = self.call('wait_for_message', made['api_key'], inbox=made['email'], after=got['messages'][0]['id'])
        self.assertEqual(got['messages'], [])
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
        self.assertIn('Authorization header', self.call('account', 'bad')[0]['error'])

    def test_sale(self):
        made, _ = self.call('create_inbox')
        key = made['api_key']
        for _ in range(4):
            self.assertFalse(self.call('create_inbox', key)[1])
        out, err = self.call('create_inbox', key)
        self.assertTrue(err)
        self.assertIn('$5 for 100', out['message'])
        self.assertIn('topup.html?for=', out['pay_link'])
        order, err = self.call('buy_inboxes', key)
        self.assertFalse(err)
        self.assertIn('pay.html', order['pay']['pay_url'])
        self.assertFalse(self.call('check_order', key, order=order['order'])[0]['paid'])
        self.paid()
        self.assertTrue(self.call('check_order', key, order=order['order'])[0]['paid'])
        self.assertFalse(self.call('create_inbox', key)[1])


if __name__ == '__main__':
    unittest.main()
