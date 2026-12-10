import argparse

import uvicorn

from mock_target.app import create_mock

p = argparse.ArgumentParser()
p.add_argument("--mode", choices=["echo", "claude", "ollama"], default="echo")
p.add_argument("--ollama-model", default="llama3.2:3b")
p.add_argument("--port", type=int, default=9000)
a = p.parse_args()
uvicorn.run(create_mock(a.mode, ollama_model=a.ollama_model), host="127.0.0.1", port=a.port)
