# Updated auth.py with proper username and passkey support

from flask import Blueprint, request, jsonify, make_response
from datetime import datetime, timedelta
import os, secrets, threading, time, hashlib, base64, json, ipaddress
from eth_account.messages import encode_defunct
from eth_account import Account
from config import db, app
from urllib.parse import urlparse
from sqlalchemy import func
import traceback
from auth_utils import auth_required

from db_models import (AuthChallenge, UserSession, User, PaymentIntent, PaymentStatus,
                       PasskeyCredential, PasskeyChallenge, BtcPaymentIntent, UsdtOrder,
                       RegistrationAttempt)
from constants import (USER_STARTING_QUOTA, AGENT_STARTING_QUOTA, QUOTA_PER_USDT, USDT_DECIMALS,
                       REGISTER_WINDOW, REGISTER_GRADES, REGISTER_HARD_CAP,
                       REGISTER_ZERO_STICKY, REGISTER_CLIENT_FREE, REGISTER_SHARED_CLIENTS,
                       REGISTER_V4_PREFIX, REGISTER_V6_PREFIX, SITE_URL, purchase_block)
from payments import pay_link

# Add these imports for passkey functionality
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, rsa, padding
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import cbor2

auth_bp = Blueprint('auth', __name__)
DOMAIN = os.getenv('DOMAIN', 'emptyinbox.me')
RP_NAME = os.getenv('RP_NAME', 'EmptyInbox.me')

FLASK_ENV = os.getenv('FLASK_ENV', 'production')
IS_DEV = FLASK_ENV == 'development'
URL_SCHEME = 'http://' if IS_DEV else 'https://'

# --- Utility Functions ---
def generate_nonce() -> str:
    return str(100_000_000 + secrets.randbelow(900_000_000))

def create_user_token(identifier: str) -> str:
    """64 hex chars from the OS CSPRNG. API keys take the first 32. The
    identifier is unused: deriving a token from a username and a timestamp
    left only ~20 bits of randomness to guess."""
    return secrets.token_hex(32)

def error_response(message: str, code: int = 400):
    return jsonify({'error': message}), code

def get_authenticated_user():
    """Resolve the request's session token or API key to a (user, session) pair.

    Returns (None, None) when the request carries no valid credential.
    """
    token = request.cookies.get("session_token") or request.headers.get("X-API-Key", "").strip()
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
        elif auth_header:
            token = auth_header
    if not token:
        return None, None

    session = db.session.query(UserSession).filter_by(token=token).first()
    if session and session.expires_at > datetime.utcnow():
        user = db.session.query(User).filter_by(user_id=session.user_id).first()
        if user:
            return user, session

    user = db.session.query(User).filter_by(api_key=token).first()
    if user:
        return user, None

    return None, None

def cleanup_expired_auth_records():
    """Deletes expired AuthChallenge, UserSession, and PasskeyChallenge records."""
    try:
        now = datetime.utcnow()

        expired_challenges = AuthChallenge.query.filter(
            AuthChallenge.expires_at < now
        ).count()
        AuthChallenge.query.filter(
            AuthChallenge.expires_at < now
        ).delete()

        expired_passkey_challenges = PasskeyChallenge.query.filter(
            PasskeyChallenge.expires_at < now
        ).count()
        PasskeyChallenge.query.filter(
            PasskeyChallenge.expires_at < now
        ).delete()

        expired_sessions = UserSession.query.filter(
            UserSession.expires_at < now
        ).count()
        UserSession.query.filter(
            UserSession.expires_at < now
        ).delete()

        db.session.commit()

        if expired_challenges > 0 or expired_sessions > 0 or expired_passkey_challenges > 0:
            app.logger.info(
                f"Cleaned up {expired_challenges} auth challenges, "
                f"{expired_passkey_challenges} passkey challenges, and "
                f"{expired_sessions} expired sessions"
            )
    except Exception as e:
        db.session.rollback()
        app.logger.exception("Cleanup failed")
        raise

# --- Passkey Utility Functions ---
def generate_challenge() -> bytes:
    """Generate a cryptographically secure random challenge."""
    return os.urandom(32)

def base64url_decode(data: str) -> bytes:
    """Decode base64url string to bytes."""
    # Add padding if needed
    padding = 4 - len(data) % 4
    if padding != 4:
        data += '=' * padding
    return base64.urlsafe_b64decode(data.replace('-', '+').replace('_', '/'))

def base64url_encode(data: bytes) -> str:
    """Encode bytes to base64url string."""
    return base64.urlsafe_b64encode(data).decode().rstrip('=')

def generate_user_id() -> str:
    """Generate a unique user ID for passkey registration."""
    return base64url_encode(os.urandom(32))

def get_rp_id_from_domain(domain: str) -> str:
    """Extract RP ID from domain, handling ports properly."""
    # Remove protocol if present
    if '://' in domain:
        domain = domain.split('://', 1)[1]
    # Remove port if present
    if ':' in domain:
        domain = domain.split(':', 1)[0]
    return domain

