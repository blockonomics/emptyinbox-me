"""Free credits on registration, per network and per client.

    cd api && python -m unittest test_registration
"""
import os
import tempfile
import unittest

# Before any app import: config reads this once.
os.environ.setdefault('EMPTYINBOX_DB_URI', 'sqlite:///' + os.path.join(
    tempfile.mkdtemp(), 'test.db').replace('\\', '/'))

from config import app, db
from db_models import RegistrationAttempt
from auth import auth_bp

if 'auth' not in app.blueprints:
    app.register_blueprint(auth_bp, url_prefix='/auth')


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        self.addCleanup(db.session.remove)
        assert 'test.db' in str(db.engine.url)
        db.drop_all()
        db.create_all()
        self.http = app.test_client()
        self.net = 0

    def register(self, client=None, ip=None):
        """From a new network each time unless ip is given."""
        self.net += 1
        headers = {'X-Real-IP': ip or f'20.0.{self.net}.1'}
        if client is not None:
            headers['X-Client'] = client
        r = self.http.post('/auth/register', json={}, headers=headers)
        self.assertEqual(r.status_code, 201, r.data)
        return r.json

    def quotas(self, clients):
        return [self.register(c)['inbox_quota'] for c in clients]

    def test_client_rotating_networks_runs_out(self):
        self.assertEqual(self.quotas(['bot/1.0'] * 5), [5, 5, 5, 0, 0])
        self.assertIn('this client', self.register('bot/1.0')['message'])

    def test_version_and_case_do_not_reset_the_count(self):
        self.assertEqual(self.quotas(['bot/1.0', 'Bot/1.1', 'bot', 'bot/2']), [5, 5, 5, 0])

    def test_similar_names_are_separate(self):
        self.assertEqual(self.quotas(['bot'] * 3 + ['bot-two', 'bo%']), [5] * 5)

    def test_shared_names_are_exempt(self):
        for name in (None, '', 'emptyinbox-mcp/1.6.0', 'my-agent/1.0'):
            self.assertEqual(self.quotas([name] * 5), [5] * 5, name)

    def test_client_zero_does_not_mark_the_network(self):
        self.quotas(['bot'] * 3)
        self.assertEqual(self.register('bot', ip='30.0.0.1')['inbox_quota'], 0)
        self.assertEqual(self.register('other', ip='30.0.0.2')['inbox_quota'], 5)

    def test_network_limit_still_applies(self):
        got = [self.register(ip='40.0.0.1')['inbox_quota'] for _ in range(11)]
        self.assertEqual(got, [5] * 3 + [2] * 7 + [0])
        self.assertEqual(db.session.query(RegistrationAttempt).filter_by(outcome='zero').count(), 1)


if __name__ == '__main__':
    unittest.main()
