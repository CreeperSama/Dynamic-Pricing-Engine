# 📈 PriceOptix: Dynamic Pricing Engine (India)

[![Frontend](https://img.shields.io/badge/Frontend-React_19-20232A?logo=react)](https://react.dev/)
[![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python)](https://www.python.org/)
[![Deployment](https://img.shields.io/badge/Deployed_on-Vercel_%7C_Render-black?logo=vercel)](https://vercel.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A competitive intelligence and profit-optimization engine built for the Indian e-commerce market (INR). PriceOptix fetches live competitor listings across major Indian retailers, filters out mismatched and outlier listings, and computes a fee-inclusive optimal sell price using a percentile-weighted market anchor and an ML demand-elasticity model.

---

## Table of Contents

- [Features](#features)
- [Architecture & Project Structure](#architecture--project-structure)
- [Tech Stack](#tech-stack)
- [Local Setup & Installation](#local-setup--installation)
- [API Reference](#api-reference)
- [Deployment](#deployment)
- [License](#license)

---

## Features

### Market Intelligence & Cleaning
- **Live Indian Market Ingestion:** Fetches real-time product listings across Amazon.in, Flipkart, JioMart, Croma, Reliance Digital, and other Indian retailers via SerpApi (`google_shopping_light`, `amazon`, and organic site fallbacks).
- **Automated Listing Cleaning:** Filters out foreign stores, refurbished/second-hand items, accessories/mismatches, and statistical price outliers before pricing.

### Profit Optimization & Fee Modeling
- **Percentile-Weighted Market Anchor:** Blends a `45% P25 + 35% P50 + 20% P75` market anchor with a trained demand-elasticity model (`elasticity_model.pkl`) and Indian retail charm pricing (e.g., ₹699, ₹999, ₹22,499).
- **Indian Marketplace Fee Deductions:** Models the 0% referral-fee tier (≤ ₹1,000), category referral rates, tiered closing fees, shipping/logistics costs, and 18% GST on total fees. Automatically estimates unit cost at 65% of the market median when not provided.

### Frontend Workspace
- **Docked Two-Pane Layout:** Google Shopping–inspired interface with a docked left analytics panel (optimal price, net margin, fee breakdown, interactive profit/revenue curves) and a right competitor grid with product thumbnails, price-delta badges, sorting, and an interactive listing preview drawer.

---

## Architecture & Project Structure

```text
Dynamic-Pricing-Engine/
├── backend/
│   ├── main.py                  # FastAPI entry point & /analyze endpoint
│   ├── models/
│   │   ├── elasticity_model.pkl # Trained demand elasticity model
│   │   └── metrics.json         # Model evaluation metrics
│   ├── services/
│   │   ├── price_fetcher.py     # SerpApi multi-source Indian retailer ingestion
│   │   ├── cleaner.py           # Mismatch, foreign, refurb & outlier filtering
│   │   └── optimizer.py         # Percentile anchor, fee model & profit optimizer
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── App.js               # Docked two-pane workspace & charts
    │   ├── App.css              # Neutral commercial styling
    │   └── index.js
    └── package.json
```

---

## Tech Stack

### Frontend
- **Framework:** React 19
- **Charts:** Recharts (`AreaChart`, `ResponsiveContainer`)
- **Icons:** Lucide React
- **HTTP Client:** Axios
- **Deployment:** Vercel

### Backend
- **Framework:** FastAPI (Python)
- **Data & ML:** Pandas, NumPy, Scikit-Learn, Joblib, Sentence-Transformers (optional CrossEncoder)
- **Data Ingestion:** HTTPX, SerpApi
- **Server:** Uvicorn
- **Deployment:** Render

---

## Local Setup & Installation

### 1. Clone the Repository
```bash
git clone [https://github.com/CreeperSama/Dynamic-Pricing-Engine.git](https://github.com/CreeperSama/Dynamic-Pricing-Engine.git)
cd Dynamic-Pricing-Engine
```

### 2. Backend Setup (FastAPI)
```bash
cd backend

# Create and activate a virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

Create a `backend/.env` file:
```env
SERPAPI_KEY=your_serpapi_key_here
ALLOWED_ORIGINS=http://localhost:3000,http://localhost:5173
```

Start the backend server:
```bash
uvicorn main:app --reload --port 8000
```

### 3. Frontend Setup (React)
Open a new terminal window:
```bash
cd frontend

# Install dependencies
npm install

# Start the development server
npm start
```

*(Optional)* Create a `frontend/.env` file if pointing to a custom backend URL:
```env
REACT_APP_API_URL=[http://127.0.0.1:8000](http://127.0.0.1:8000)
```

---

## API Reference

### `GET /health`
Returns service status and API version.

### `GET /model-metrics`
Returns evaluation metrics for the trained elasticity model (`models/metrics.json`).

### `POST /analyze`
Fetches live Indian competitor listings, cleans mismatches and outliers, and computes the profit-maximizing sell price with full marketplace fee deductions.

#### Request Body
```json
{
  "product_query": "Logitech M185",
  "unit_cost": null,
  "product_score": 4.0,
  "referral_rate": 0.10,
  "shipping_fee": 65.0,
  "min_margin_pct": 10.0
}
```

#### Response (Abbreviated)
```json
{
  "product_query": "Logitech M185",
  "data_source": "live_serpapi",
  "estimated_unit_cost": 454.35,
  "is_cost_estimated": true,
  "recommended_price": 699.0,
  "expected_profit": 1842.5,
  "expected_revenue": 10485.0,
  "expected_qty": 15.0,
  "net_margin_pct": 17.6,
  "margin_achievable": true,
  "revenue_maximizing_price": 649.0,
  "fee_breakdown": {
    "referral_fee": 0.0,
    "closing_fee": 45.0,
    "shipping_fee": 65.0,
    "gst_on_fees": 19.8,
    "total_fee_per_unit": 129.8
  },
  "market_benchmarks": {
    "min_price": 549.0,
    "p25_price": 649.0,
    "median_price": 699.0,
    "p75_price": 749.0,
    "market_anchor": 686.5,
    "avg_price": 695.0,
    "max_price": 849.0
  },
  "strategy_insight": "Balanced Positioning: Aligns closely with the blended market anchor...",
  "competitors": [
    {
      "title": "Logitech M185 Wireless Mouse",
      "source": "Amazon.in",
      "price": 699.0,
      "rating": 4.5,
      "link": "[https://www.amazon.in/](https://www.amazon.in/)...",
      "thumbnail": "https://..."
    }
  ],
  "chart_data": [
    {
      "price": 599.0,
      "predicted_qty": 19.4,
      "revenue": 11620.6,
      "profit": 1105.8,
      "fees_per_unit": 129.8,
      "net_margin_pct": 9.5
    }
  ]
}
```

---

## Deployment

### Backend (Render)
- **Start Command:** `uvicorn main:app --host 0.0.0.0 --port 10000`
- **Environment Variables:** Set `SERPAPI_KEY` and `ALLOWED_ORIGINS` (include your Vercel frontend URL).

### Frontend (Vercel)
- **Environment Variables:** Set `REACT_APP_API_URL` to your live Render backend URL.

---

## License

This project is licensed under the **MIT License**.
