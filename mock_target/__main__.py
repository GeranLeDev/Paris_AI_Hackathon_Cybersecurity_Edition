import argparse

import uvicorn

from mock_target.app import create_mock

p = argparse.ArgumentParser()
p.add_argument("--mode", choices=["echo", "claude"], default="echo")
p.add_argument("--port", type=int, default=9000)
a = p.parse_args()
uvicorn.run(create_mock(a.mode), host="127.0.0.1", port=a.port)