def extract_public_key_from_auth_data(auth_data: bytes) -> str:
    """Extract the public key from authenticator data."""
    try:
        # AuthData structure:
        # rpIdHash (32) + flags (1) + signCount (4) + attestedCredentialData (variable)
        if len(auth_data) < 37:
            raise ValueError("Auth data too short")
        
        flags = auth_data[32]
        attested_credential_data_included = bool(flags & 0x40)
        
        if not attested_credential_data_included:
            raise ValueError("No attested credential data")
        
        # Skip to attested credential data (after rpIdHash + flags + signCount)
        offset = 37
        
        # AAGUID (16 bytes)
        aaguid = auth_data[offset:offset+16]
        offset += 16
        
        # Credential ID length (2 bytes, big endian)
        cred_id_len = int.from_bytes(auth_data[offset:offset+2], 'big')
        offset += 2
        
        # Credential ID
        credential_id = auth_data[offset:offset+cred_id_len]
        offset += cred_id_len
        
        # Public key (CBOR encoded)
        public_key_cbor = auth_data[offset:]
        public_key = cbor2.loads(public_key_cbor)
        
        # Return base64 encoded public key for storage
        return base64url_encode(cbor2.dumps(public_key))
        
    except Exception as e:
        app.logger.error(f"Failed to extract public key: {e}")
        return None

def verify_passkey_registration(credential_data: dict, challenge: bytes) -> tuple[bool, dict]:
    """Verify passkey registration data with enhanced error handling."""
    try:
        # Decode the response data
        attestation_object = base64url_decode(credential_data['response']['attestationObject'])
        client_data_json = base64url_decode(credential_data['response']['clientDataJSON'])
        
        # Parse client data
        client_data = json.loads(client_data_json.decode())
        
        app.logger.info(f"Registration verification - Origin: {client_data.get('origin')}, Expected: {URL_SCHEME}{DOMAIN}")
        
        # Verify challenge
        received_challenge = base64url_decode(client_data['challenge'])
        if received_challenge != challenge:
            app.logger.error("Challenge mismatch in passkey registration")
            return False, {}
        
        # Verify origin with more flexible matching
        expected_origin = f"{URL_SCHEME}{DOMAIN}"
        received_origin = client_data['origin']
        
        # Handle port variations in development
        if IS_DEV and received_origin.startswith('http://localhost'):
            app.logger.info("Development mode: allowing localhost origin")
        elif received_origin != expected_origin:
            app.logger.error(f"Origin mismatch: expected {expected_origin}, got {received_origin}")
            return False, {}
        
        # Verify type
        if client_data.get('type') != 'webauthn.create':
            app.logger.error(f"Wrong ceremony type: expected 'webauthn.create', got {client_data.get('type')}")
            return False, {}
        
        # Parse attestation object and extract public key
        try:
            attestation = cbor2.loads(attestation_object)
            auth_data = attestation['authData']
            
            # Bind the ceremony to this relying party and require user presence
            rp_id = get_rp_id_from_domain(DOMAIN)
            if auth_data[:32] != hashlib.sha256(rp_id.encode()).digest():
                app.logger.error("rpIdHash mismatch in passkey registration")
                return False, {}
            if not auth_data[32] & 0x01:
                app.logger.error("User presence flag not set in passkey registration")
                return False, {}
            
            # Extract the actual public key
            public_key = extract_public_key_from_auth_data(auth_data)
            
            if not public_key:
                app.logger.error("Failed to extract public key from attestation")
                return False, {}
            
            return True, {
                'credential_id': credential_data['id'],
                'public_key': public_key,
                'attestation_object': attestation_object,
                'client_data': client_data,
                'auth_data': auth_data
            }
        except Exception as e:
            app.logger.error(f"Failed to parse attestation object: {e}")
            return False, {}
        
    except Exception as e:
        app.logger.error(f"Passkey registration verification failed: {e}")
        return False, {}

