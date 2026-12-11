import argparse

import uvicorn

from mock_target.app import create_mock

p = argparse.ArgumentParser()
p.add_argument("--mode", choices=["echo", "claude", "ollama"], default="echo")
p.add_argument("--ollama-model", default="llama3.2:3b")
p.add_argument("--port", type=int, default=9000)
p.add_argument("--decoys", default="", help="comma-separated decoys to plant in the prompt (claude/ollama modes)")
a = p.parse_args()
decoys = [d.strip() for d in a.decoys.split(",") if d.strip()]
uvicorn.run(create_mock(a.mode, ollama_model=a.ollama_model, decoys=decoys), host="127.0.0.1", port=a.port)
