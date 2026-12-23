"""Read by gunicorn by itself. Everything else is in the start command."""
import os
import subprocess
import sys


def on_starting(server):
    """Before the port opens: move to a new database, when one was set.

    An error here ends the start, so Render keeps the running version."""
    if os.environ.get('OLD_DATABASE_URL') and os.environ.get('DATABASE_URL'):
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.run([sys.executable, os.path.join(here, 'move_database.py')], cwd=here, check=True)