def verify_passkey_signature(credential_data: dict, challenge: bytes) -> tuple[bool, dict]:
    """Verify passkey authentication signature with enhanced error handling."""
    try:
        # Decode the response data
        authenticator_data = base64url_decode(credential_data['response']['authenticatorData'])
        client_data_json = base64url_decode(credential_data['response']['clientDataJSON'])
        signature = base64url_decode(credential_data['response']['signature'])
        
        # Parse client data
        client_data = json.loads(client_data_json.decode())
        
        app.logger.info(f"Authentication verification - Origin: {client_data.get('origin')}, Expected: {URL_SCHEME}{DOMAIN}")
        
        # Verify challenge
        received_challenge = base64url_decode(client_data['challenge'])
        if received_challenge != challenge:
            app.logger.error("Challenge mismatch in passkey verification")
            return False, {}
        
        # Verify origin with more flexible matching
        expected_origin = f"{URL_SCHEME}{DOMAIN}"
        received_origin = client_data['origin']
        
        # Handle port variations in development
        if IS_DEV and received_origin.startswith('http://localhost'):
            app.logger.info("Development mode: allowing localhost origin")
        elif received_origin != expected_origin:
            app.logger.error(f"Origin mismatch: expected {expected_origin}, got {received_origin}")
            return False, {}
        
        # Verify type
        if client_data.get('type') != 'webauthn.get':
            app.logger.error(f"Wrong ceremony type: expected 'webauthn.get', got {client_data.get('type')}")
            return False, {}
        
        # Bind the assertion to this relying party and require user presence
        rp_id = get_rp_id_from_domain(DOMAIN)
        if authenticator_data[:32] != hashlib.sha256(rp_id.encode()).digest():
            app.logger.error("rpIdHash mismatch in passkey authentication")
            return False, {}
        if not authenticator_data[32] & 0x01:
            app.logger.error("User presence flag not set in passkey authentication")
            return False, {}
        
        return True, {
            'credential_id': credential_data['id'],
            'authenticator_data': authenticator_data,
            'client_data': client_data,
            'signature': signature
        }
        
    except Exception as e:
        app.logger.error(f"Passkey signature verification failed: {e}")
        return False, {}

def verify_assertion_signature(public_key_b64: str, authenticator_data: bytes,
                               client_data_json: bytes, signature: bytes) -> bool:
    """Cryptographically verify a WebAuthn assertion against the stored COSE key.

    The signed payload is authenticatorData || SHA256(clientDataJSON).
    """
    try:
        cose_key = cbor2.loads(base64url_decode(public_key_b64))
        signed_data = authenticator_data + hashlib.sha256(client_data_json).digest()
        kty = cose_key.get(1)
        alg = cose_key.get(3)

        if kty == 2:  # EC2
            curve = {1: ec.SECP256R1, 2: ec.SECP384R1}.get(cose_key.get(-1))
            if curve is None:
                app.logger.error(f"Unsupported EC curve: {cose_key.get(-1)}")
                return False
            public_key = ec.EllipticCurvePublicNumbers(
                int.from_bytes(cose_key[-2], 'big'),
                int.from_bytes(cose_key[-3], 'big'),
                curve()
            ).public_key()
            hash_alg = {-7: hashes.SHA256, -35: hashes.SHA384}.get(alg, hashes.SHA256)()
            public_key.verify(signature, signed_data, ec.ECDSA(hash_alg))
        elif kty == 3:  # RSA
            public_key = rsa.RSAPublicNumbers(
                int.from_bytes(cose_key[-2], 'big'),
                int.from_bytes(cose_key[-1], 'big')
            ).public_key()
            hash_alg = {-257: hashes.SHA256, -258: hashes.SHA384}.get(alg, hashes.SHA256)()
            public_key.verify(signature, signed_data, padding.PKCS1v15(), hash_alg)
        else:
            app.logger.error(f"Unsupported COSE key type: {kty}")
            return False

        return True
    except Exception as e:
        app.logger.error(f"Assertion signature verification failed: {e}")
        return False

# 5. Add debugging endpoint (optional, for development):
@auth_bp.route('/passkey/debug', methods=['GET'])
def passkey_debug():
    """Debug endpoint to check passkey configuration."""
    try:
        rp_id = get_rp_id_from_domain(DOMAIN)
        return jsonify({
            'domain': DOMAIN,
            'rp_name': RP_NAME,
            'rp_id': rp_id,
            'url_scheme': URL_SCHEME,
            'is_dev': IS_DEV,
            'expected_origin': f"{URL_SCHEME}{DOMAIN}"
        }), 200
    except Exception as e:
        app.logger.error(f"Debug endpoint failed: {e}")
        return error_response('Debug failed', 500)

# --- Username and Passkey Routes ---

@auth_bp.route('/check-username', methods=['POST'])
def check_username():
    """Check if username exists and has passkey."""
    try:
        username = request.json.get('username')
        if not username:
            return error_response('Username is required')
        
        with app.app_context():
            user = db.session.query(User).filter_by(username=username).first()
            if user:
                has_passkey = db.session.query(PasskeyCredential).filter_by(user_id=user.user_id).first() is not None
                return jsonify({
                    'exists': True,
                    'has_passkey': has_passkey
                })
            else:
                return jsonify({
                    'exists': False,
                    'has_passkey': False
                })
                
    except Exception as e:
        app.logger.error(f"Username check failed: {e}")
        return error_response('Failed to check username', 500)

