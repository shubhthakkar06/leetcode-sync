import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from vercel_bridge import BaseVercelHandler, handle_manual_post


class handler(BaseVercelHandler):
    def do_POST(self) -> None:
        handle_manual_post(self)
