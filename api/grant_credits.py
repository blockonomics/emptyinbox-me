#!/usr/bin/env python3
"""Give an account credits without a payment.

    python3 grant_credits.py USERNAME AMOUNT

Run it on the server, from api/. Adds to the balance; never sets it.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import app, db
from db_models import User

MAX_GRANT = 5000   # catches a slipped zero


def grant(username, amount):
    """Add credits and return the new balance, or None for an unknown user.
    One UPDATE, so an inbox created at the same moment is not overwritten."""
    updated = (db.session.query(User).filter_by(username=username)
               .update({'inbox_quota': User.inbox_quota + amount}, synchronize_session=False))
    if not updated:
        return None
    db.session.commit()
    return db.session.query(User.inbox_quota).filter_by(username=username).scalar()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('username')
    parser.add_argument('amount', type=int)
    args = parser.parse_args()
    if not 1 <= args.amount <= MAX_GRANT:
        parser.error(f'amount must be between 1 and {MAX_GRANT}')

    with app.app_context():
        balance = grant(args.username, args.amount)
    if balance is None:
        sys.exit(f'No account named {args.username!r}')
    print(f'Added {args.amount} credits to {args.username}. Balance: {balance}')


if __name__ == '__main__':
    main()