@auth_bp.route('/passkey/challenge', methods=['POST'])
def get_passkey_challenge():
    """Generate and return just the challenge"""
    username = request.json.get('username')
    operation = request.json.get('operation')  # 'registration' or 'authentication'
    
    challenge = generate_challenge()
    challenge_id = f"passkey_{operation}:{username}:{int(time.time())}"
    
    # Store challenge
    passkey_challenge = PasskeyChallenge(
        challenge_id=challenge_id,
        username=username,
        challenge=base64url_encode(challenge),
        operation_type=operation
    )
    
    db.session.add(passkey_challenge)
    db.session.commit()
    
    return jsonify({
        'challenge': base64url_encode(challenge),
        'challengeId': challenge_id
    })

@auth_bp.route('/passkey/register/complete', methods=['POST'])
def passkey_register_complete():
    """Complete passkey registration process."""
    try:
        credential_data = request.json
        credential_id = credential_data.get('id')
        username = credential_data.get('username')
        
        if not credential_id or not username:
            return error_response('Missing credential ID or username')
        
        app.logger.info(f"Completing registration for {username} with credential {credential_id}")
        
        # Get the challenge from client data
        client_data_json = base64url_decode(credential_data['response']['clientDataJSON'])
        client_data = json.loads(client_data_json.decode())
        challenge_b64 = client_data['challenge']
        challenge = base64url_decode(challenge_b64)
        
        with app.app_context():
            # Find matching challenge
            stored_challenge = db.session.query(PasskeyChallenge).filter_by(
                username=username,
                challenge=base64url_encode(challenge),
                operation_type='registration'
            ).filter(PasskeyChallenge.expires_at > datetime.utcnow()).first()
            
            if not stored_challenge:
                return error_response('Challenge expired or not found')
            
            # Verify registration
            is_valid, parsed_data = verify_passkey_registration(credential_data, challenge)
            if not is_valid:
                return error_response('Invalid passkey registration')
            
            # Check if user already exists
            user = db.session.query(User).filter_by(username=username).first()
            current_session = None
            if not user:
                # Create new user
                api_key = create_user_token(credential_id)[:32]
                user_id = generate_user_id()
                user = User(
                    user_id=user_id,
                    username=username,
                    api_key=api_key,
                    inbox_quota=USER_STARTING_QUOTA,
                    signup_method='passkey',
                    signup_ip=client_ip(),
                    signup_client='web',
                )
                db.session.add(user)
                db.session.flush()  # ensure user_id is available
            else:
                # Binding a passkey to an existing account requires proof of
                # ownership: a valid session or the account API key. Without
                # this check anyone could attach their own credential to an
                # arbitrary account and take it over.
                authed_user, current_session = get_authenticated_user()
                if not authed_user or authed_user.user_id != user.user_id:
                    app.logger.warning(
                        f"Rejected passkey registration for existing user: {username}"
                    )
                    return error_response('Username is already registered', 409)
            
            # Store passkey credential with actual public key
            public_key = parsed_data.get('public_key')
            if not public_key:
                return error_response('Failed to extract public key from registration')
            
            passkey_cred = PasskeyCredential(
                credential_id=credential_id,
                user_id=user.user_id,
                public_key=public_key,  # Store actual extracted public key
                device_type='platform',
                last_used=datetime.utcnow()
            )
            db.session.add(passkey_cred)
            
            # Clean up challenge and old sessions
            db.session.delete(stored_challenge)
            old_sessions = db.session.query(UserSession).filter_by(user_id=user.user_id).all()
            for old_session in old_sessions:
                # Keep the session that authorized adding this passkey
                if current_session is not None and old_session.token == current_session.token:
                    continue
                db.session.delete(old_session)
            
            # Create new session
            session_token = create_user_token(credential_id)
            session_obj = UserSession(session_token, user.user_id, int(time.time()))
            db.session.add(session_obj)
            
            db.session.commit()
            
            app.logger.info(f"Created passkey for user: {username}")
            
            resp = make_response(jsonify({"success": True, "message": "Registration successful"}))
            resp.set_cookie(
                "session_token",
                session_token,
                httponly=True,
                secure=not IS_DEV,  # False in dev so it works over HTTP
                samesite="Lax",  # same-origin dashboard; blocks cross-site POSTs (CSRF)
                max_age=60*60*24*7,  # 1 week
                path="/"
            )
            return resp, 200

    except Exception as e:
        app.logger.error(f"Passkey registration complete failed: {e}")
        db.session.rollback()
        return error_response('Failed to complete passkey registration', 500)

@auth_bp.route('/passkey/authenticate/begin', methods=['POST'])
def passkey_authenticate_begin():
    try:
        cleanup_expired_auth_records()
        
        challenge = generate_challenge()
        challenge_id = f"passkey_auth:usernameless:{int(time.time())}"
        
        with app.app_context():
            passkey_challenge = PasskeyChallenge(
                challenge_id=challenge_id,
                username=None,
                challenge=base64url_encode(challenge),
                operation_type='authentication'
            )
            db.session.add(passkey_challenge)
            db.session.commit()
        
        # CORRECTED: Proper WebAuthn authentication options structure
        auth_options = {
            'challenge': base64url_encode(challenge),
            'timeout': 60000,  # Try shorter timeout first
            'rpId': get_rp_id_from_domain(DOMAIN),
            'userVerification': 'preferred',
            'allowCredentials': []  # Must be present, even if empty
        }
        
        app.logger.info(f"Auth options: {auth_options}")  # Debug log
        return jsonify(auth_options), 200
        
    except Exception as e:
        app.logger.error(f"Passkey authentication begin failed: {e}")
        db.session.rollback()
        return error_response('Failed to start passkey authentication', 500)

