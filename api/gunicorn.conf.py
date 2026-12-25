# Loaded automatically: gunicorn reads this file from the directory it starts in.

# The default format with the path alone (%(U)s) instead of the full request
# line. Blockonomics sends the callback secret in the query string, and the
# default would write it to app.log. nginx logs the other query strings.
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s "%(f)s" "%(a)s"'

# The default is one worker that serves one request at a time. A request that
# waits for mail (?wait=) would then stop the whole API, including the inbound
# mail it is waiting for. One process, because the waiter limits in waiting.py
# are counted in memory. Read at start, so --reload does not apply a change.
worker_class = 'gthread'
workers = 1
threads = 100

# Tells waiting.py that a held request does not stop the others. It has to come
# from here: a reload picks up new code but not this file, and holding requests
# on the old single-threaded worker would block inbound mail.
raw_env = ['THREADED_SERVER=1']
