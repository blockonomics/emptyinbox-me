from flask import Blueprint, request, jsonify
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import hmac
import math
import secrets
import requests
import os
import threading
import time
from urllib.parse import quote as url_quote
from sqlalchemy import func
from config import db, app

from constants import (
    USDT_DECIMALS, CREDITS_PER_USD, BTC_DECIMALS, QUOTA_BUNDLES, DEFAULT_BUNDLE,
    PACK_USD, PACK_INBOXES, PRICE_TEXT,
    QUOTE_TTL_MINUTES, UNDERPAYMENT_TOLERANCE, MAX_PROVISIONAL_INTENTS,
    MAX_PROVISIONAL_USD, MIN_CUSTOM_USD, MAX_CUSTOM_USD, MIN_PAYMENT_SATS,
    USDT_ORDER_TTL_MINUTES, USDT_MATCH_DAYS, USDT_OFFSET_MAX,
    MAX_UNCONFIRMED_CREDIT_USD, INTENT_REUSE_HOURS, SITE_URL, MAX_OPEN_ORDERS,
)
from db_models import (
    User, UserSession, PaymentStatus, BtcPaymentIntent, PaymentCallback, UsdtOrder,
)

payments_bp = Blueprint('payments', __name__)

USDT_ADDRESS = os.getenv('USDT_RECEIVING_ADDRESS', '0x742d35Cc6634C0532925a3b8D9DDdB4D1f0B1b69')
BLOCKONOMICS_API = 'https://www.blockonomics.co/api'

# Looking for an open order and creating one is two steps, and requests run in
# parallel threads: without a lock, two requests for one purchase become two
# orders that can both be paid. Per user, because a Bitcoin quote holds it
# during calls to Blockonomics. These work because there is one process.
_user_locks = [threading.Lock() for _ in range(64)]
_usdt_lock = threading.Lock()


def user_lock(user_id):
    return _user_locks[hash(user_id) % len(_user_locks)]


# Where a human pays a quote. An agent can obtain a quote but almost never
# holds a wallet, so the sale closes only if it can hand its user something
# they can act on. A bare bitcoin: URI in a chat window is not that; a page
# with a QR code and a live status is.
PAY_PAGE = f"https://{os.getenv('DOMAIN', 'emptyinbox.me')}/pay.html"


def pay_ref(user):
    """Names an account to someone who may pay for it. The signature is made
    from the API key, so it needs no storage, cannot be guessed from the
    username, and gives nothing away that opens the account."""
    signature = hmac.new(user.api_key.encode(), b'pay link', hashlib.sha256).hexdigest()[:24]
    return f'{user.username}.{signature}'


def pay_link(user):
    return f'{SITE_URL}/topup.html?for={url_quote(pay_ref(user), safe="")}'


def user_for_ref(ref):
    user = db.session.query(User).filter_by(username=str(ref).rpartition('.')[0]).first()
    if user and hmac.compare_digest(pay_ref(user).encode(), str(ref).encode()):
        return user
    return None


def get_current_user():
    """Resolve the caller from an API key or a session token, sent the same
    ways the inbox routes accept them. Payments used to take only an API key
    in Authorization, so a credential that created inboxes fine came back 401
    here, and the one developer known to have scripted a purchase gave up on
    exactly that."""
    try:
        token = request.headers.get('X-API-Key', '').strip()
        if not token:
            auth_header = request.headers.get('Authorization', '').strip()
            token = auth_header[7:].strip() if auth_header.startswith('Bearer ') else auth_header
        if not token:
            token = request.cookies.get('session_token', '')
        if not token:
            return None

        user = db.session.query(User).filter_by(api_key=token).first()
        if user:
            return user.user_id

        session = db.session.query(UserSession).filter_by(token=token).first()
        if session and session.expires_at > datetime.utcnow():
            return session.user_id
        return None

    except Exception:
        return None