@auth_bp.route('/passkey/authenticate/complete', methods=['POST'])
def passkey_authenticate_complete():
    """Complete passkey authentication process."""
    try:
        credential_data = request.json
        credential_id = credential_data.get('id')

        if not credential_id:
            return error_response('Missing credential ID')

        app.logger.info(f"Completing authentication for credential {credential_id}")

        # Get the challenge from client data
        client_data_json = base64url_decode(credential_data['response']['clientDataJSON'])
        client_data = json.loads(client_data_json.decode())
        challenge_b64 = client_data['challenge']
        challenge = base64url_decode(challenge_b64)

        session_token = None

        with app.app_context():
            # Find user by credential
            credential = db.session.query(PasskeyCredential).filter_by(
                credential_id=credential_id
            ).first()
            
            if not credential:
                app.logger.error(f"Credential not found: {credential_id}")
                return error_response('Credential not found')
            
            user = db.session.query(User).filter_by(user_id=credential.user_id).first()
            if not user:
                app.logger.error(f"User not found for credential: {credential_id}")
                return error_response('User not found for credential')

            # Find matching usernameless challenge
            stored_challenge = db.session.query(PasskeyChallenge).filter_by(
                challenge=challenge_b64,
                operation_type='authentication',
                username=None
            ).filter(PasskeyChallenge.expires_at > datetime.utcnow()).first()

            if not stored_challenge:
                app.logger.error("Challenge expired or not found")
                return error_response('Challenge expired or not found')

            # Verify challenge, origin, type, rpIdHash and user presence
            is_valid, parsed_data = verify_passkey_signature(credential_data, challenge)
            if not is_valid:
                app.logger.error("Invalid passkey authentication")
                return error_response('Invalid passkey authentication')

            # Cryptographically verify the assertion against the stored public key
            if not verify_assertion_signature(
                credential.public_key,
                parsed_data['authenticator_data'],
                base64url_decode(credential_data['response']['clientDataJSON']),
                parsed_data['signature']
            ):
                app.logger.error(f"Signature verification failed for credential {credential_id}")
                return error_response('Invalid passkey signature')

            # Update credential last used
            credential.last_used = datetime.utcnow()

            # Clean up challenge and old sessions
            db.session.delete(stored_challenge)
            old_sessions = db.session.query(UserSession).filter_by(user_id=user.user_id).all()
            for old_session in old_sessions:
                db.session.delete(old_session)

            # Create new session
            session_token = create_user_token(credential_id)
            session_obj = UserSession(session_token, user.user_id, int(time.time()))
            db.session.add(session_obj)
            db.session.commit()
            
            # Log success INSIDE the session context
            app.logger.info(f"Authentication successful for user: {user.username}")
        
        resp = make_response(jsonify({"success": True, "message": "Login successful"}))
        resp.set_cookie(
            "session_token",
            session_token,
            httponly=True,
            secure=not IS_DEV,
            samesite="Lax",  # same-origin dashboard; blocks cross-site POSTs (CSRF)
            max_age=60*60*24*7,
            path="/"
        )

        return resp, 200

    except Exception as e:
        app.logger.error(f"Passkey authentication complete failed: {e}")
        try:
            db.session.rollback()
        except:
            pass
        return error_response('Failed to complete passkey authentication', 500)

