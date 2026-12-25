from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import logging
import os

app = Flask(__name__, instance_relative_config=True)
app.debug = os.getenv('FLASK_ENV') == 'development'

basedir = os.path.abspath(os.path.dirname(__file__))
instance_dir = os.path.join(basedir, 'instance')
db_path = os.path.join(instance_dir, 'emptyinbox.db')

# Ensure instance directory exists with proper permissions
os.makedirs(instance_dir, mode=0o755, exist_ok=True)

# The override exists for the tests, which must never open the real file.
SQLALCHEMY_DATABASE_URI = os.getenv('EMPTYINBOX_DB_URI') or f'sqlite:///{db_path}'
app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
# Enough for every gunicorn thread; the default of 15 is not.
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_size': 20, 'max_overflow': 50}

db = SQLAlchemy(app)

# --- Logging Configuration ---
if not app.debug:
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s')
    handler.setFormatter(formatter)
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


