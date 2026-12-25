"""How long an account's inboxes live: 30 days on a free account, forever once
it has paid. One payment covers every inbox the account has or will create."""
from datetime import datetime, timedelta

from config import db
from constants import FREE_INBOX_DAYS
from db_models import (BtcPaymentIntent, Inbox, PaymentIntent, PaymentStatus,
                       User, UsdtOrder)


def has_paid(user_id):
    """Whether the account holds a payment that was not taken back."""
    return any(db.session.query(q.exists()).scalar() for q in (
        db.session.query(BtcPaymentIntent).filter_by(user_id=user_id, credited=True, revoked=False),
        db.session.query(UsdtOrder).filter_by(user_id=user_id, credited=True),
        # USDT purchases from before orders existed.
        db.session.query(PaymentIntent).filter_by(
            user_id=user_id, status=PaymentStatus.CONFIRMED.value),
    ))


def new_inbox_dates(user_id):
    """expires_at and kept_at for an inbox created now."""
    now = datetime.utcnow()
    if has_paid(user_id):
        return {'expires_at': None, 'kept_at': now}
    return {'expires_at': now + timedelta(days=FREE_INBOX_DAYS), 'kept_at': None}


def keep_all_inboxes(user):
    """Make every inbox on the account permanent, expired ones included: an
    address is never reissued, so its owner can always have it back. The caller
    commits."""
    db.session.query(Inbox).filter(
        Inbox.api_key == user.api_key, Inbox.expires_at.isnot(None),
    ).update({'expires_at': None, 'kept_at': datetime.utcnow()}, synchronize_session=False)


def undo_keep(user, since):
    """A payment credited at `since` was reversed. Unless another one stands,
    inboxes made permanent from then on go back to 30 days from creation. The
    caller commits, after marking the payment revoked."""
    db.session.flush()
    if has_paid(user.user_id):
        return
    for inbox in db.session.query(Inbox).filter(
            Inbox.api_key == user.api_key, Inbox.expires_at.is_(None), Inbox.kept_at >= since):
        inbox.expires_at = inbox.created_at + timedelta(days=FREE_INBOX_DAYS)
        inbox.kept_at = None
