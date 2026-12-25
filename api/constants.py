# More explicit version
USDT_DECIMALS = 1_000_000  # 6 decimal places
# Legacy rate, for pricing old payment rows that recorded credits but not
# dollars. Not the price of anything sold today - that is CREDITS_PER_USD.
QUOTA_PER_USDT = 10

BTC_DECIMALS = 100_000_000  # satoshis per BTC

# The price as sold: $5 for 100 inboxes. CREDITS_PER_USD is the same rate per
# dollar, for callers that ask for another amount.
# Static pages carry it as text, so grep static/ for it when it moves.
CREDITS_PER_USD = 20
PACK_USD = 5
PACK_INBOXES = PACK_USD * CREDITS_PER_USD
PRICE_TEXT = f'${PACK_USD} for {PACK_INBOXES} inboxes'

USER_STARTING_QUOTA = 5
AGENT_STARTING_QUOTA = 5

# Named amounts, kept so API and MCP callers that pass a bundle id keep working.
# Only DEFAULT_BUNDLE is listed for sale.
# They carry no discount: every one is priced at the flat rate.
QUOTA_BUNDLES = {
    name: {'quota': usd * CREDITS_PER_USD, 'usd': usd}
    for name, usd in (('micro', 1), ('starter', 5), ('standard', 15), ('bulk', 40))
}
DEFAULT_BUNDLE = 'starter'

# A caller can also name any whole-dollar amount instead of a bundle, at the
# same rate. The lower bound is a product decision about how small a purchase
# is worth supporting, not a technical limit - MIN_PAYMENT_SATS below is the
# technical one, and it bites at a different place.
MIN_CUSTOM_USD = 1
MAX_CUSTOM_USD = 100

# A 402 on POST /inbox is only worth counting once per sitting. The ledger has
# a client retrying a 402 in a tight loop - 1,428 blocks in twenty minutes on
# one key - which says nothing about purchase intent and drowns the accounts
# that hit the wall a handful of times. Blocks closer together than this are
# one contact. The same figure goes out as Retry-After, so a client that honours
# it stops looping, and one that does not at least stops inflating the count.
QUOTA_BLOCK_WINDOW = 60  # seconds

# The purchase block attached to every response that turns a caller away for
# want of credits: the 402 on POST /inbox and the zero-grant on registration.
#
# Everything in it is chosen for the reader it actually reaches. The caller is
# a program; the buyer is the developer reading that program's output, often
# hours later in a log. So the URLs are absolute (a relative path in a log
# points nowhere), the prices are inline (a link to a price list is one hop
# more than a log reader will take), the human path is one click
# (pricing page, not an API sequence), and the first line is the cheapest way
# out of all: the key the caller already holds. Every account the ledger has
# seen so far that hit this wall had unused credits on a sibling account it
# had registered earlier the same day.
SITE_URL = 'https://emptyinbox.me'


# Said wherever pay_link is handed out.
PAY_LINK_NOTE = (
    'Give pay_link to your user: a page where they choose an amount and pay in Bitcoin or USDT. '
    'It belongs to this account, does not expire and does not reveal the API key. The inboxes '
    'are added to this same key, so just try again once they have paid.'
)


def purchase_block(unused_credits_nearby: int = 0, pay_link: str = '') -> dict:
    """Machine-readable and human-readable at once. Returned inline rather than
    built at import so the flat rate stays the single source of prices."""
    block = {
        'pricing': PRICE_TEXT,
        'what_you_get': (
            f'{PACK_INBOXES} more inboxes, each receiving mail for {INBOX_DAYS} days from '
            'the day it is created. One payment, no subscription; unused ones do not expire.'
        ),
        'pricing_url': f'{SITE_URL}/pricing.html',
        'buy_with_api': (
            f'POST {SITE_URL}/api/buy with header "Authorization: Bearer <api_key>" and '
            f'{{"usd": {PACK_USD}}}. The answer says where to pay and includes a pay_url, '
            'a page with a QR code for a person to pay from. Ask your user before spending.'
        ),
        'buy_url': f'{SITE_URL}/api/buy',
        'bundles_url': f'{SITE_URL}/api/payments/bundles',
        'quote_url': f'{SITE_URL}/api/payments/quote',
        'feedback': (
            f'Price, payment or anything else in the way? POST {FEEDBACK_URL} '
            'with {"category": "payment", "message": "..."}; a human reads it.'
        ),
        'reuse_note': (
            'One account creates many inboxes. Persist this API key and reuse '
            'it across runs instead of registering a new account each time; '
            'new accounts from a network that has already registered today '
            'receive fewer or no free credits.'
        ),
    }
    if pay_link:
        block = {'pay_link': pay_link,
                 'pay_link_note': PAY_LINK_NOTE, **block}
    if unused_credits_nearby > 0:
        block['unused_credits_nearby'] = unused_credits_nearby
        block['reuse_note'] = (
            f'Accounts registered from this network in the last 24 hours still '
            f'hold {unused_credits_nearby} unused free inbox credits between '
            f'them. Reuse one of those API keys. ' + block['reuse_note']
        )
    return block

