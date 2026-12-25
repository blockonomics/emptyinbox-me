"""POST /buy: a purchase as one HTTP exchange, for agents that hold a wallet.

It has the shape of x402: ask, get a 402 that says where to pay, pay, ask again.
Blockonomics watches the payment, so nothing else handles the money. It differs
from x402 in who proves what. There, the payer signs a transfer and the server
submits it. Here, the payer sends the coins itself and Blockonomics reports
their arrival, so the second request only has to name the order.

A caller without an account gets one with the 402, before it has paid. The key
is what makes a lost response harmless: whatever happens after the coins are
sent, the buyer already holds the account they are credited to.

The PAYMENT-REQUIRED header carries the same terms as an x402 v2 envelope, using
its client-submitted `transaction-proof` method. x402 defines no Bitcoin network
for that method, so an x402 client needs an adapter; see static/docs.html#x402.
"""
import base64
import json
import re
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request

from auth import (client_ip, create_user_token, generate_user_id, generate_username,
                  subnet_key)
from config import app, db
from constants import (BUY_NEW_PER_DAY, BUY_NEW_PER_SUBNET_DAY, BUY_NEW_PER_SUBNET_HOUR,
                       CREDITS_PER_USD, INBOX_DAYS, INTENT_SYNC_DAYS, MAX_CUSTOM_USD,
                       MAX_WAIT_SECONDS, MIN_CUSTOM_USD, PRICE_TEXT, PROVISIONAL_TTL_HOURS,
                       SITE_URL)
from db_models import BtcPaymentIntent, UsdtOrder, User
from payments import (error_response, get_current_user, json_body, monitor_usdt, order_usdt,
                      parse_purchase, quote_btc, quote_payload, refresh_quote, sync_intent,
                      usdt_order_payload, user_for_ref)
from waiting import wait_until

buy_bp = Blueprint('buy', __name__)

BUY_URL = f'{SITE_URL}/api/buy'
BITCOIN = 'bip122:000000000019d6689c085ae165831e93'
ETHEREUM = 'eip155:1'
USDT_CONTRACT = '0xdAC17F958D2ee523a2206206994597C13D831ec7'
RETRY_AFTER = 10
ASK_FIRST = 'Ask your user before paying, unless they already allowed this purchase.'


def b64_json(value):
    return base64.b64encode(json.dumps(value, separators=(',', ':')).encode()).decode()


def new_orders_allowed():
    """Whether this network may open another order without an account."""
    now = datetime.utcnow()
    recent = db.session.query(User.signup_ip, User.created_at).filter(
        User.signup_method == 'buy', User.created_at > now - timedelta(days=1)).all()
    here = subnet_key(client_ip())
    from_here = [at for ip, at in recent if subnet_key(ip or '') == here]
    last_hour = sum(1 for at in from_here if at > now - timedelta(hours=1))
    return (len(recent) < BUY_NEW_PER_DAY and len(from_here) < BUY_NEW_PER_SUBNET_DAY
            and last_hour < BUY_NEW_PER_SUBNET_HOUR)


def payment_terms(currency, quote):
    """Where and how much to pay, in one shape for both currencies."""
    if currency == 'USDT':
        return {
            'currency': 'USDT',
            'network': 'Ethereum mainnet (ERC-20)',
            'address': quote['receive_address'],
            'amount': quote['amount'],
            'uri': (f'ethereum:{USDT_CONTRACT}@1/transfer?address={quote["receive_address"]}'
                    f'&uint256={quote["amount_micro"]}'),
            'expires_at': quote['expires_at'],
            'note': ('Send exactly this amount: the last digits are how the payment is matched '
                     'to this order. Credited after two confirmations.'),
        }
    return {
        'currency': 'BTC',
        'network': 'Bitcoin mainnet',
        'address': quote['address'],
        'amount': quote['amount_btc'],
        'uri': quote['bip21'],
        'pay_url': quote['pay_url'],
        'expires_at': quote['expires_at'],
        'note': ('No wallet of your own? Give pay_url to your user: it is a page with a QR code. '
                 'Up to $20 is credited when the payment is first seen, more after two '
                 'confirmations.'),
    }


