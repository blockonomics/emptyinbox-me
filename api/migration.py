import sqlite3

DB_PATH = "instance/emptyinbox.db"

def migrate_passkey_challenges():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Challenges are short-lived, so rebuilding the table is cheap - but only
    # do it when the schema is actually stale. This runs on every deploy.
    cur.execute("PRAGMA table_info(passkey_challenges);")
    columns = {row[1] for row in cur.fetchall()}
    if columns and 'operation_type' in columns:
        conn.close()
        print("Migration skipped: passkey_challenges already current.")
        return

    cur.execute("DROP TABLE IF EXISTS passkey_challenges;")

    # Create the new table with updated schema
    cur.execute("""
        CREATE TABLE passkey_challenges (
            challenge_id   VARCHAR(255) NOT NULL,
            username       VARCHAR(255),              -- only for registration
            credential_id  VARCHAR(1000),             -- only for authentication
            challenge      VARCHAR(1000) NOT NULL,    -- Base64url encoded challenge
            operation_type VARCHAR(20) NOT NULL,      -- "registration" or "authentication"
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            expires_at     DATETIME NOT NULL,
            PRIMARY KEY (challenge_id)
        );
    """)

    # Create indexes for both lookup paths
    cur.execute("CREATE INDEX idx_passkey_challenges_username ON passkey_challenges(username);")
    cur.execute("CREATE INDEX idx_passkey_challenges_credential_id ON passkey_challenges(credential_id);")
    cur.execute("CREATE INDEX idx_passkey_challenges_expires ON passkey_challenges(expires_at);")

    conn.commit()
    conn.close()
    print("Migration completed: passkey_challenges table updated.")


def migrate_btc_payments():
    """Create the BTC payment tables. Additive - the USDT payment_intents
    table is left alone."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS btc_payment_intents (
            address           VARCHAR(64) NOT NULL,
            user_id           VARCHAR(255) NOT NULL,
            bundle            VARCHAR(32) NOT NULL,
            quota             INTEGER NOT NULL,
            usd_amount        INTEGER NOT NULL,
            expected_satoshis BIGINT NOT NULL,
            received_satoshis BIGINT NOT NULL DEFAULT 0,
            status            VARCHAR(1) NOT NULL DEFAULT '0',
            credited          BOOLEAN NOT NULL DEFAULT 0,
            settled           BOOLEAN NOT NULL DEFAULT 0,
            revoked           BOOLEAN NOT NULL DEFAULT 0,
            txid              VARCHAR(66),
            created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
            expires_at        DATETIME NOT NULL,
            credited_at       DATETIME,
            PRIMARY KEY (address)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_btc_intents_user ON btc_payment_intents(user_id);")

    # Composite key: one transaction can pay several of our addresses, and each
    # (txid, addr, status) is delivered once on success plus retries.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payment_callbacks (
            txid     VARCHAR(66) NOT NULL,
            addr     VARCHAR(64) NOT NULL,
            status   VARCHAR(1) NOT NULL,
            value    BIGINT,
            crypto   VARCHAR(8),
            seen_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (txid, addr, status)
        );
    """)

    conn.commit()
    conn.close()
    print("Migration completed: btc_payment_intents and payment_callbacks created.")


def migrate_registration_tracking():
    """Signup provenance on users, plus the registration ledger.

    Additive in both directions: the columns are nullable, and the counters
    default to zero, so rows written before this migration keep working and
    simply carry no origin."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("PRAGMA table_info(users);")
    columns = {row[1] for row in cur.fetchall()}

    additions = [
        ("signup_method", "VARCHAR(16)"),
        ("signup_ip", "VARCHAR(64)"),
        ("signup_client", "VARCHAR(64)"),
        ("quota_blocks", "INTEGER NOT NULL DEFAULT 0"),
        ("last_quota_block_at", "DATETIME"),
    ]
    for name, ddl in additions:
        if name not in columns:
            cur.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl};")

    # Drives the free-quota grading on POST /auth/register and is the only
    # place a refused registration is recorded - those never become a row in
    # users, so no other table can show they happened.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS registration_attempts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            subnet        VARCHAR(64) NOT NULL,
            ip            VARCHAR(64),
            client        VARCHAR(64),
            username      VARCHAR(255),
            outcome       VARCHAR(16) NOT NULL,
            granted_quota INTEGER NOT NULL DEFAULT 0,
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    # The grading query filters on both columns together on every registration.
    cur.execute("CREATE INDEX IF NOT EXISTS idx_registration_attempts_subnet "
                "ON registration_attempts(subnet, created_at);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_registration_attempts_created "
                "ON registration_attempts(created_at);")

    conn.commit()
    conn.close()
    print("Migration completed: signup tracking columns and registration_attempts.")


def migrate_feedback():
    """Tickets from POST /feedback. New table, nothing else touched."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id         VARCHAR(16) NOT NULL,
            api_key    VARCHAR(250),
            category   VARCHAR(32) NOT NULL,
            message    TEXT NOT NULL,
            tool       VARCHAR(64),
            error      VARCHAR(1000),
            context    JSON,
            contact    VARCHAR(255),
            ip         VARCHAR(64),
            client     VARCHAR(64),
            status     VARCHAR(16) NOT NULL DEFAULT 'open',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (id)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_feedback_api_key ON feedback(api_key);")
    # The per-address rate limit filters on both on every submission.
    cur.execute("CREATE INDEX IF NOT EXISTS idx_feedback_ip ON feedback(ip, created_at);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);")
    conn.commit()
    conn.close()
    print("Migration completed: feedback table.")