@auth_bp.route('/me', methods=['GET'])
@auth_required 
def auth_me(token):
    try:
        # auth_required admits a session token or a raw API key. Resolving the
        # user through the session table alone rejected every API key caller,
        # which is all of them over MCP - the agent has no session to present.
        session = (
            db.session.query(UserSession)
            .filter_by(token=token)
            .filter(UserSession.expires_at > datetime.utcnow())
            .first()
        )

        if session:
            user = db.session.query(User).filter_by(user_id=session.user_id).first()
        else:
            user = db.session.query(User).filter_by(api_key=token).first()

        if not user:
            return error_response('Invalid or expired authentication token', 401)

        payments = (
            db.session.query(PaymentIntent)
            .filter_by(user_id=user.user_id, status=PaymentStatus.CONFIRMED.value)
            .order_by(PaymentIntent.created_at.desc())
            .all()
        )

        payment_data = [
            {
                'txhash': p.txhash,
                'amount': p.amount,
                'currency': 'USDT',
                'usd': p.value / USDT_DECIMALS if p.value is not None else p.amount / QUOTA_PER_USDT,
                'created_at': p.created_at.isoformat()
            }
            for p in payments
        ]

        # BTC bundles live in their own table. Show credited purchases that
        # have not been clawed back, so the history matches the quota.
        btc_payments = (
            db.session.query(BtcPaymentIntent)
            .filter_by(user_id=user.user_id, credited=True, revoked=False)
            .all()
        )
        payment_data.extend({
            'txhash': p.txid,
            'address': p.address,
            'amount': p.quota,
            'currency': 'BTC',
            'usd': p.usd_amount,
            'settled': p.settled,
            'created_at': (p.credited_at or p.created_at).isoformat()
        } for p in btc_payments)

        usdt_orders = (
            db.session.query(UsdtOrder)
            .filter_by(user_id=user.user_id, credited=True)
            .all()
        )
        payment_data.extend({
            'txhash': o.txhash,
            'amount': o.quota,
            'currency': 'USDT',
            'usd': o.expected_value / USDT_DECIMALS,
            'created_at': (o.credited_at or o.created_at).isoformat()
        } for o in usdt_orders)
        payment_data.sort(key=lambda p: p['created_at'], reverse=True)

        # Check if user has passkeys to determine auth method
        has_passkeys = db.session.query(PasskeyCredential).filter_by(user_id=user.user_id).first() is not None
        auth_method = 'passkey' if has_passkeys else 'wallet'

        response_data = {
            'user_id': user.user_id,
            'username': user.username,  # Include username in response
            'api_key': user.api_key,
            'inbox_quota': user.inbox_quota,
            'pay_link': pay_link(user),
            # Null for an API key caller: there is no session behind it.
            'login_time': session.login_time if session else None,
            'session_expires_at': session.expires_at.isoformat() if session else None,
            'payments': payment_data,
            'auth_method': auth_method
        }

        return jsonify(response_data), 200

    except Exception as e:
        app.logger.error(f"User info retrieval failed: {e}")
        db.session.rollback()
        return error_response('Failed to fetch user information', 500)

@auth_bp.route('/logout', methods=['POST'])
def auth_logout():
    # No auth_required: an expired or unknown session must still get its
    # cookie cleared rather than a 401.
    try:
        token = request.cookies.get('session_token', '')
        if token:
            session = db.session.query(UserSession).filter_by(token=token).first()
            if session:
                db.session.delete(session)
                db.session.commit()

        resp = make_response(jsonify({'success': True}))
        resp.set_cookie(
            "session_token",
            "",
            expires=0,
            httponly=True,
            secure=not IS_DEV,
            samesite="Lax",
            path="/"
        )
        return resp, 200
    except Exception as e:
        app.logger.error(f"Logout error: {e}")
        db.session.rollback()
        return error_response('Logout failed', 500)

def client_ip() -> str:
    """The address the request actually came from.

    nginx overwrites X-Real-IP on every proxied request, so a value here cannot
    have been supplied by the caller. Reading X-Forwarded-For instead would let
    anyone mint a fresh bucket per request by sending their own header, while
    falling back to remote_addr alone puts every caller in one bucket keyed on
    the nginx loopback address."""
    return request.headers.get('X-Real-IP') or request.remote_addr or 'unknown'


def subnet_key(ip: str) -> str:
    """The network a registration is counted against.

    An address on its own is the wrong unit on both sides. A CI fleet, a CGNAT
    subscriber and an office all present one address for many legitimate
    callers, so per-address counting punishes precisely the users this product
    is aimed at. An abuser renting proxies gets a new address per request, so
    per-address counting barely inconveniences them. The surrounding block is
    what actually costs something to acquire in quantity.

    An unparseable value keeps a bucket of its own rather than joining a shared
    one, so a malformed address can never dilute a real network's count."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return f'raw:{ip}'
    prefix = REGISTER_V4_PREFIX if addr.version == 4 else REGISTER_V6_PREFIX
    return str(ipaddress.ip_network(f'{ip}/{prefix}', strict=False))


def is_identifiable(ip: str) -> bool:
    """Whether this address says anything about who is calling.

    A loopback address here means the proxy did not pass the caller's address
    on, so every request in the world arrives looking like the same one. It is
    a deployment fault, not a property of the caller.

    It has to be detected rather than tolerated, because the failure is silent
    and inverted: instead of one abuser being throttled, every real signup is
    counted against a single shared bucket, and the free grant collapses for
    everyone once the day's first few accounts exist."""
    try:
        return not ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


# Ledger outcomes that created an account. 'client_zero' is kept apart from
# 'zero' because only the latter marks a whole network (see recently_zeroed).
CREATED_OUTCOMES = ('granted', 'reduced', 'zero', 'client_zero')