def x402_envelope(currency, quote, order, api_key, message):
    btc = currency == 'BTC'
    left = datetime.fromisoformat(quote['expires_at'].rstrip('Z')) - datetime.utcnow()
    return {
        'x402Version': 2,
        'error': message,
        'resource': {
            'url': BUY_URL,
            'description': f'{quote["quota"]} private email inboxes, {INBOX_DAYS} days each',
            'mimeType': 'application/json',
            'serviceName': 'EmptyInbox',
            'tags': ['email', 'inbox', 'testing', 'verification'],
        },
        'accepts': [{
            'scheme': 'exact',
            'network': BITCOIN if btc else ETHEREUM,
            'amount': str(quote['amount_satoshis'] if btc else quote['amount_micro']),
            'asset': 'BTC' if btc else USDT_CONTRACT,
            'payTo': quote['address'] if btc else quote['receive_address'],
            'maxTimeoutSeconds': max(1, int(left.total_seconds())),
            'extra': {
                'assetTransferMethod': 'transaction-proof',
                'bindingMode': 'instrument',
                'paymentFlow': 'upfront',
                'order': order,
                'apiKey': api_key,
            },
        }],
    }


def order_response(api_key, currency, quote, message, status='not_seen'):
    order = quote['order_id'] if currency == 'USDT' else quote['address']
    body = {
        'error': 'payment_required',
        'message': message,
        'api_key': api_key,
        'order': order,
        'payment_status': status,
        'usd': quote['usd'],
        'inboxes': quote['quota'],
        'pay': payment_terms(currency, quote),
        'then': {
            'request': f'POST {BUY_URL}',
            'headers': {'Authorization': f'Bearer {api_key}'},
            'body': ({'order': order, 'txhash': '<your transaction hash>'}
                     if currency == 'USDT' else {'order': order}),
            'answers': (f'Waits up to {MAX_WAIT_SECONDS} seconds. 200 once paid, otherwise this '
                        '402 again. Repeat it as often as you like: it never starts another order.'),
        },
    }
    response = jsonify(body)
    response.headers['PAYMENT-REQUIRED'] = b64_json(
        x402_envelope(currency, quote, order, api_key, message))
    response.headers['Retry-After'] = str(RETRY_AFTER)
    response.headers['Cache-Control'] = 'no-store'
    return response, 402


def paid_but_open(user_id):
    """An order whose payment is on its way but not credited yet, if any."""
    since = datetime.utcnow() - timedelta(days=INTENT_SYNC_DAYS)
    return (db.session.query(BtcPaymentIntent).filter(
        BtcPaymentIntent.user_id == user_id, BtcPaymentIntent.credited.is_(False),
        BtcPaymentIntent.received_satoshis > 0, BtcPaymentIntent.created_at > since).first()
        or db.session.query(UsdtOrder).filter(
            UsdtOrder.user_id == user_id, UsdtOrder.credited.is_(False),
            UsdtOrder.txhash.isnot(None), UsdtOrder.created_at > since).first())


def terms_again(user, row, message, status):
    if isinstance(row, UsdtOrder):
        return order_response(user.api_key, 'USDT', usdt_order_payload(row), message, status)
    return order_response(user.api_key, 'BTC', quote_payload(row), message, status)


def start_order(user_id, data):
    """Quote a purchase, opening an account for a caller that has none."""
    currency = str(data.get('currency') or 'BTC').upper()
    if currency not in ('BTC', 'USDT'):
        return error_response('currency must be BTC or USDT', 400)
    purchase = parse_purchase(data)
    if isinstance(purchase, str):
        return error_response(purchase, 400)

    user = db.session.query(User).filter_by(user_id=user_id).first() if user_id else None
    username = None
    if not user:
        if not new_orders_allowed():
            return jsonify({
                'error': 'too_many_open_orders',
                'message': ('Too many orders without an account from this network. Reuse the '
                            f'api_key from an earlier one, or POST {SITE_URL}/api/auth/register '
                            'for a key and send it as "Authorization: Bearer <api_key>".'),
            }), 429
        username = generate_username()
        user = User(user_id=generate_user_id(), username=username,
                    api_key=create_user_token(username)[:32], inbox_quota=0,
                    signup_method='buy', signup_ip=client_ip(),
                    signup_client=request.headers.get('X-Client', 'unknown')[:64])
    elif data.get('new') is not True:
        # A buyer that lost track of its order asks again. Selling it a second
        # one here is how someone pays twice.
        row = paid_but_open(user.user_id)
        if row:
            return terms_again(
                user, row, 'An earlier order on this account has a payment on its way. Do not '
                'pay again: send the request under "then" until it is credited. To place another '
                'order anyway, add "new": true.',
                'submitted' if isinstance(row, UsdtOrder) else 'seen')

    api_key, uid = user.api_key, user.user_id
    response, code = (order_usdt if currency == 'USDT' else quote_btc)(uid, purchase)
    if code >= 400:
        return response, code
    if username:
        # After the quote, not before: a failed quote then leaves no account,
        # and the database is not locked while Blockonomics answers.
        db.session.add(user)
        db.session.commit()
    quote = response.get_json()
    app.logger.info(f'Buy order user={uid} usd={quote["usd"]} {currency}')
    return order_response(api_key, currency, quote,
                          f'Pay {quote["usd"]} USD in {currency} for {quote["quota"]} inboxes, '
                          f'then send the request under "then". Save api_key now. {ASK_FIRST}')