def json_body():
    """The request body as a dict. A JSON list or string counts as empty."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


ERROR_CODES = {400: 'invalid_request', 401: 'unauthorized', 403: 'forbidden', 404: 'not_found',
               409: 'conflict', 429: 'too_many_orders', 500: 'internal_error',
               502: 'provider_unavailable', 503: 'unavailable'}


def error_response(message: str, code: int = 400):
    """`error` is a code for programs, `message` a sentence for whoever reads it."""
    error = ERROR_CODES.get(code, 'invalid_request' if code < 500 else 'internal_error')
    return jsonify({'error': error, 'message': message}), code


def unauthorized():
    # A bare "Unauthorized" leaves a script author guessing which header and
    # which credential; say both.
    return jsonify({
        'error': 'unauthorized',
        'message': ('Missing or invalid API key. Send it as '
                    '"Authorization: Bearer <api_key>". Get a key from '
                    'POST https://emptyinbox.me/api/auth/register or the dashboard.'),
    }), 401


def blockonomics_headers():
    return {'Authorization': f"Bearer {os.getenv('BLOCKONOMICS_API_KEY')}"}


def check(r, what):
    """raise_for_status() drops the response body, which is where Blockonomics
    puts the reason. Keep it - it is the difference between "400 Bad Request"
    and "No matching store found for the given callback URL"."""
    if not r.ok:
        raise RuntimeError(f'{what} -> {r.status_code} {r.text[:500]}')
    return r


def btc_price_usd():
    """Price of 1 BTC in USD. Divide by this, never multiply."""
    r = requests.get(f'{BLOCKONOMICS_API}/price',
                     params={'currency': 'USD', 'crypto': 'BTC'}, timeout=15)
    check(r, 'price')
    return float(r.json()['price'])


def new_btc_address():
    """Derive a fresh receive address. Every call advances the xPub index, so
    callers must reuse an existing open intent rather than quoting twice."""
    match_callback = os.getenv('MATCH_CALLBACK')
    r = requests.post(f'{BLOCKONOMICS_API}/new_address',
                      params={'match_callback': match_callback, 'crypto': 'BTC'},
                      headers=blockonomics_headers(), timeout=15)
    check(r, f'new_address(match_callback={match_callback!r})')
    return r.json()['address']


# --- Payment Intents API ---
#
# Set INTENT_MATCH_CALLBACK to sell through it; unset, quotes are made from raw
# addresses as before. The value picks the Blockonomics store, which must be
# its own store with only a BTC wallet: all USDT quotes on a store share one
# address and belong to whoever submits the txhash first, so a stranger could
# claim a buyer's payment. USDT keeps its own unique-amount flow below.

def intent_match_callback():
    return os.getenv('INTENT_MATCH_CALLBACK', '')


def api_data(r, what):
    return check(r, what).json()['data']


def create_payment_intent(usd, reference):
    return api_data(requests.post(
        f'{BLOCKONOMICS_API}/v2/payment_intents', headers=blockonomics_headers(), timeout=15,
        json={'amount': f'{usd:.2f}', 'currency': 'USD',
              'match_callback': intent_match_callback(), 'extra_data': reference},
    ), 'payment_intents')


def fetch_payment_intent(intent_id, timeout=15):
    """An intent with its payments, which Blockonomics lists on a route of their
    own. If that list cannot be read this raises, so that nothing is credited
    without checking what was paid with."""
    url = f'{BLOCKONOMICS_API}/v2/payment_intents/{intent_id}'
    intent = api_data(requests.get(
        url, headers=blockonomics_headers(), timeout=timeout), 'payment_intent')
    quotes = []
    if intent['status'] != 'unpaid':        # a waiting buyer polls: save the call
        quotes = api_data(requests.get(
            f'{url}/payment_quotes', params={'filter': 'paid'},
            headers=blockonomics_headers(), timeout=timeout), 'payment_quotes')
    # `failed` ones were dropped or replaced, but still name an amount.
    intent['payments'] = [q for q in quotes if q['status'] != 'failed']
    return intent


def quote_payment_intent(intent_id, timeout=15):
    """BTC address and amount for what is due. Repeating it on an unpaid intent
    returns the same address at a new price."""
    return api_data(requests.post(
        f'{BLOCKONOMICS_API}/v2/pay/{intent_id}', json={'crypto': 'BTC'}, timeout=timeout), 'pay')


def apply_quote(row, quote):
    row.expected_satoshis = int(quote['crypto_amount'])
    row.expires_at = datetime.utcfromtimestamp(quote['expires_timestamp'])


def refresh_quote(address):
    """Bring an expired quote back at the current price. False if Blockonomics
    refuses, which it does when a payment is already on its way."""
    row = db.session.query(BtcPaymentIntent).filter_by(address=address).one()
    with user_lock(row.user_id):
        db.session.refresh(row)
        if row.expires_at > datetime.utcnow():
            return True                 # another request just did it
        intent_id = row.intent_id
        db.session.remove()
        try:
            quote = quote_payment_intent(intent_id, timeout=8)
            row = db.session.query(BtcPaymentIntent).filter_by(address=address).one()
            apply_quote(row, quote)
            db.session.commit()
            return True
        except Exception as e:
            db.session.rollback()
            app.logger.error(f'Requote failed intent={intent_id}: {e}')
            return False


_synced = {}


def sync_intent(intent_id):
    """Ask Blockonomics about one purchase, in case its callback was lost. A
    buyer polls while it waits, so at most once per ten seconds."""
    now = time.monotonic()
    if now - _synced.get(intent_id, -60) < 10:
        return
    for old in [i for i, at in list(_synced.items()) if now - at > 60]:
        _synced.pop(old, None)
    _synced[intent_id] = now
    db.session.remove()                 # hold no connection during the call
    try:
        intent = fetch_payment_intent(intent_id, timeout=5)
        row = (db.session.query(BtcPaymentIntent)
               .filter_by(intent_id=intent_id).populate_existing().one())
        apply_intent_state(row, intent)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f'Could not sync intent {intent_id}: {e}')


def too_many_open_orders(user_id):
    """An error response once a user holds too many unpaid orders, else None.
    Every order uses up an address or an amount for good."""
    since = datetime.utcnow() - timedelta(days=1)
    unpaid = sum(db.session.query(model).filter(
        model.user_id == user_id, model.credited.is_(False), model.created_at > since).count()
        for model in (BtcPaymentIntent, UsdtOrder))
    if unpaid < MAX_OPEN_ORDERS:
        return None
    return error_response(
        f'This account has {unpaid} unpaid orders from the last 24 hours. Pay one of them, '
        'or ask for an amount you already have an order for.', 429)


def dust_error(usd, satoshis):
    return error_response(
        f'${usd} is only {satoshis} sats at the current price. No wallet will '
        f'send an output below {MIN_PAYMENT_SATS} sats, so this payment could '
        'not be broadcast. Buy a larger amount.', 400)


def create_intent_quote(user_id, bundle_id, usd, quota):
    now = datetime.utcnow()
    existing = db.session.query(BtcPaymentIntent).filter(
        BtcPaymentIntent.user_id == user_id,
        BtcPaymentIntent.intent_id.isnot(None),
        BtcPaymentIntent.usd_amount == usd,
        BtcPaymentIntent.quota == quota,
        BtcPaymentIntent.credited.is_(False),
        BtcPaymentIntent.received_satoshis == 0,
        BtcPaymentIntent.created_at > now - timedelta(hours=INTENT_REUSE_HOURS),
    ).order_by(BtcPaymentIntent.created_at.desc()).first()
    if existing:
        if existing.expires_at <= now:
            try:
                apply_quote(existing, quote_payment_intent(existing.intent_id))
                db.session.commit()
            except Exception as e:
                # Refused because a payment is already on its way, or the
                # provider is down. Either way a second intent is the wrong
                # answer: the buyer could pay twice.
                db.session.rollback()
                app.logger.error(f'Requote failed intent={existing.intent_id}: {e}')
                return error_response(
                    'Could not refresh the open payment for this amount. If you '
                    'already paid, poll its status; otherwise retry shortly.', 409)
        return jsonify(quote_payload(existing)), 200

    refused = too_many_open_orders(user_id)
    if refused:
        return refused
    try:
        intent = create_payment_intent(usd, user_id)
        quote = quote_payment_intent(intent['id'])
    except Exception as e:
        app.logger.error(f'Intent quote failed: {e}')
        return error_response('Could not reach the payment provider', 502)
    if int(quote['crypto_amount']) < MIN_PAYMENT_SATS:
        return dust_error(usd, quote['crypto_amount'])

    row = BtcPaymentIntent(address=quote['address'], intent_id=intent['id'], user_id=user_id,
                           bundle=bundle_id, quota=quota, usd_amount=usd)
    apply_quote(row, quote)
    db.session.add(row)
    db.session.commit()
    app.logger.info(f'BTC intent {row.intent_id} user={user_id} usd={usd} sats={row.expected_satoshis}')
    return jsonify(quote_payload(row)), 201


@payments_bp.route('/config', methods=['GET'])
def get_payment_config():
    return jsonify({
        'receive_address': USDT_ADDRESS,
        'quota_per_usdt': CREDITS_PER_USD,
    })


def quota_for_usd(usd):
    """Credits for a whole-dollar amount. One flat rate, whatever the size."""
    return usd * CREDITS_PER_USD


@payments_bp.route('/bundles', methods=['GET'])
def get_bundles():
    """Public price list. Agents read this before quoting."""
    return jsonify({
        'currency': 'USD',
        'credits_per_usd': CREDITS_PER_USD,
        'default': DEFAULT_BUNDLE,
        'bundles': [
            {'id': DEFAULT_BUNDLE, 'quota': PACK_INBOXES, 'usd': PACK_USD},
        ],
        'pricing': PRICE_TEXT,
        'custom': {
            'min_usd': MIN_CUSTOM_USD,
            'max_usd': MAX_CUSTOM_USD,
            'note': 'Need fewer or more at once? Pass another whole-dollar usd, at the same rate.',
        },
        'buy_url': f'{SITE_URL}/api/buy',
        'how_to_buy': (
            f'POST {SITE_URL}/api/buy with {{"usd": {PACK_USD}}}. No account needed. '
            'It answers 402 with where to pay and an API key; send the same request again '
            'with that key and the order to get a receipt.'
        ),
    })


@payments_bp.route('/quote', methods=['GET'])
def quote_wrong_method():
    # Agents probing with a GET-only fetch tool got Flask's HTML 405 and no
    # way forward. Answer in JSON with the call they should have made.
    return jsonify({
        'error': 'Method not allowed',
        'message': ('Quotes are created with POST, not GET. Send '
                    '"Authorization: Bearer <api_key>" and a JSON body '
                    f'{{"usd": {PACK_USD}}}. Price: {PRICE_TEXT}.'),
    }), 405


def parse_purchase(data):
    """(bundle_id, usd, quota) for a request body, or an error message.

    A custom whole-dollar amount and a named bundle are the same thing to
    everything downstream: a USD figure and the quota it buys."""
    if data.get('usd') is not None:
        # bool is an int subclass, so {"usd": true} would otherwise book a $1
        # quote off a JSON flag that was never meant as an amount.
        if isinstance(data['usd'], bool):
            return 'usd must be a whole number of dollars'
        try:
            usd = int(data['usd'])
            if usd != float(data['usd']):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            return 'usd must be a whole number of dollars'
        if not MIN_CUSTOM_USD <= usd <= MAX_CUSTOM_USD:
            return f'usd must be between {MIN_CUSTOM_USD} and {MAX_CUSTOM_USD}'
        return 'custom', usd, quota_for_usd(usd)

    bundle_id = data.get('bundle', DEFAULT_BUNDLE)
    bundle = QUOTA_BUNDLES.get(bundle_id) if isinstance(bundle_id, str) else None
    if not bundle:
        return (f"Unknown bundle. Choose one of: {', '.join(QUOTA_BUNDLES)}, "
                'or pass usd for a custom amount.')
    return bundle_id, bundle['usd'], bundle['quota']


@payments_bp.route('/quote', methods=['POST'])
def create_quote():
    """Quote a BTC price for a quota bundle and return a payment address.

    Idempotent per user: an unexpired, uncredited quote is returned again
    rather than deriving a second address."""
    current_user_id = get_current_user()
    if not current_user_id:
        return unauthorized()

    purchase = parse_purchase(json_body())
    if isinstance(purchase, str):
        return error_response(purchase, 400)
    return quote_btc(current_user_id, purchase)


def quote_btc(current_user_id, purchase):
    """The BTC quote for a parsed purchase, as a (response, status) pair."""
    with user_lock(current_user_id):
        return _quote_btc(current_user_id, purchase)


def _quote_btc(current_user_id, purchase):
    bundle_id, usd, quota = purchase
    now = datetime.utcnow()

    # Zero-conf credit is provisional. Refuse to stack more of it on one user
    # than we are willing to lose to a replacement attack.
    provisional = db.session.query(BtcPaymentIntent).filter_by(
        user_id=current_user_id, credited=True, settled=False, revoked=False).all()
    outstanding_usd = sum(p.usd_amount for p in provisional)
    if len(provisional) >= MAX_PROVISIONAL_INTENTS:
        return error_response(
            f'{len(provisional)} previous payments are still awaiting confirmation. '
            'Retry once one settles.', 409)
    if outstanding_usd + usd > MAX_PROVISIONAL_USD:
        return error_response(
            f'${outstanding_usd} of unconfirmed payments is already open on this '
            f'account, and ${MAX_PROVISIONAL_USD} is the ceiling. Retry once it '
            'settles, or buy a smaller amount.', 409)

    if intent_match_callback():
        return create_intent_quote(current_user_id, bundle_id, usd, quota)

    # Reuse an open quote for the same purchase instead of burning an address.
    # Custom amounts share one bundle id, so the amount has to match too.
    existing = db.session.query(BtcPaymentIntent).filter(
        BtcPaymentIntent.user_id == current_user_id,
        BtcPaymentIntent.bundle == bundle_id,
        BtcPaymentIntent.usd_amount == usd,
        BtcPaymentIntent.credited.is_(False),
        BtcPaymentIntent.received_satoshis == 0,
        BtcPaymentIntent.expires_at > now,
    ).first()
    if existing:
        return jsonify(quote_payload(existing)), 200

    refused = too_many_open_orders(current_user_id)
    if refused:
        return refused

    try:
        price = btc_price_usd()
    except Exception as e:
        app.logger.error(f'Quote failed: {e}')
        return error_response('Could not reach the payment provider', 502)

    # Price the order before deriving an address. A rejected quote must not
    # advance the xPub index - unused addresses eat into the gap limit.
    expected = int(round(usd / price * BTC_DECIMALS))
    if expected < MIN_PAYMENT_SATS:
        return dust_error(usd, expected)

    try:
        address = new_btc_address()
    except Exception as e:
        app.logger.error(f'Quote failed: {e}')
        return error_response('Could not reach the payment provider', 502)

    intent = BtcPaymentIntent(
        address=address,
        user_id=current_user_id,
        bundle=bundle_id,
        quota=quota,
        usd_amount=usd,
        expected_satoshis=expected,
        expires_at=now + timedelta(minutes=QUOTE_TTL_MINUTES),
    )
    db.session.add(intent)
    db.session.commit()

    app.logger.info(f'BTC quote {address} user={current_user_id} bundle={bundle_id} sats={expected}')
    return jsonify(quote_payload(intent)), 201


def credit_timing(intent):
    if intent.intent_id and intent.usd_amount > MAX_UNCONFIRMED_CREDIT_USD:
        return 'quota is credited after two confirmations, usually within 30 minutes.'
    return 'quota is credited as soon as the payment is seen.'


def quote_payload(intent: BtcPaymentIntent):
    btc = intent.expected_satoshis / BTC_DECIMALS
    return {
        # Agents calling over plain HTTP never see the MCP server's guidance,
        # so the response carries it: both ways to pay, and how to confirm.
        'how_to_pay': (
            f'If you control a Bitcoin wallet and your user has approved the '
            f'spend, send exactly {btc:.8f} BTC to {intent.address} (or pay the '
            'bip21 URI). Otherwise give your user pay_url: a page with a QR code '
            'for any wallet. Then poll status_url with the same Authorization '
            f'header; {credit_timing(intent)}'
        ),
        'address': intent.address,
        'bundle': intent.bundle,
        'quota': intent.quota,
        'usd': intent.usd_amount,
        'amount_satoshis': intent.expected_satoshis,
        'amount_btc': f'{btc:.8f}',
        'bip21': f'bitcoin:{intent.address}?amount={btc:.8f}',
        'pay_url': f'{PAY_PAGE}?address={intent.address}',
        'expires_at': intent.expires_at.isoformat() + 'Z',
        'status_url': f'https://{os.getenv("DOMAIN", "emptyinbox.me")}/api/payments/status/{intent.address}',
    }


@payments_bp.route('/status/<address>', methods=['GET'])
def payment_status(address):
    """Poll a quote. Quota is granted at status 0 for non-replaceable
    transactions, so `quota_credited` can be true before `settled`."""
    current_user_id = get_current_user()
    if not current_user_id:
        return unauthorized()

    intent = db.session.query(BtcPaymentIntent).filter_by(address=address).first()
    if not intent or intent.user_id != current_user_id:
        return error_response('Quote not found', 404)

    return jsonify({
        'address': intent.address,
        'status': int(intent.status),
        'expected_satoshis': intent.expected_satoshis,
        'received_satoshis': intent.received_satoshis,
        'quota': intent.quota,
        'quota_credited': intent.credited and not intent.revoked,
        'settled': intent.settled,
        'revoked': intent.revoked,
        'txid': intent.txid,
        'expires_at': intent.expires_at.isoformat() + 'Z',
    }), 200


@payments_bp.route('/pay/<address>', methods=['GET'])
def public_quote(address):
    """What the pay page needs to render a quote, without an API key.

    The page is opened by whoever holds the wallet, which is usually not the
    agent that holds the key, and putting the key in the link would leave the
    whole account in browser history and chat logs. The address is the
    capability instead: it is only ever handed to the buyer, and what it
    reveals here is what the buyer already knows - the amount, what it buys,
    and whether it has landed. Nothing identifies the account."""
    intent = db.session.query(BtcPaymentIntent).filter_by(address=address).first()
    if not intent:
        return error_response('Quote not found', 404)

    btc = intent.expected_satoshis / BTC_DECIMALS
    return jsonify({
        'address': intent.address,
        # The payer's credential for the Blockonomics checkout widget, which
        # reprices by itself, so a quote behind it never shows as expired.
        'intent_id': intent.intent_id,
        'quota': intent.quota,
        'usd': intent.usd_amount,
        'amount_satoshis': intent.expected_satoshis,
        'amount_btc': f'{btc:.8f}',
        'bip21': f'bitcoin:{intent.address}?amount={btc:.8f}',
        'received_satoshis': intent.received_satoshis,
        'quota_credited': intent.credited and not intent.revoked,
        'settled': intent.settled,
        'revoked': intent.revoked,
        'expired': (not intent.intent_id and not intent.credited
                    and intent.expires_at <= datetime.utcnow()),
        'expires_at': intent.expires_at.isoformat() + 'Z',
    }), 200


def usdt_amount_str(value):
    return f'{value // USDT_DECIMALS}.{value % USDT_DECIMALS:06d}'


def usdt_order_payload(order: UsdtOrder):
    return {
        'order_id': order.id,
        'amount': usdt_amount_str(order.expected_value),
        'amount_micro': order.expected_value,
        'receive_address': USDT_ADDRESS,
        'quota': order.quota,
        'usd': order.usd_amount,
        'credited': order.credited,
        'expires_at': order.expires_at.isoformat() + 'Z',
    }


@payments_bp.route('/usdt/order', methods=['POST'])
def create_usdt_order():
    """Reserve a unique USDT amount for a purchase. The buyer must send exactly
    this amount: it is the only thing that ties the payment to this account."""
    current_user_id = get_current_user()
    if not current_user_id:
        return unauthorized()

    purchase = parse_purchase(json_body())
    if isinstance(purchase, str):
        return error_response(purchase, 400)
    return order_usdt(current_user_id, purchase)


def order_usdt(current_user_id, purchase):
    """The USDT order for a parsed purchase, as a (response, status) pair."""
    # One lock for everyone: two buyers must never be given the same amount.
    with _usdt_lock:
        return _order_usdt(current_user_id, purchase)


def _order_usdt(current_user_id, purchase):
    bundle_id, usd, quota = purchase
    now = datetime.utcnow()

    # Reuse an open order for the same purchase, so reopening the modal does
    # not reserve a fresh amount every time.
    existing = db.session.query(UsdtOrder).filter(
        UsdtOrder.user_id == current_user_id,
        UsdtOrder.bundle == bundle_id,
        UsdtOrder.usd_amount == usd,
        UsdtOrder.credited.is_(False),
        UsdtOrder.txhash.is_(None),
        UsdtOrder.expires_at > now,
    ).first()
    if existing:
        return jsonify(usdt_order_payload(existing)), 200

    refused = too_many_open_orders(current_user_id)
    if refused:
        return refused

    base = usd * USDT_DECIMALS
    reserved = {v for (v,) in db.session.query(UsdtOrder.expected_value).filter(
        UsdtOrder.credited.is_(False),
        UsdtOrder.created_at > now - timedelta(days=USDT_MATCH_DAYS),
        UsdtOrder.expected_value > base,
        UsdtOrder.expected_value <= base + USDT_OFFSET_MAX,
    ).all()}
    free = [base + o for o in range(1, USDT_OFFSET_MAX + 1) if base + o not in reserved]
    if not free:
        app.logger.error(f'USDT order: no free amount left for ${usd}')
        return error_response('Too many open USDT orders right now. Pay with Bitcoin or retry later.', 503)

    order = UsdtOrder(
        id=secrets.token_hex(8),
        user_id=current_user_id,
        bundle=bundle_id,
        quota=quota,
        usd_amount=usd,
        expected_value=secrets.choice(free),
        expires_at=now + timedelta(minutes=USDT_ORDER_TTL_MINUTES),
    )
    db.session.add(order)
    db.session.commit()

    app.logger.info(f'USDT order {order.id} user={current_user_id} bundle={bundle_id} '
                    f'value={order.expected_value}')
    return jsonify(usdt_order_payload(order)), 201


@payments_bp.route('/monitor', methods=['POST'])
def monitor_transaction():
    """Ask Blockonomics to watch a USDT transaction to our address. This only
    starts the callbacks; who gets credited is decided by the amount, so it
    does not matter who registers a hash, or how many times."""
    current_user_id = get_current_user()
    if not current_user_id:
        return unauthorized()

    txhash = json_body().get('txhash')
    if not txhash:
        return error_response("Missing txhash", 400)
    return monitor_usdt(txhash)


def monitor_usdt(txhash):
    try:
        response = requests.post(
            f"{BLOCKONOMICS_API}/monitor_tx",
            headers={
                "Authorization": f"Bearer {os.getenv('BLOCKONOMICS_API_KEY')}",
                "Content-Type": "application/json"
            },
            json={
                "txhash": txhash,
                "crypto": "USDT",
                "match_callback": os.getenv('MATCH_CALLBACK'),
                "testnet": 0,
            },
            timeout=15,
        )
    except Exception as e:
        app.logger.error(f'monitor_tx failed txhash={txhash}: {e}')
        return error_response("Could not reach the payment provider", 502)

    if response.status_code == 200:
        return jsonify({"message": "Monitoring started"})
    # Already registered - by this buyer's earlier attempt or by anyone else.
    # Either way the callbacks are coming to us.
    if '1038' in response.text:
        return jsonify({"message": "Already monitoring"})
    app.logger.error(f'monitor_tx rejected txhash={txhash}: {response.status_code} {response.text[:300]}')
    return error_response(f"Blockonomics error: {response.text}", response.status_code)


def record_callback(txid, addr, status, value, crypto):
    """Insert the idempotency row. Returns False if this exact callback was
    already processed - Blockonomics retries, and sends one per status."""
    seen = db.session.query(PaymentCallback).filter_by(
        txid=txid, addr=addr, status=status).first()
    if seen:
        return False
    db.session.add(PaymentCallback(
        txid=txid, addr=addr, status=status, value=value, crypto=crypto))
    return True


def credit(user_id, quota):
    # In one statement: another thread may be spending from the same balance.
    added = (db.session.query(User).filter_by(user_id=user_id)
             .update({'inbox_quota': User.inbox_quota + quota}, synchronize_session='fetch'))
    if not added:
        app.logger.error(f'Cannot credit unknown user {user_id}')
        return False
    return True


def received_at_address(addr):
    """Total received, derived from the callback ledger instead of accumulated
    in place. Each status repeats the same value for one transaction, so take a
    single value per txid; separate transactions to the address add up."""
    rows = (db.session.query(PaymentCallback.txid, func.max(PaymentCallback.value))
            .filter(PaymentCallback.addr == addr)
            .group_by(PaymentCallback.txid)
            .all())
    return sum(value or 0 for _, value in rows)


def claim_credit(intent):
    """Flip credited in a single conditional statement, so two callbacks racing
    on one address cannot both grant the quota. True for the caller that won."""
    updated = (db.session.query(BtcPaymentIntent)
               .filter(BtcPaymentIntent.address == intent.address,
                       BtcPaymentIntent.credited.is_(False))
               .update({'credited': True, 'credited_at': datetime.utcnow()},
                       synchronize_session='fetch'))
    return updated == 1


def handle_btc_callback(txid, addr, status, value, rbf_present):
    intent = (db.session.query(BtcPaymentIntent)
              .filter_by(address=addr).with_for_update().first())
    if not intent:
        # Money arrived at an address we derived but hold no intent for.
        app.logger.error(f'Unmatched BTC payment addr={addr} txid={txid} value={value}')
        return

    intent.received_satoshis = received_at_address(addr)
    intent.txid = txid
    intent.status = str(min(status, 2))

    if status >= 2:
        intent.settled = True

    tolerance = math.floor(intent.expected_satoshis * UNDERPAYMENT_TOLERANCE)
    if intent.received_satoshis < intent.expected_satoshis - tolerance:
        app.logger.error(
            f'Underpayment addr={addr} got={intent.received_satoshis} '
            f'want={intent.expected_satoshis}')
        return

    # A replaceable transaction can still be redirected away from us.
    if status == 0 and rbf_present:
        app.logger.info(f'RBF-flagged zero-conf payment addr={addr}, withholding credit')
        return

    if not intent.credited:
        if intent.expires_at < datetime.utcnow():
            # Honoured anyway - the sender parted with the coins. Logged because
            # the BTC price behind the quote is stale by now.
            app.logger.warning(
                f'Payment after quote expiry addr={addr} expired={intent.expires_at} '
                f'usd={intent.usd_amount}')
        if not claim_credit(intent):
            return                      # a concurrent callback got there first
        if not credit(intent.user_id, intent.quota):
            # Unknown user: fail the whole callback so the retry can settle it
            # rather than marking an intent credited that granted nothing.
            raise RuntimeError(f'Credit failed for intent {addr}')
        app.logger.info(
            f'Credited {intent.quota} inboxes to {intent.user_id} '
            f'addr={addr} status={status}')
    elif intent.revoked and status >= 2:
        # Clawed back as unconfirmed, then it confirmed after all.
        if credit(intent.user_id, intent.quota):
            intent.revoked = False
            app.logger.info(f'Re-credited revoked intent addr={addr} after confirmation')


def unconfirmed_credit_usd(user_id):
    return db.session.query(func.coalesce(func.sum(BtcPaymentIntent.usd_amount), 0)).filter(
        BtcPaymentIntent.user_id == user_id, BtcPaymentIntent.credited.is_(True),
        BtcPaymentIntent.settled.is_(False), BtcPaymentIntent.revoked.is_(False)).scalar()


def apply_intent_state(row, intent):
    """Bring a purchase in line with its payment intent as Blockonomics reports
    it. Safe to repeat. The caller commits."""
    payments = [p for p in intent['payments'] if int(p['paid_crypto_amount'] or 0) > 0]
    if any(p['crypto'] != 'BTC' for p in payments):
        # Only possible if the store was given another wallet. See the note on
        # INTENT_MATCH_CALLBACK: such a payment may not be this buyer's.
        app.logger.error(f'Non-BTC payment on intent {row.intent_id} - check by hand')
        return
    if intent['currency'] != 'USD' or Decimal(intent['amount']) != row.usd_amount:
        app.logger.error(f'Intent {row.intent_id} does not match its purchase - check by hand')
        return

    if payments:
        row.received_satoshis = sum(int(p['paid_crypto_amount']) for p in payments)
        row.txid = payments[-1]['txid']

    # due_amount already counts unconfirmed payments, so what is missing is
    # known before they settle. Forgive a sliver, as address quotes do.
    covered = Decimal(intent['due_amount']) <= row.usd_amount * Decimal(str(UNDERPAYMENT_TOLERANCE))
    # `underpaid` means everything that was sent has confirmed.
    final = intent['status'] == 'paid' or (intent['status'] == 'underpaid' and covered)
    if final:
        row.settled = True
        row.status = '2'

    if final and row.revoked:
        # Clawed back as unconfirmed, then it confirmed after all.
        reclaimed = (db.session.query(BtcPaymentIntent)
                     .filter_by(address=row.address, revoked=True)
                     .update({'revoked': False}, synchronize_session='fetch'))
        if reclaimed != 1:
            return                      # a concurrent callback got there first
        if not credit(row.user_id, row.quota):
            raise RuntimeError(f'Credit failed for intent {row.intent_id}')
        app.logger.info(f'Re-credited intent {row.intent_id} after confirmation')
        return
    if row.credited:
        return
    if not final:
        if intent['status'] != 'processing' or not covered:
            return
        if unconfirmed_credit_usd(row.user_id) + row.usd_amount > MAX_UNCONFIRMED_CREDIT_USD:
            app.logger.info(f'Intent {row.intent_id} seen, waiting for confirmation')
            return
    if not claim_credit(row):
        return                          # a concurrent callback got there first
    if not credit(row.user_id, row.quota):
        raise RuntimeError(f'Credit failed for intent {row.intent_id}')
    app.logger.info(f'Credited {row.quota} inboxes to {row.user_id} '
                    f'intent={row.intent_id} status={intent["status"]}')


def handle_usdt_callback(txid, addr, status, value):
    if addr.lower() != USDT_ADDRESS.lower():
        app.logger.error(f'USDT callback address mismatch: {addr}')
        return

    # Zero-conf is not credited: wait for confirmation.
    if status < 2:
        return

    # The amount is the attribution. Never the txhash registrant: the address
    # is public and a mempool watcher can register any hash first.
    order = (db.session.query(UsdtOrder)
             .filter(UsdtOrder.expected_value == value,
                     UsdtOrder.credited.is_(False),
                     UsdtOrder.created_at > datetime.utcnow() - timedelta(days=USDT_MATCH_DAYS))
             .with_for_update().first())
    if not order:
        # Wrong amount, or a payment from before orders existed. Credit by
        # hand after checking who sent it.
        app.logger.error(f'Unmatched USDT payment txid={txid} value={value} - credit manually')
        return

    claimed = (db.session.query(UsdtOrder)
               .filter(UsdtOrder.id == order.id, UsdtOrder.credited.is_(False))
               .update({'credited': True, 'credited_at': datetime.utcnow(), 'txhash': txid},
                       synchronize_session='fetch'))
    if claimed != 1:
        return                          # a concurrent callback got there first
    if not credit(order.user_id, order.quota):
        raise RuntimeError(f'Credit failed for USDT order {order.id}')
    app.logger.info(f'Credited {order.quota} inboxes to {order.user_id} '
                    f'order={order.id} txid={txid}')


def callback_secret_ok():
    expected = os.getenv('BLOCKONOMICS_CALLBACK_SECRET', '')
    provided = request.args.get('secret', '')
    return bool(expected) and hmac.compare_digest(provided.encode(), expected.encode())


@payments_bp.route('/intent-callback', methods=['GET'])
def intent_callback():
    """A payment intent changed status. The query string only says which one:
    callbacks are unsigned, so the state itself is read back from the API."""
    if not callback_secret_ok():
        return error_response('Forbidden', 403)
    intent_id = request.args.get('id', '')

    known = db.session.query(BtcPaymentIntent.address).filter_by(intent_id=intent_id).first()
    if not intent_id or not known:
        # Nothing to retry for, so 200. Logged because money may be behind it.
        app.logger.error(f'Callback for unknown intent {intent_id[:64]!r}')
        return jsonify({'message': 'Unknown intent'}), 200

    try:
        intent = fetch_payment_intent(intent_id)
        row = (db.session.query(BtcPaymentIntent)
               .filter_by(intent_id=intent_id).with_for_update().populate_existing().one())
        apply_intent_state(row, intent)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f'Intent callback failed id={intent_id}: {e}')
        return error_response('Internal server error', 500)   # Blockonomics retries
    return jsonify({'message': 'Callback processed'}), 200


@payments_bp.route('/callback', methods=['GET'])
def blockonomics_callback():
    """Blockonomics payment callback: GET, query params, shared secret in the
    URL. There is no signature header."""
    if not callback_secret_ok():
        return error_response('Forbidden', 403)

    txid = request.args.get('txid')
    value = request.args.get('value')
    addr = request.args.get('addr')
    status = request.args.get('status')

    if not txid or value is None or not addr or status is None:
        return error_response('Missing required fields', 400)

    try:
        status_i = int(status)
        value_i = int(value)
    except ValueError:
        return error_response('Malformed status or value', 400)

    crypto = request.args.get('crypto') or 'BTC'   # absence means BTC
    rbf_present = 'rbf' in request.args

    try:
        if not record_callback(txid, addr, str(min(status_i, 2)), value_i, crypto):
            return jsonify({'message': 'Already processed'}), 200

        if crypto == 'USDT':
            handle_usdt_callback(txid, addr, status_i, value_i)
        else:
            handle_btc_callback(txid, addr, status_i, value_i, rbf_present)

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f'Callback processing failed txid={txid} addr={addr}: {e}')
        return error_response('Internal server error', 500)

    return jsonify({'message': 'Callback processed'}), 200
