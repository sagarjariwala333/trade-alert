"""Start Trade Alert: python -m app.main"""
from . import config, db
from .runner import Runner
from .telegram import Poller
from .web import create_app


def main():
    db.init()                        # the tables exist (and the database can be reached) before anything starts
    print("database:", db.describe(), flush=True)
    rn = Runner()
    rn.start()
    Poller().start()                 # only starts if the Telegram bot token + name are set
    app = create_app(rn)
    from werkzeug.serving import run_simple
    run_simple("0.0.0.0", config.PORT, app, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