def find_order(user_id, order):
    row = db.session.query(BtcPaymentIntent).filter_by(address=order, user_id=user_id).first()
    return row or db.session.query(UsdtOrder).filter_by(id=order, user_id=user_id).first()


def is_paid(row):
    return row.credited and not getattr(row, 'revoked', False)


def submit_usdt(order, txhash):
    """Have Blockonomics watch the transaction. None when it does, else what
    went wrong. The hash is kept either way: whatever is wrong with it, the
    buyer says money was sent."""
    db.session.query(UsdtOrder).filter_by(id=order, credited=False).update({'txhash': txhash})
    db.session.commit()
    result = monitor_usdt(txhash)
    if not isinstance(result, tuple):       # only errors carry a status
        return None
    return result[0].get_json()['message']


def collect_order(user_id, order, txhash=None, wait=None):
    """The receipt for an order once it is paid, or its terms again."""
    row = find_order(user_id, order)
    if not row:
        return jsonify({'error': 'order_not_found',
                        'message': 'No such order on this API key.'}), 404
    usdt = isinstance(row, UsdtOrder)
    wait = MAX_WAIT_SECONDS if wait is None else wait

    problem = None
    if usdt and not row.credited:
        if txhash and not re.fullmatch(r'0x[0-9a-fA-F]{64}', str(txhash)):
            return error_response('txhash must be an Ethereum transaction hash: 0x and 64 hex '
                                  'digits', 400)
        txhash = txhash or row.txhash
        if txhash:
            problem = submit_usdt(order, txhash)

    def paid():
        found = find_order(user_id, order)
        return found if is_paid(found) else None

    if getattr(row, 'revoked', False):
        return jsonify({
            'error': 'payment_reversed',
            'message': (f'The payment did not confirm within {PROVISIONAL_TTL_HOURS} hours, so '
                        'its inboxes were taken back. If it confirms later they are added again. '
                        'Order again only if your wallet shows the payment was cancelled.'),
            'order': order, 'payment_status': 'reversed', 'transaction': row.txid}), 409

    # A hash that was turned down has nothing on its way to wait for.
    if not wait_until(paid, 0 if problem else wait, user_id, payment=True):
        if not usdt:
            row = find_order(user_id, order)
            if row.intent_id:
                sync_intent(row.intent_id)
        if not paid():
            return unpaid_answer(user_id, order, txhash, problem)

    row = find_order(user_id, order)
    user = db.session.query(User).filter_by(user_id=user_id).one()
    txid = row.txhash if usdt else row.txid
    response = jsonify({
        'paid': True,
        'order': order,
        'usd': row.usd_amount,
        'inboxes_added': row.quota,
        'inbox_quota': user.inbox_quota,
        'transaction': txid,
        'api_key': user.api_key,
        'next': f'POST {SITE_URL}/api/inbox with "Authorization: Bearer {user.api_key}"',
    })
    response.headers['PAYMENT-RESPONSE'] = b64_json({
        'success': True, 'transaction': txid or '',
        'network': ETHEREUM if usdt else BITCOIN})
    response.headers['Cache-Control'] = 'no-store'
    return response, 200


def unpaid_answer(user_id, order, txhash, problem):
    row = find_order(user_id, order)
    usdt = isinstance(row, UsdtOrder)
    if problem:
        status, message = 'not_seen', (
            f'That transaction could not be checked: {problem}. Do not pay again. Check that the '
            'hash is right and on Ethereum mainnet, then send this request again in a minute.')
    elif usdt and txhash:
        status, message = 'submitted', (
            'Watching that transaction. It is credited after two confirmations if it sent the '
            'exact amount. Do not pay again. Send this request again.')
    elif not usdt and row.received_satoshis > 0:
        status, message = 'seen', (
            'Payment seen, waiting for confirmation or for the rest of the amount. '
            'Do not pay again. Send this request again.')
    elif row.expires_at > datetime.utcnow():
        status, message = 'not_seen', (
            'No payment seen yet. If you already sent it, do not pay again: '
            'send this request again.')
    elif usdt or not row.intent_id:
        status, message = 'expired', (
            'This order has expired without a payment. If you already sent it, do not pay again: '
            + ('send this request with its txhash.' if usdt else 'send this request again.')
            + ' If you did not, do not pay it now: start a new order.')
    elif refresh_quote(order):
        row = find_order(user_id, order)
        status, message = 'not_seen', (
            'No payment seen yet, and the price was refreshed: use the amount in this answer. '
            'If you already sent the earlier amount, do not pay again: send this request again.')
    else:
        row = find_order(user_id, order)
        status, message = 'expired', (
            'The price of this order has expired and could not be refreshed. That happens when a '
            'payment is already on its way. Do not pay now: send this request again.')
    user = db.session.query(User).filter_by(user_id=user_id).one()
    return terms_again(user, row, message, status)


