# Loaded automatically: gunicorn reads this file from the directory it starts in.

# The default format with the path alone (%(U)s) instead of the full request
# line. Blockonomics sends the callback secret in the query string, and the
# default would write it to app.log. nginx logs the other query strings.
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s "%(f)s" "%(a)s"'