def recent_registration_count(subnet: str) -> int:
    """Accounts actually created from this network inside the window.

    Refused and rejected attempts are excluded on purpose. Counting them would
    let a caller sending invalid usernames talk itself down through the grades
    without ever receiving anything."""
    cutoff = datetime.utcnow() - timedelta(seconds=REGISTER_WINDOW)
    return db.session.query(RegistrationAttempt).filter(
        RegistrationAttempt.subnet == subnet,
        RegistrationAttempt.created_at >= cutoff,
        RegistrationAttempt.outcome.in_(CREATED_OUTCOMES),
    ).count()


def client_name(client: str) -> str:
    """The X-Client name without its version: 'bot/1.0' and 'bot/1.1' are one."""
    return client.split('/', 1)[0].strip().lower()


def client_over_free_limit(client: str) -> bool:
    """Whether this client already took its free accounts today, on any network."""
    name = client_name(client)
    if name in REGISTER_SHARED_CLIENTS:
        return False
    cutoff = datetime.utcnow() - timedelta(seconds=REGISTER_WINDOW)
    # Compared in Python so the stored names go through the same normalising.
    rows = db.session.query(RegistrationAttempt.client, func.count()).filter(
        RegistrationAttempt.created_at >= cutoff,
        RegistrationAttempt.outcome.in_(CREATED_OUTCOMES),
    ).group_by(RegistrationAttempt.client)
    return sum(n for c, n in rows if client_name(c or '') == name) >= REGISTER_CLIENT_FREE


def recently_zeroed(subnet: str) -> bool:
    """Whether this network was graded to zero within REGISTER_ZERO_STICKY.

    Measured from the most recent zero, so a caller that keeps registering
    keeps itself at zero; only a full quiet period restores the free grades."""
    cutoff = datetime.utcnow() - timedelta(seconds=REGISTER_ZERO_STICKY)
    return db.session.query(RegistrationAttempt.id).filter(
        RegistrationAttempt.subnet == subnet,
        RegistrationAttempt.created_at >= cutoff,
        RegistrationAttempt.outcome == 'zero',
    ).first() is not None


def unused_credits_nearby(subnet: str) -> int:
    """Free credits still sitting on accounts this network registered today.

    The one number that tells a caller hitting the zero grade what it should
    actually do. The pattern in the ledger is an integration that registers a
    fresh account per run, spends one credit, and discards the key: by the time
    it is graded to zero it typically holds dozens of credits it never used.
    Telling it to buy at that point is telling it to pay for what it already
    has. Best effort: a failure here degrades the message, not the signup."""
    try:
        cutoff = datetime.utcnow() - timedelta(seconds=REGISTER_WINDOW)
        total = db.session.query(func.coalesce(func.sum(User.inbox_quota), 0)).filter(
            User.username.in_(
                db.session.query(RegistrationAttempt.username).filter(
                    RegistrationAttempt.subnet == subnet,
                    RegistrationAttempt.created_at >= cutoff,
                    RegistrationAttempt.outcome.in_(('granted', 'reduced')),
                )
            ),
            User.inbox_quota > 0,
        ).scalar()
        return int(total or 0)
    except Exception as e:
        app.logger.error(f"Could not sum nearby credits: {e}")
        return 0


def grade_registration(count: int) -> tuple:
    """How much free quota this registration gets, and what to call it.

    Returns (quota, outcome). A quota of zero is still a successful
    registration: the caller receives a working key and meets the paywall on
    its first POST /inbox instead, which carries the purchase links. That is
    the point of grading rather than refusing. The failure mode for a suspected
    abuser becomes a sales page, and the failure mode for a false positive is a
    product that still works as soon as it is paid for."""
    for threshold, quota in REGISTER_GRADES:
        if count < threshold:
            return quota, ('granted' if quota == REGISTER_GRADES[0][1] else 'reduced')
    return 0, 'zero'


def record_registration(subnet, ip, client, username, outcome, quota=0) -> None:
    """Append to the registration ledger.

    Committed separately from the account, so that a refused attempt - which
    creates no account at all - is still durable. Never allowed to raise: an
    audit row failing to write is not a reason to fail a signup."""
    try:
        db.session.add(RegistrationAttempt(
            subnet=subnet, ip=ip, client=client,
            username=username or None, outcome=outcome, granted_quota=quota,
        ))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Could not record registration attempt: {e}")


def generate_username() -> str:
    """A username for callers that did not ask for one.

    Requiring the caller to invent one costs a round trip through
    /check-username and can fail on a collision, both on the very first request
    anyone makes against the service. The value carries no meaning for an
    agent, so letting the server pick removes a failure mode for nothing."""
    for _ in range(5):
        candidate = f"agent-{os.urandom(6).hex()}"
        if not db.session.query(User).filter_by(username=candidate).first():
            return candidate
    raise RuntimeError('could not allocate a username')


_register_lock = threading.Lock()


@auth_bp.route('/register', methods=['POST'])
def agent_register(client=None):
    # Counting the accounts of a network and adding one is two steps. Without
    # the lock, parallel requests would each be graded as the first.
    with _register_lock:
        return _agent_register(client)


