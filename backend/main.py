import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from services.cleaner import clean_listings
from services.optimizer import optimize_profit  # verify module name if different
from services.price_fetcher import fetch_competitor_prices
import statistics


# Load backend/.env explicitly
load_dotenv(Path(__file__).resolve().parent / ".env")

app = FastAPI(title="PriceOptix AI Engine", version="2.1.0")

allowed_origins = os.getenv(
    "ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173"
).split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in allowed_origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    product_query: str = Field(..., min_length=2, max_length=120)
    unit_cost: float | None = Field(default=None, gt=0)
    product_score: float = Field(default=4.0, ge=1.0, le=5.0)
    referral_rate: float = Field(default=0.10, ge=0.0, le=0.50)
    shipping_fee: float = Field(default=65.0, ge=0.0)
    min_margin_pct: float = Field(default=10.0, ge=0.0, le=80.0)


@app.get("/health")
def health_check():
    return {"status": "ok", "version": "2.1.0"}


@app.get("/model-metrics")
def get_model_metrics():
    metrics_path = Path(__file__).resolve().parent / "models" / "metrics.json"
    if not metrics_path.exists():
        raise HTTPException(
            status_code=404, detail="Metrics not found. Run ml/train.py first."
        )
    with open(metrics_path) as f:
        return json.load(f)


@app.post("/analyze")
async def analyze_product(req: AnalyzeRequest):
    try:
        query = " ".join(req.product_query.strip().split())
        raw_listings, source_mode = await fetch_competitor_prices(query)
        listings, cleaning_stats = await asyncio.to_thread(
            clean_listings, query, raw_listings
        )

        print(
            f"[DEBUG] '{query}' | raw={len(raw_listings)} | stats={cleaning_stats} | "
            f"sample={[x['title'] for x in raw_listings[:3]]}"
        )

        if not listings:
            raise HTTPException(
                status_code=404,
                detail=f"No exact competitor listings matched '{query}'. Try a more standard product name.",
            )

        comp_prices = [item["price"] for item in listings]

        # Use user-provided unit_cost if given; otherwise estimate at 65% of market median
        if req.unit_cost is not None:
            effective_cost = round(req.unit_cost, 2)
            is_cost_estimated = False
        else:
            median_price = statistics.median(comp_prices)
            effective_cost = round(median_price * 0.65, 2)
            is_cost_estimated = True


        optimization = optimize_profit(
            comp_prices=comp_prices,
            comp_sources=[item["source"] for item in listings],
            unit_cost=effective_cost,
            product_score=req.product_score,
            holiday=0,
            min_margin_pct=req.min_margin_pct,
            referral_rate=req.referral_rate,
            shipping_fee=req.shipping_fee,
        )

        return {
            "product_query": query,
            "data_source": source_mode,
            "estimated_unit_cost": effective_cost,
            "is_cost_estimated": is_cost_estimated,
            "cleaning_stats": cleaning_stats,
            "competitors": listings,
            **optimization,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))