from flask import request, jsonify
from config import app,db
from db_models import Message, Inbox, User
from email.parser import Parser
from datetime import datetime, timedelta
from uuid import uuid4
from functools import wraps
from flask import abort
import time
import os
import json
import random
import re
import sqlite3
import logging
from words import adjectives, nouns
from auth_utils import auth_required, get_api_key_from_token
from constants import (purchase_block, INBOX_DAYS, MAX_WAIT_SECONDS, PRICE_TEXT,
                       QUOTA_BLOCK_WINDOW, SITE_URL)
from sqlalchemy import literal_column, or_, tuple_
import message_parse

FLASK_ENV = os.getenv('FLASK_ENV', 'production')
IS_DEV = FLASK_ENV == 'development'
url_prefix = '/api' if IS_DEV else ''

# Allow CORS for development
if IS_DEV:
    from flask_cors import CORS
    CORS(
        app,
        supports_credentials=True,
        origins=["http://localhost:8000", "http://localhost:8080", "http://localhost:5173", "null"]
    )


if __name__ != '__main__':
    gunicorn_logger = logging.getLogger('gunicorn.error')
    app.logger.handlers = gunicorn_logger.handlers
    app.logger.setLevel(gunicorn_logger.level)

# Import blueprints
from auth import auth_bp, client_ip, subnet_key, unused_credits_nearby
from payments import pay_link, payments_bp
from feedback import feedback_bp
from buy import buy_bp
from mcp_http import mcp_bp
from waiting import skipped, wait_until

DOMAIN = os.getenv('DOMAIN')

app.register_blueprint(auth_bp, url_prefix=url_prefix + '/auth')
app.register_blueprint(payments_bp, url_prefix=url_prefix + '/payments')
app.register_blueprint(feedback_bp, url_prefix=url_prefix + '/feedback')
app.register_blueprint(buy_bp, url_prefix=url_prefix + '/buy')
app.register_blueprint(mcp_bp, url_prefix=url_prefix + '/mcp')


@app.errorhandler(401)
def unauthorized(_):
    '''Flask answers with an HTML page. The caller is a program, and most have
    simply not registered yet, so say how.'''
    return jsonify({
        'error': 'unauthorized',
        'message': ('Missing or unknown API key. Send it as "Authorization: Bearer <api_key>". '
                    f'No key yet? POST {SITE_URL}/api/auth/register with body {{}} returns one '
                    'with free inboxes; no email or browser needed.'),
        'register_url': f'{SITE_URL}/api/auth/register',
        'docs_url': f'{SITE_URL}/llms.txt',
    }), 401


@app.errorhandler(404)
def not_found(_):
    return jsonify({'error': 'not_found', 'message': 'No such endpoint.',
                    'docs_url': f'{SITE_URL}/llms.txt'}), 404


@app.errorhandler(405)
def method_not_allowed(e):
    allowed = ', '.join(sorted(set(e.valid_methods or ()) - {'HEAD', 'OPTIONS'}))
    return jsonify({'error': 'method_not_allowed', 'message': f'Use {allowed} here.',
                    'docs_url': f'{SITE_URL}/llms.txt'}), 405, {'Allow': allowed}


@app.errorhandler(500)
def internal_error(_):
    db.session.rollback()
    return jsonify({'error': 'internal_error', 'message': 'Something broke on our side. Try again.',
                    'feedback': f'If it keeps happening, tell us: POST {SITE_URL}/api/feedback'}), 500


@app.after_request
def announce_skipped_wait(response):
    '''Too many callers were waiting, so this one was answered at once. Say so,
    or it would ask again in a tight loop.'''
    if skipped():
        response.headers['Retry-After'] = '5'
    return response


MAX_MESSAGE_LIMIT = 200
DEFAULT_MESSAGE_LIMIT = 50


