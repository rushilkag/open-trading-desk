#!/usr/bin/env python3
"""A tiny embedding server on your own machine, so RD-Agent needs no second API key.
Speaks the OpenAI embeddings format on http://127.0.0.1:8765/v1 using the open BAAI/bge-small-en-v1.5 model
(downloaded once from Hugging Face, about 70 MB, runs on the CPU).

  .venv-rdagent/bin/python setup/local_embeddings.py
"""
import uvicorn
from fastapi import FastAPI, Request
from fastembed import TextEmbedding

MODEL = "BAAI/bge-small-en-v1.5"
app = FastAPI()
model = TextEmbedding(MODEL)


@app.post("/v1/embeddings")
@app.post("/embeddings")
async def embeddings(req: Request) -> dict:
    body = await req.json()
    texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
    vecs = [v.tolist() for v in model.embed([str(t) for t in texts])]
    return {"object": "list", "model": MODEL, "usage": {"prompt_tokens": 0, "total_tokens": 0},
            "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)]}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