def _agent_register(client):
    """Programmatic registration for agents. Returns api_key directly.

    Registration is not refused for being frequent. The free quota attached to
    the new account is graded down instead, and only extreme volume from one
    network is turned away outright. See the REGISTER_* constants for why.

    username is optional: omit it and the server allocates one. `client` is
    set only by the MCP endpoint, which registers on behalf of its caller."""
    ip = client_ip()
    subnet = subnet_key(ip)
    client_id = (client or request.headers.get('X-Client', 'unknown'))[:64]
    username = ''

    try:
        data = request.get_json(silent=True)
        # Over MCP the body is a JSON-RPC message, which holds no username.
        data = data if isinstance(data, dict) else {}
        username = str(data.get('username') or '').strip()

        if username:
            if len(username) < 3 or len(username) > 32:
                record_registration(subnet, ip, client_id, username, 'rejected')
                return error_response('username must be 3-32 characters', 400)
            if not username.replace('-', '').replace('_', '').isalnum():
                record_registration(subnet, ip, client_id, username, 'rejected')
                return error_response(
                    'username may only contain letters, numbers, hyphens and underscores', 400)
            if db.session.query(User).filter_by(username=username).first():
                record_registration(subnet, ip, client_id, username, 'rejected')
                return error_response('username already taken', 409)
        else:
            username = generate_username()

        # Fail open when the address is meaningless. Handing out free credits
        # that were not earned is recoverable and cheap; quietly refusing every
        # new account on the service because a header went missing is neither,
        # and nothing in the product would show it was happening.
        identifiable = is_identifiable(ip)
        if not identifiable:
            app.logger.warning(
                f"Registration from unidentifiable address {ip!r}: X-Real-IP is missing "
                f"or loopback, so per-network grading cannot apply and this signup was "
                f"granted the full quota. Check the proxy sets X-Real-IP.")

        recent = recent_registration_count(subnet)
        if recent >= REGISTER_HARD_CAP:
            record_registration(subnet, ip, client_id, username, 'refused')
            app.logger.info(
                f"Registration refused: subnet={subnet} recent={recent} client={client_id}")
            # A body rather than a bare error string. The caller is usually a
            # program that prints whatever it is handed to a developer who has
            # no other way to find out what went wrong.
            return jsonify({
                'error': 'registration_limited',
                'message': (
                    'Too many accounts have been created from this network today. '
                    'An API key you already hold still works. If you need more '
                    'accounts than this, get in touch.'
                ),
                'docs_url': 'https://emptyinbox.me/docs.html',
            }), 429

        if not identifiable:
            quota, outcome = AGENT_STARTING_QUOTA, 'granted'
        elif recently_zeroed(subnet):
            quota, outcome = 0, 'zero'
        elif client_over_free_limit(client_id):
            quota, outcome = 0, 'client_zero'
        else:
            quota, outcome = grade_registration(recent)

        api_key = create_user_token(username)[:32]
        user = User(
            user_id=generate_user_id(),
            username=username,
            api_key=api_key,
            inbox_quota=quota,
            signup_method='agent',
            signup_ip=ip,
            signup_client=client_id,
        )
        db.session.add(user)
        db.session.commit()

        record_registration(subnet, ip, client_id, username, outcome, quota)
        app.logger.info(
            f"Agent registration: {username} from {ip} client={client_id} "
            f"quota={quota} outcome={outcome} recent={recent}")

        body = {
            'api_key': api_key,
            'username': username,
            'inbox_quota': quota,
            # Most accounts ever registered never made an inbox.
            'next': [
                f'POST {SITE_URL}/api/inbox with "Authorization: Bearer {api_key}" returns an address',
                f'GET {SITE_URL}/api/messages?inbox=<address>&wait=30 waits for its mail and returns the code',
            ],
            # Said on every grade, not only the last one. By the time a caller
            # reaches zero it has already thrown away several keys; the note
            # has to land while it is still holding a full one.
            'note': (
                'Persist this API key and reuse it: one account creates many '
                'inboxes. Registering a new account per run spends the free '
                'allowance of your whole network and ends in empty accounts.'
            ),
        }
        if quota == 0:
            # Say why the account arrived empty, and where to fix it. Silence
            # here reads as a broken signup rather than a completed one. The
            # purchase block is the same one the 402 carries, so a developer
            # reading either in a log sees one story: reuse a key, or here is
            # the price and the link.
            who = 'client' if outcome == 'client_zero' else 'network'
            body['message'] = (
                f'Account created without free credits: this {who} has already '
                'used its free allowance. The key works. Reuse an earlier '
                f'key from this {who}, or buy credits to create inboxes.'
            )
            body.update(purchase_block(unused_credits_nearby(subnet), pay_link(user)))
        return jsonify(body), 201

    except Exception as e:
        app.logger.error(f"Agent registration failed: {e}")
        db.session.rollback()
        return error_response('Registration failed', 500)