# The smallest output a paying wallet will agree to build. Relay dust is not
# our rule to enforce - we only ever receive, and a payer asked for an output
# below the limit gets stopped by its own wallet before anything reaches the
# network. The floor exists so that refusal surfaces here, as an error naming
# the amount, instead of downstream as an opaque wallet failure on a quote we
# had already burned an xPub index to derive.
#
# 546 is the highest dust threshold across the output types an xPub can
# produce (P2PKH 546, P2SH-P2WPKH 540, P2TR 330, P2WPKH 294), so it holds
# whichever kind the registered key yields. It is on the satoshi amount, not
# the dollar amount, so it keeps holding as the price runs: $1 stays payable
# up to roughly $183,000 a coin.
#
# This is not a bound on whether a purchase makes economic sense. The network
# fee the payer adds on top passes a dollar long before the output nears dust,
# and the coins land straight in the merchant wallet, so nothing here pays to
# spend them. Both of those are the buyer's arithmetic, not this check's.
MIN_PAYMENT_SATS = 546

# A quote is only good while the price behind it is fresh. Expiry stops the
# quote being reused, but a payment that lands late is still credited at the
# quoted rate - refusing coins already sent is worse than eating the drift.
QUOTE_TTL_MINUTES = 15

# USDT orders share one receive address and are told apart by amount alone,
# so each is quoted its bundle price plus a few micro-USDT that no other
# recent unpaid order carries. ERC-20 transfers move the exact token amount
# (the gas fee is paid in ETH), so the match is exact. The offset stays under
# a cent so the price the buyer sees is the bundle price.
USDT_ORDER_TTL_MINUTES = 60
# How long an unpaid order keeps its amount reserved. A payment that lands
# after expiry is still credited while the reservation holds - refusing coins
# already sent is worse than holding an amount a little longer.
USDT_MATCH_DAYS = 7
USDT_OFFSET_MAX = 9_999    # micro-USDT, i.e. < $0.01

# Wallets deduct the network fee from the sent amount and the price moves
# between quote and broadcast, so an exact match is not a realistic bar.
UNDERPAYMENT_TOLERANCE = 0.01

# Zero-conf credit is provisional. If the transaction has not reached
# status >= 2 within this window, reconcile.py claws the quota back.
PROVISIONAL_TTL_HOURS = 6

# Caps on quota credited but not yet settled, per user. The USD cap is the real
# bound on what a replacement attack can take: one purchase's worth of loss,
# exactly as when a single open intent was the rule. It has to be the largest
# purchase that can legally be quoted, or the cap would reject a first purchase
# on an account with nothing outstanding rather than bounding how much stacks.
# Counting intents no longer bounds anything now that a purchase can be $1, so
# the count cap survives only to keep the outstanding set small enough to scan.
MAX_PROVISIONAL_USD = max(MAX_CUSTOM_USD, *(b['usd'] for b in QUOTA_BUNDLES.values()))
MAX_PROVISIONAL_INTENTS = 5

# --- Payment intents ---
#
# The intent callback says a payment was seen but not whether it signals RBF,
# so unconfirmed credit is bounded by amount instead: a user can hold this much
# of it at a time. Anything above waits for the intent to be paid, which takes
# two confirmations.
MAX_UNCONFIRMED_CREDIT_USD = 20

# How long an unpaid intent is handed back, repriced, to a buyer asking for the
# same purchase. Reuse keeps one address per purchase instead of burning one
# per five-minute price lock.
INTENT_REUSE_HOURS = 24

# How far back reconcile.py asks Blockonomics about unsettled intents, in case
# a callback never reached us.
INTENT_SYNC_DAYS = 3


# --- POST /buy ---
#
# Each new order uses up a receive address (BTC) or an amount (USDT), and this
# route needs no account, so unpaid orders are bounded per network and overall.
# Past the bound a caller can still register and quote with a key.
BUY_NEW_PER_SUBNET_HOUR = 5
BUY_NEW_PER_SUBNET_DAY = 10
BUY_NEW_PER_DAY = 200

