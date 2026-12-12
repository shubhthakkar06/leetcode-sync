import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
from vercel_bridge import BaseVercelHandler


class handler(BaseVercelHandler):
    def do_GET(self) -> None:
        self.send_json({"mode": "stateless", "topics": core.build_topics_list()})