def migrate_inbox_expiry():
    """Expiry on inboxes. Existing rows get NULL expires_at, which means
    permanent: nobody loses an address they already have."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(inboxes);")
    columns = {row[1] for row in cur.fetchall()}
    for name in ("expires_at", "kept_at"):
        if name not in columns:
            cur.execute(f"ALTER TABLE inboxes ADD COLUMN {name} DATETIME;")
    # The primary key leads with api_key, so lookups by address alone - every
    # inbound mail, and the uniqueness check on create - had no index.
    cur.execute("CREATE INDEX IF NOT EXISTS idx_inboxes_inbox ON inboxes(inbox);")
    conn.commit()
    conn.close()
    print("Migration completed: inbox expiry columns.")


def migrate_usdt_value():
    """The USDT amount actually paid, in micro-USDT. Quota no longer maps to
    dollars at a flat rate once USDT uses the bundle rates, so the history can
    no longer work the price back out of it. Existing rows stay NULL and were
    all bought at the old flat rate, which the readers fall back to."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(payment_intents);")
    columns = {row[1] for row in cur.fetchall()}
    if "value" not in columns:
        cur.execute("ALTER TABLE payment_intents ADD COLUMN value BIGINT;")
    conn.commit()
    conn.close()
    print("Migration completed: payment_intents.value.")


def migrate_usdt_orders():
    """USDT orders tied to the buyer by a unique amount. New table; the old
    payment_intents rows stay as purchase history."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS usdt_orders (
            id             VARCHAR(32) NOT NULL,
            user_id        VARCHAR(255) NOT NULL,
            bundle         VARCHAR(32) NOT NULL,
            quota          INTEGER NOT NULL,
            usd_amount     INTEGER NOT NULL,
            expected_value BIGINT NOT NULL,
            credited       BOOLEAN NOT NULL DEFAULT 0,
            txhash         VARCHAR(66),
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            expires_at     DATETIME NOT NULL,
            credited_at    DATETIME,
            PRIMARY KEY (id)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_usdt_orders_user ON usdt_orders(user_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_usdt_orders_value ON usdt_orders(expected_value);")
    conn.commit()
    conn.close()
    print("Migration completed: usdt_orders.")


def migrate_btc_intent_id():
    """Payment intent id on BTC purchases. NULL on address-based quotes."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(btc_payment_intents);")
    columns = {row[1] for row in cur.fetchall()}
    if "intent_id" not in columns:
        cur.execute("ALTER TABLE btc_payment_intents ADD COLUMN intent_id VARCHAR(64);")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_btc_intents_intent_id "
                "ON btc_payment_intents(intent_id);")
    conn.commit()
    conn.close()
    print("Migration completed: btc_payment_intents.intent_id.")


def migrate_paid_inboxes():
    """Inboxes on an account that has paid never expire. Applies that to the
    accounts that paid before it was true; later ones are handled on payment.
    Mirrors has_paid() in lifetime.py."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        UPDATE inboxes SET expires_at = NULL, kept_at = CURRENT_TIMESTAMP
        WHERE expires_at IS NOT NULL AND api_key IN (
            SELECT api_key FROM users WHERE user_id IN (
                SELECT user_id FROM btc_payment_intents WHERE credited = 1 AND revoked = 0
                UNION SELECT user_id FROM usdt_orders WHERE credited = 1
                UNION SELECT user_id FROM payment_intents WHERE status = '2'));
    """)
    print(f"Migration completed: {cur.rowcount} inboxes on paid accounts made permanent.")
    conn.commit()
    conn.close()


def main():
    """Every migration is idempotent, so a deploy runs the whole set."""
    migrate_passkey_challenges()
    migrate_btc_payments()
    migrate_registration_tracking()
    migrate_feedback()
    migrate_inbox_expiry()
    migrate_usdt_value()
    migrate_usdt_orders()
    migrate_btc_intent_id()
    migrate_paid_inboxes()


if __name__ == "__main__":
    main()