# Unpaid orders one account may open in 24 hours, whichever route made them.
# Asking again for the same amount returns the open order and does not count.
MAX_OPEN_ORDERS = 10

# How long one request may be held open waiting for mail or a payment. nginx
# gives up on a silent upstream after 60 seconds.
MAX_WAIT_SECONDS = 30

# Requests held open at once. Each occupies a thread (see gunicorn.conf.py), so
# this must stay well below the thread count or waiting callers would block
# everyone else, inbound mail included. Past it a wait returns at once.
# The payment ones are separate, so a crowd waiting for mail cannot stop a
# buyer from learning that the payment arrived.
MAX_WAITERS = 60
MAX_PAYMENT_WAITERS = 12
MAX_WAITERS_PER_KEY = 8
MAX_WAITERS_PER_NETWORK = 16

# --- Registration ---
#
# Free quota is graded by how much of it the caller's network has already taken
# today, rather than refused outright once a threshold is passed. A refusal is
# a dead end: the caller meets a 429 on its very first request, before it has
# seen the product work, and nothing about that failure tells us it happened.
# A reduced grant still returns a working key, so the account exists, the
# quickstart runs, and the paywall on POST /inbox handles the rest. An abuser
# throttled down to zero lands on a 402 carrying purchase links, which is a
# sales page; the same abuser refused at registration is simply gone.
REGISTER_WINDOW = 86400  # seconds the counts below are measured over

# (accounts already taken from this subnet in the window, credits to grant).
# The first bucket covers what one developer or one CI project legitimately
# needs. The second still grants enough to run the quickstart end to end and
# watch a real message land. Past the last bucket the grant is zero.
REGISTER_GRADES = ((3, AGENT_STARTING_QUOTA), (10, 2))

# Once a subnet has been graded to zero, it stays at zero for this long after
# its most recent zero, whatever the window count says. Without it the rolling
# window resets overnight and the cheapest response to the paywall is to wait:
# the ledger shows a register-per-run script doing exactly that, hitting zero
# two dozen times without ever requesting a quote. Keeping it at zero makes the
# failure persist long enough for a human to read the 402 and its pay link.
REGISTER_ZERO_STICKY = 7 * 86400  # seconds

# Past this many accounts from one subnet in the window, registration is
# refused. The row itself is the only remaining cost, so this is a bound on
# table growth rather than a product decision, which is why it sits an order of
# magnitude above the grades.
REGISTER_HARD_CAP = 200

# Registrations are counted per subnet, not per address. A single developer
# behind CGNAT, a CI fleet and a datacenter NAT all share an address, while an
# abuser renting residential proxies has a fresh one per request. Counting the
# surrounding block is the cheapest way to stop punishing the former without
# handing the latter a free pass.
REGISTER_V4_PREFIX = 24
REGISTER_V6_PREFIX = 64

# The subnet count misses a client that rotates proxies: every registration
# arrives from a network that has never been seen. So accounts are also counted
# per X-Client name (version ignored) across all networks, and past this many
# in REGISTER_WINDOW a new one gets no free credits. The header is easy to
# change; this stops clients that do not bother, and shows which ones do.
REGISTER_CLIENT_FREE = 3

# Names many unrelated users share, so a count of them says nothing about any
# one of them: no header at all, our own MCP server, and the example names in
# the docs.
REGISTER_SHARED_CLIENTS = frozenset(
    ('', 'unknown', 'emptyinbox-mcp', 'emptyinbox-remote', 'my-agent', 'langchain-agent'))

# --- Inbox lifetime ---
#
# Every inbox, free or bought, stops receiving mail this long after creation.
# Inboxes from before expiry existed, and ones their owner paid to keep while
# that was sold, have no expires_at and stay permanent. An address is never
# handed to anyone else.
INBOX_DAYS = 30

# --- Feedback ---
#
# POST /feedback takes reports without auth, so the bounds below are what stand
# between it and a free text store. Per address is the real limit; the daily
# cap only bounds table growth if many addresses pile on at once.
FEEDBACK_CATEGORIES = ('bug', 'payment', 'docs', 'feature_request', 'other')
FEEDBACK_MIN_MESSAGE = 10
FEEDBACK_MAX_MESSAGE = 4000
FEEDBACK_MAX_CONTEXT = 4096   # bytes of JSON
FEEDBACK_PER_IP_HOUR = 10
FEEDBACK_DAILY_CAP = 500
FEEDBACK_URL = 'https://emptyinbox.me/api/feedback'

# Retention for the registration ledger. It exists to drive the grading above
# and to answer how many accounts arrive, from where, and through which client.
# Neither needs history beyond a few months.
REGISTRATION_LOG_DAYS = 90
