"""GET /v1/pricing/models/{model_id} — pricing for Ollama models."""

from fastapi import FastAPI, HTTPException

APP_VERSION = "1.0.0"

app = FastAPI(title="Ollama Model Pricing API", version=APP_VERSION)

# Prices are illustrative USD rates per 1M tokens for hosted Ollama-style inference.
PRICING = {
    "llama3.2": {
        "model_id": "llama3.2",
        "currency": "USD",
        "prices_per_1m_tokens": {
            "input": 0.15,
            "cached_input": 0.015,
            "output": 0.60,
        },
        "gpus_per_replica": 2,
    },
    "mistral": {
        "model_id": "mistral",
        "currency": "USD",
        "prices_per_1m_tokens": {
            "input": 0.20,
            "cached_input": 0.02,
            "output": 0.80,
        },
        "gpus_per_replica": 2,
    },
    "qwen2.5": {
        "model_id": "qwen2.5",
        "currency": "USD",
        "prices_per_1m_tokens": {
            "input": 0.10,
            "cached_input": 0.01,
            "output": 0.40,
        },
        "gpus_per_replica": 1,
    },
}


@app.get("/v1/version")
def get_version():
    return {"version": APP_VERSION}


@app.get("/v1/pricing/models/{model_id}")
def get_model_pricing(model_id: str):
    pricing = PRICING.get(model_id)
    if pricing is None:
        raise HTTPException(
            status_code=404,
            detail=f"Model '{model_id}' not found. Available: {', '.join(PRICING)}",
        )
    return pricing


@app.get("/v1/pricing/models")
def list_model_pricing():
    return {"models": list(PRICING.values())}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
