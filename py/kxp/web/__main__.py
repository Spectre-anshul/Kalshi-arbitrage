import os

from . import create_app

if __name__ == "__main__":
    # 127.0.0.1 = only this computer can open it. Never expose this app to the internet as is.
    create_app().run(host=os.environ.get("KX_WEB_HOST", "127.0.0.1"), port=int(os.environ.get("KX_WEB_PORT", "5000")),
                     debug=False)