def decode_content(blob):
    '''The stored blob as a dict, or None when it can't be read.'''
    if not blob:
        return {}
    try:
        return json.loads(blob.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        return None


def bool_arg(name, default=True):
    raw = request.args.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ('0', 'false', 'no', 'off')


def int_arg(name, default=None, minimum=None, maximum=None):
    raw = request.args.get(name)
    if raw is None or raw == '':
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    value = max(-2**53, min(2**53, value))      # what SQLite can take
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


@app.route(f'{url_prefix}/health', methods=['GET'])
def health():
    '''Whether the service can write, not just whether it answers.

    Reads keep working when the database is not writable, so the site looks up
    while every signup, inbox and inbound email fails. That went unnoticed for
    days once, with gunicorn running as a user that could not write the file.
    A fresh connection is opened each time because SQLite silently falls back
    to read-only when it cannot open for writing, and a pooled connection would
    hide that; mode=rw turns the fallback into an error instead. BEGIN IMMEDIATE
    takes the write lock, catching a writer that is stuck holding it, and the
    directory check covers the journal file SQLite creates beside the database.'''
    db_path = db.engine.url.database
    try:
        if not os.access(os.path.dirname(db_path), os.W_OK):
            raise PermissionError('database directory is not writable')
        conn = sqlite3.connect(f'file:{db_path}?mode=rw', uri=True, timeout=2,
                               isolation_level=None)
        try:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('ROLLBACK')
        finally:
            conn.close()
    except Exception as e:
        app.logger.error(f"Health check failed: {e}")
        return jsonify({'status': 'error', 'db': 'not_writable'}), 503
    return jsonify({'status': 'ok', 'db': 'writable'}), 200


@app.route(f'{url_prefix}/messages', methods=['GET'])
@auth_required
def get_messages(token):
    '''List messages newest first, already parsed into code/links/text.

    Filters (inbox, after, since, max_age, limit) run in SQL rather than in the caller,
    so an agent polling for one verification email doesn't have to pull down
    every message it has ever received to find it. With `wait` the request is
    held open until something matches.
    '''
    api_key = get_api_key_from_token(token)
    inbox = (request.args.get('inbox') or '').strip().lower() or None
    wait = int_arg('wait', 0, minimum=0, maximum=MAX_WAIT_SECONDS)
    after = request.args.get('after') or None
    problem = filter_problem(api_key, inbox, after, wait)
    if problem:
        error, message, code = problem
        return jsonify({'error': error, 'message': message}), code
    return find_messages(
        api_key,
        inbox=inbox,
        after=after,
        since=int_arg('since'),
        max_age=int_arg('max_age', minimum=1),
        limit=int_arg('limit', DEFAULT_MESSAGE_LIMIT, minimum=1, maximum=MAX_MESSAGE_LIMIT),
        include_body=bool_arg('include_body', True),
        wait=wait,
    )


def filter_problem(api_key, inbox, after, wait):
    '''(error, message, status) for a filter that can never match, else None.
    Without this it would look exactly like mail that has not come yet.'''
    if inbox:
        row = db.session.query(Inbox).filter_by(api_key=api_key, inbox=inbox).first()
        if not row:
            return ('unknown_inbox', f'{inbox} is not an inbox on this account. '
                    f'GET {SITE_URL}/api/inboxes lists them.', 404)
        if wait and row.is_expired():
            return ('inbox_expired', f'{inbox} has expired and receives no more mail. '
                    'Create a new inbox.', 410)
    if after and not position(api_key, after):
        return ('unknown_message', f'after={after} is not a message on this account. It may have '
                'been deleted: messages are kept 7 days. Leave it out.', 400)
    return None


ROWID = literal_column('messages.rowid')


def position(api_key, message_id):
    '''Where a message stands in order of arrival. Timestamps are whole
    seconds, so SQLite's row number separates mail from the same second.'''
    return db.session.execute(
        db.select(Message.timestamp, ROWID).join(Inbox, Message.inbox == Inbox.inbox)
        .filter(Inbox.api_key == api_key, Message.id == message_id)).first()


def find_messages(api_key, inbox=None, after=None, since=None, max_age=None,
                  limit=DEFAULT_MESSAGE_LIMIT, include_body=True, wait=0):
    query = db.select(
        Message.id, Message.inbox, Message.subject, Message.content, Message.timestamp
    ).join(Inbox, Message.inbox == Inbox.inbox).filter(Inbox.api_key == api_key)
    if inbox:
        query = query.filter(Message.inbox == inbox)
    if after:
        query = query.filter(tuple_(Message.timestamp, ROWID) > tuple_(*position(api_key, after)))
    if since is not None:
        query = query.filter(Message.timestamp > since)
    if max_age is not None:
        # Measured from when the call arrived, so a message cannot age out of
        # the window while the call waits.
        query = query.filter(Message.timestamp >= int(time.time()) - max_age)
    query = query.order_by(Message.timestamp.desc(), ROWID.desc()).limit(limit)

    rows = wait_until(lambda: db.session.execute(query).all(), wait, api_key)
    return [message_parse.normalize(
        row.id, row.inbox, row.subject, row.timestamp,
        # Malformed blob: still list the message so the id stays reachable.
        decode_content(row.content) or {}, include_body) for row in rows]

@app.route(f'{url_prefix}/message/<msgid>', methods=['GET'])
@auth_required
def get_message(token, msgid):
    '''One message. `format=json` (default), `text` for a flat prompt-ready
    rendering, or `raw` for the untouched stored MIME parts.'''
    api_key = get_api_key_from_token(token)
    row = db.session.query(
        Message.id,
        Message.inbox,
        Message.subject,
        Message.content,
        Message.timestamp
    ).join(
        Inbox, Message.inbox == Inbox.inbox
    ).filter(
        Inbox.api_key == api_key
    ).filter(
        Message.id == msgid
    ).first()

    if not row:
        return jsonify({'error': 'not_found', 'message': "msgid doesn't exist"}), 404

    fmt = (request.args.get('format') or 'json').lower()
    if fmt == 'raw':
        return row.content or b'{}', 200, {'Content-Type': 'application/json'}

    content_json = decode_content(row.content)
    if content_json is None:
        return jsonify({'error': 'unreadable_content', 'id': row.id}), 500

    message = message_parse.normalize(
        row.id, row.inbox, row.subject, row.timestamp, content_json,
        include_headers=True
    )

    if fmt == 'text':
        return message_parse.to_plain_text(message), 200, {
            'Content-Type': 'text/plain; charset=utf-8'
        }

    return jsonify(message), 200

def get_mailboxname():
    adjective_part = '.'.join(random.choices(adjectives, k=2))
    noun = random.choice(nouns)
    return f'{adjective_part}.{noun}'

def unused_address():
    '''An address no account has ever held.

    The name space is about two million, so by a few thousand inboxes a random
    draw starts landing on taken names. Without this check two keys could hold
    one address and both read its mail, since messages are matched on the
    address alone. Expired rows count as taken: an address that once received
    someone's password resets must never be handed to anyone else.'''
    for _ in range(20):
        candidate = f'{get_mailboxname()}@{DOMAIN}'
        if not db.session.query(Inbox.inbox).filter(Inbox.inbox == candidate).first():
            return candidate
    return None

def consume_quota(api_key):
    """Spend one inbox credit, returning False if there were none left.

    The check and the decrement have to be a single statement. Split in two,
    concurrent requests both read a positive balance and both decrement it,
    driving the quota negative and handing out inboxes nobody paid for."""
    spent = db.session.query(User).filter(
        User.api_key == api_key,
        User.inbox_quota > 0,
    ).update({"inbox_quota": User.inbox_quota - 1}, synchronize_session=False)
    return spent > 0

def record_quota_block(api_key):
    """Note that this account asked for an inbox it could not afford.

    Counted rather than stamped alone, because how many times an account came
    back and hit the wall says more about intent than the fact it happened
    once. A retry inside QUOTA_BLOCK_WINDOW of the last block is the same
    contact, not a new one, so it is not counted. Failure here is swallowed:
    losing a funnel datapoint must never turn into a failed API call for the
    user."""
    try:
        now = datetime.utcnow()
        db.session.query(User).filter(
            User.api_key == api_key,
            or_(User.last_quota_block_at.is_(None),
                User.last_quota_block_at < now - timedelta(seconds=QUOTA_BLOCK_WINDOW)),
        ).update(
            {
                "quota_blocks": User.quota_blocks + 1,
                "last_quota_block_at": datetime.utcnow(),
            },
            synchronize_session=False,
        )
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Could not record quota block: {e}")


@app.route(f'{url_prefix}/inbox', methods=['POST']) 
@auth_required
def create_mailbox(token):
    '''Creates new inbox'''
    return create_inbox(get_api_key_from_token(token),
                        as_json=(request.args.get('format') or '').lower() == 'json')


def create_inbox(api_key, as_json=False):
    if not consume_quota(api_key):
        # Hitting the paywall is the only moment a free account states that it
        # wants something it has to pay for, so it is worth recording. Without
        # this the accounts table cannot distinguish an account that ran out
        # and stopped from one that never tried.
        record_quota_block(api_key)
        # 402 so an agent can tell "out of quota, here is how to buy more"
        # apart from "not allowed". The body is written for the developer who
        # reads it in the agent's log, not for the agent: absolute links,
        # prices inline, and the reuse note first, because every account that
        # has hit this so far did so with free credits left on a sibling key.
        body = {
            'error': 'insufficient_quota',
            'message': (
                'No inboxes left on this API key. Reuse another key you hold '
                f'with inboxes left, or buy more in Bitcoin or USDT: {PRICE_TEXT}.'
            ),
        }
        # Same lookup the zero-grant registration does, so a key that ran dry
        # is told when a sibling key from its network still holds credits
        # rather than only being told one might.
        user = db.session.query(User).filter_by(api_key=api_key).one()
        body.update(purchase_block(unused_credits_nearby(subnet_key(client_ip())), pay_link(user)))
        resp = jsonify(body)
        resp.headers['Retry-After'] = str(QUOTA_BLOCK_WINDOW)
        return resp, 402
    email_address = unused_address()
    if not email_address:
        db.session.rollback()
        return jsonify({'error': 'address_unavailable',
                        'message': 'Could not allocate a free address. Retry.'}), 503
    # The credit was spent above and is committed with the inbox it paid for,
    # so a failed insert takes the decrement down with it.
    inbox = Inbox(api_key=api_key, inbox=email_address,
                  expires_at=datetime.utcnow() + timedelta(days=INBOX_DAYS))
    db.session.add(inbox)
    db.session.commit()

    # Plain text stays the default body: every client written so far reads the
    # address straight off it. The expiry rides in headers for those, and in
    # full under format=json for clients that want to tell their user.
    if as_json:
        body = inbox.to_dict()
        body['note'] = (
            f'Expires in {INBOX_DAYS} days and then stops receiving mail, password '
            'resets included. Do not use it for an account you mean to keep.'
        )
        return jsonify(body), 201
    return email_address, 201, {
        'X-Inbox-Expires-At': inbox.to_dict()['expires_at'],
    }

@app.route(f'{url_prefix}/inboxes', methods=['GET']) 
@auth_required
def get_mailboxes(token):
    '''Get inboxes belonging to the authenticated user, ordered by newest first'''
    api_key = get_api_key_from_token(token)
    inboxes = db.session.execute(
        db.select(Inbox)
          .filter(Inbox.api_key == api_key)
          .order_by(Inbox.created_at.desc())
    ).scalars().all()

    return [inbox.to_dict() for inbox in inboxes]

def query_inbox(inbox):
    '''Whether this address should accept mail: it exists and has not expired.'''
    return db.session.execute(
        db.select(Inbox.inbox).filter(
            Inbox.inbox == inbox,
            db.or_(Inbox.expires_at.is_(None), Inbox.expires_at > datetime.utcnow()),
        )
    ).first()

@app.route('/email', methods=['POST'])
def create_email():
    email_data = request.json
    secret = (request.headers.get('Authorization') or '').split(' ')[-1]

    if secret != os.getenv('SECRET'):
       return '', 403
    for recipient in email_data['recipients']:
        if query_inbox(recipient):
            msg_id = str(uuid4()).replace('-', '')[:16]
            timestamp = int(time.time())
            subject = email_data.get("headers", {}).get("Subject")
            db.session.add(Message(id=msg_id, inbox=recipient, timestamp=timestamp, 
                                   subject = subject,
                                   content=json.dumps(email_data).encode()))
            db.session.commit()

    return '', 201

if __name__ == '__main__':
    os.environ['THREADED_SERVER'] = '1'     # Flask's own server is threaded
    app.run(port=5000, use_reloader=True)
