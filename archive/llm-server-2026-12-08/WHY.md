# llm-server

Was: `llm.sh` launched a llama.cpp server on `0.0.0.0:8080`; `llm_server.py` started it on demand and waited 60 s.
Why it stopped: the model disk is not mounted — `models` symlinks into `/media/microshak/Data2`, which does not exist, so `llm.sh` exits "Model not found". Port 8080 is owned by a keyed vision container and every caller sends `api_key="not-needed"`, so each request gets 401; the 10.5 of 12 GB vision model leaves no room for the 30B GGUF.
Replaced by: nothing here. The intended home is StackShak's gateway on 8090. Venues degrades to its regex path, and the other callers moved with this directory.
Worth rescuing: nothing. Keep the evidence that three files disagree about the model name (`qwen3-coder-30b` / `qwen3.5-35b-a3b` / `Phi-4-14B-Q4_K_M`).