def x402_proof():
    """(api_key, order, transaction id) from an x402 PAYMENT-SIGNATURE header,
    None without one. The key and the order are the ones the 402 handed out,
    which an x402 client echoes back in `accepted`."""
    header = request.headers.get('PAYMENT-SIGNATURE')
    if not header:
        return None
    payload = json.loads(base64.b64decode(header, validate=True))
    extra = payload['accepted']['extra']
    return str(extra['apiKey']), str(extra['order']), payload['payload'].get('transactionId')


@buy_bp.route('', methods=['POST'])
def buy():
    try:
        proof = x402_proof()
    except (ValueError, KeyError, TypeError, AttributeError):
        return error_response('PAYMENT-SIGNATURE is not the payload this route asked for', 400)
    if proof:
        api_key, order, txid = proof
        user = db.session.query(User).filter_by(api_key=api_key).first()
        if not user:
            return error_response('Unknown apiKey in PAYMENT-SIGNATURE', 401)
        return collect_order(user.user_id, order, txid)

    data = json_body()
    user_id = get_current_user()
    if not user_id and (request.headers.get('Authorization') or request.headers.get('X-API-Key')):
        # Opening a second account here would take money for a key the caller
        # does not know it has.
        return error_response('Unknown API key. Leave it out to buy without an account.', 401)
    if data.get('order'):
        if not user_id:
            return error_response('Send the api_key that came with this order as '
                                  '"Authorization: Bearer <api_key>"', 401)
        return collect_order(user_id, str(data['order']), data.get('txhash'))
    return start_order(user_id, data)


@buy_bp.route('', methods=['GET'])
def describe():
    """What a caller that can only browse needs in order to POST."""
    return jsonify({
        'sells': f'Private email inboxes. {PRICE_TEXT}, {INBOX_DAYS} days each, any whole-dollar '
                 f'amount from ${MIN_CUSTOM_USD} to ${MAX_CUSTOM_USD} at the same rate.',
        'how': [
            f'1. POST {BUY_URL} with {{"usd": 5}}. Add "currency": "USDT" to pay in USDT on '
            'Ethereum instead of Bitcoin. No account needed.',
            '2. The 402 that comes back holds an api_key and where to pay. Pay it.',
            '3. Send the request shown under "then" in that 402. 200 means the inboxes are yours.',
        ],
        'before_paying': ASK_FIRST,
        'free_first': f'POST {SITE_URL}/api/auth/register gives a key with free inboxes.',
        'docs': f'{SITE_URL}/agents.html',
    })


# --- The page behind pay_link ---
#
# A person with a wallet opens it, often long after the agent asked. It works
# without the API key and must never return it: whoever holds the link may pay
# for the account and see how many inboxes are left, and nothing else.

PUBLIC = ('order', 'payment_status', 'message', 'usd', 'inboxes', 'pay', 'paid', 'inboxes_added',
          'inbox_quota', 'transaction')


def public_answer(result):
    response, code = result
    body = response.get_json()
    shown = {k: body[k] for k in PUBLIC if k in body}
    if code >= 400 and code != 402:
        shown.setdefault('message', body['error'])
        return jsonify(shown), code
    return jsonify(shown), 200, {'Cache-Control': 'no-store'}


@buy_bp.route('/for/<path:ref>', methods=['GET'])
def topup_info(ref):
    user = user_for_ref(ref)
    if not user:
        return error_response('Unknown pay link', 404)
    app.logger.info(f'Pay link opened user={user.user_id}')
    return jsonify({
        'account': user.username,
        'inbox_quota': user.inbox_quota,
        'inboxes_per_usd': CREDITS_PER_USD,
        'inbox_days': INBOX_DAYS,
        'min_usd': MIN_CUSTOM_USD,
        'max_usd': MAX_CUSTOM_USD,
    }), 200, {'Cache-Control': 'no-store'}


@buy_bp.route('/for/<path:ref>', methods=['POST'])
def topup(ref):
    """Start an order, or check one when the body names it."""
    user = user_for_ref(ref)
    if not user:
        return error_response('Unknown pay link', 404)
    data = json_body()
    if data.get('order'):
        return public_answer(collect_order(user.user_id, str(data['order']), data.get('txhash'),
                                           wait=0 if data.get('wait') is False else None))
    return public_answer(start_order(user.user_id, data))
