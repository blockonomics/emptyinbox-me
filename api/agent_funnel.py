"""Where API and MCP accounts stop: registered, made an inbox, got mail, ran
out, opened an order, paid. Read-only.

    cd api && python3 agent_funnel.py --days 30
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from config import app, db
from db_models import BtcPaymentIntent, Inbox, Message, UsdtOrder, User

STEPS = ('accounts', 'made inbox', 'got mail', 'ran out', 'ordered', 'paid')


def funnel(days):
    """{client name: Counter of steps}, for accounts opened in the window."""
    since = datetime.utcnow() - timedelta(days=days)
    users = db.session.query(User).filter(
        User.signup_method.in_(('agent', 'buy')), User.created_at > since).all()
    has_inbox = {k for k, in db.session.query(Inbox.api_key).distinct()}
    has_mail = {k for k, in db.session.query(Inbox.api_key).join(
        Message, Message.inbox == Inbox.inbox).distinct()}
    ordered, paid = set(), set()
    for table in (BtcPaymentIntent, UsdtOrder):
        for user_id, credited in db.session.query(table.user_id, table.credited):
            ordered.add(user_id)
            if credited:
                paid.add(user_id)

    result = defaultdict(Counter)
    for u in users:
        client = (u.signup_client or 'unknown').split('/')[0].lower() or 'unknown'
        reached = (True, u.api_key in has_inbox, u.api_key in has_mail, bool(u.quota_blocks),
                   u.user_id in ordered, u.user_id in paid)
        for name in (client, 'ALL'):
            result[name].update(step for step, hit in zip(STEPS, reached) if hit)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--top', type=int, default=20, help='clients to list')
    args = parser.parse_args()
    with app.app_context():
        result = funnel(args.days)
    print(f'Accounts opened in the last {args.days} days. Messages are kept 7 days, so '
          '"got mail" misses older accounts.\n')
    print(f'{"client":32}' + ''.join(f'{s:>12}' for s in STEPS))
    for name, steps in sorted(result.items(), key=lambda kv: -kv[1]['accounts'])[:args.top + 1]:
        print(f'{name[:31]:32}' + ''.join(f'{steps[s]:12}' for s in STEPS))


if __name__ == '__main__':
    main()
