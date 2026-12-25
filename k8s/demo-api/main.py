from fastapi import FastAPI, HTTPException
import logging
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)

app = FastAPI(title="OpsPilot Demo API")

@app.get("/")
def root():
    logger.info("Root endpoint accessed")
    return {"message": "OpsPilot Demo API is running"}

@app.get("/health")
def health():
    return {"status": "healthy"}

@app.get("/orders")
def get_orders():
    logger.info("Fetching orders")
    return {
        "orders": [
            {"id": 1, "item": "Laptop"},
            {"id": 2, "item": "Keyboard"}
        ]
    }

@app.get("/failure")
def simulate_failure():
    logger.error("Simulated production failure")
    raise HTTPException(
        status_code=500,
        detail="Simulated internal server error"
    )
