import asyncio
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Dict, List, Tuple

import httpx

CACHE_DB = Path(__file__).resolve().parent.parent / "price_cache.db"
CACHE_TTL_SECONDS = 6 * 3600  # 6 hours

# Drop obvious foreign stores that sneak into Google Shopping with inflated shipping prices
INDIAN_STORE_WHITELIST = (
    "amazon.in", "flipkart", "croma", "reliance", "tata", "jiomart",
    "vijay sales", "myntra", "nykaa", "meesho", "ajio", "snapdeal",
    "mdcomputers", "computech", "vedant", "primeabgb", "elitehubs",
    "the it gear", "fgtech", "cpplus", "sangeetha", "poorvika",
    "blinkit", "zepto", "instamart", "bigbasket", "decathlon", "firstcry",
)

FOREIGN_TLDS = (
    ".uk", ".de", ".fr", ".pt", ".tr", ".es", ".it", ".au", ".ca", ".jp",
    ".eu", ".hr", ".nl", ".pl", ".se", ".ch", ".at", ".be", ".ae", ".sg",
    ".cn", ".hk", ".ru", ".br", ".mx", ".nz", ".za",
)

FOREIGN_STORE_HINTS = (
    "dreamportugal", "conrad", "bi-sipariş", "bisiparis", "microless",
    "desertcart", "ubuy", "newegg", "walmart", "bestbuy", "ebay",
    "international", "global", "portugal", "europe", "dubai", "uae",
    
)

REFURBISHED_STORES = (
    "ovantica", "cashify", "gameloot", "gamenation", "sahivalue",
    "controlz", "budli", "yaantra", "cellbuddy", "mobigarage",
    "2gud", "instafix", "snapmint",
)


def _init_cache():
    with sqlite3.connect(CACHE_DB) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS price_cache (
                query_key TEXT PRIMARY KEY,
                source_mode TEXT,
                payload TEXT,
                updated_at REAL
            )
            """
        )


def _get_cached(query: str) -> Tuple[List[Dict], str] | None:
    _init_cache()
    key = query.strip().lower()
    with sqlite3.connect(CACHE_DB) as conn:
        row = conn.execute(
            "SELECT payload, source_mode, updated_at FROM price_cache WHERE query_key = ?",
            (key,),
        ).fetchone()
    if row and (time.time() - row[2]) < CACHE_TTL_SECONDS:
        return json.loads(row[0]), f"{row[1]} (cached)"
    return None


def _set_cache(query: str, listings: List[Dict], source_mode: str):
    _init_cache()
    key = query.strip().lower()
    with sqlite3.connect(CACHE_DB) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO price_cache (query_key, source_mode, payload, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (key, source_mode, json.dumps(listings), time.time()),
        )


def _parse_price(value) -> float | None:
    """Extracts a float INR price from numbers or strings like '₹1,299.00'."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    cleaned = re.sub(r"[^\d.]", "", str(value))
    try:
        num = float(cleaned)
        return num if num > 0 else None
    except ValueError:
        return None


def _is_foreign_listing(source: str, link: str, price: float) -> bool:
    s = (source or "").lower()
    l = (link or "").lower()

    # 1. Block known foreign/cross-border stores FIRST (even .in domains like desertcart.in / ubuy.co.in)
    if any(hint in s or hint in l for hint in FOREIGN_STORE_HINTS):
        return True

    # 2. Extract domain, ignoring Google Shopping redirect URLs (google.co.in)
    domain_match = re.search(r"https?://([^/]+)", l)
    domain = domain_match.group(1) if domain_match else ""
    if "google." in domain:
        domain = ""

    # 3. Block foreign TLDs in either the store name (e.g., 'bloop.eu') or domain
    if any(s.endswith(tld) or domain.endswith(tld) for tld in FOREIGN_TLDS):
        return True

    # 4. Allow known Indian stores or legitimate .in domains
    if any(w in s or w in domain for w in INDIAN_STORE_WHITELIST):
        return False
    if domain.endswith(".in") or s.endswith(".in"):
        return False

    # 5. Drop unverified stores with converted-currency decimals (e.g., ₹1,000.76, ₹1,391.15)
    if round(price % 1, 2) != 0.0:
        return True

    return False


def _mock_results(query: str) -> List[Dict]:
    """Deterministic INR fallback so live demos never fail without an API key."""
    clean_q = query.strip().lower()
    base = 10000.0 + (sum(ord(c) for c in clean_q) % 15000)
    return [
        {"title": f"{query} - Standard Edition", "source": "Amazon.in", "price": round(base * 0.96, 2), "rating": 4.5, "link": "https://amazon.in"},
        {"title": f"{query} (Official)", "source": "Flipkart", "price": round(base * 0.94, 2), "rating": 4.4, "link": "https://flipkart.com"},
        {"title": f"{query} - Retail Pack", "source": "Croma", "price": round(base * 1.03, 2), "rating": 4.6, "link": "https://croma.com"},
        {"title": f"{query} Pro", "source": "Reliance Digital", "price": round(base * 1.05, 2), "rating": 4.3, "link": "https://reliancedigital.in"},
        {"title": f"{query} Protective Case", "source": "Meesho", "price": round(base * 0.05, 2), "rating": 4.0, "link": "https://meesho.com"},
    ]


async def _fetch_google_shopping(
    client: httpx.AsyncClient, api_key: str, query: str
) -> List[Dict]:
    wants_refurb = any(
        w in query.lower() for w in ("refurbished", "renewed", "used", "second hand", "pre-owned")
    )

    params = {
        "engine": "google_shopping_light",
        "q": query,
        "google_domain": "google.co.in",
        "gl": "in",
        "hl": "en",
        "location": "Mumbai, Maharashtra, India",
        "api_key": api_key,
    }

    resp = await client.get("https://serpapi.com/search.json", params=params)
    resp.raise_for_status()
    data = resp.json()

    raw_items = data.get("shopping_results", [])
    dropped_no_price = dropped_foreign = dropped_refurb = 0
    foreign_samples = set()

    results = []
    for item in raw_items:
        price = _parse_price(item.get("extracted_price") or item.get("price"))
        if not price:
            dropped_no_price += 1
            continue
        source = item.get("source", "Unknown")
        link = item.get("product_link") or item.get("link") or ""

        if _is_foreign_listing(source, link, price):
            dropped_foreign += 1
            if len(foreign_samples) < 8:
                foreign_samples.add(source)
            continue

        if not wants_refurb:
            if item.get("second_hand_condition") or any(store in source.lower() for store in REFURBISHED_STORES):
                dropped_refurb += 1
                continue

        results.append({
            "title": item.get("title", ""),
            "source": source,
            "price": round(price, 2),
            "rating": float(item.get("rating") or 4.2),
            "link": link,
            "thumbnail": item.get("thumbnail") or item.get("serpapi_thumbnail") or "",
            "product_id": str(item.get("product_id") or ""),
        })

    print(
        f"[FETCH] '{query}' | raw={len(raw_items)} | kept={len(results)} | "
        f"no_price={dropped_no_price} foreign={dropped_foreign} {sorted(foreign_samples)} | "
        f"refurb={dropped_refurb}"
    )
    return results


async def _fetch_amazon_in(
    client: httpx.AsyncClient, api_key: str, query: str
) -> List[Dict]:
    """Fetches structured INR listings directly from Amazon.in via SerpApi."""
    params = {
        "engine": "amazon",
        "amazon_domain": "amazon.in",
        "k": query,
        "api_key": api_key,
    }
    try:
        resp = await client.get("https://serpapi.com/search.json", params=params)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[WARN] Amazon.in fallback failed: {e}")
        return []

    found = []
    for item in data.get("organic_results", []):
        price = _parse_price(item.get("extracted_price") or item.get("price"))
        if not price:
            continue
        title = item.get("title", "")
        if not title:
            continue

        found.append({
            "title": title,
            "source": "Amazon.in",
            "price": round(price, 2),
            "rating": float(item.get("rating") or 4.3),
            "link": item.get("link") or "https://www.amazon.in",
            "thumbnail": item.get("thumbnail") or "",
            "product_id": "",
        })
        if len(found) >= 5:
            break

    print(f"[AMAZON] '{query}' -> found {len(found)} listings")
    return found


async def _extract_price_from_url(client: httpx.AsyncClient, url: str) -> float | None:
    """Lightweight fallback to read JSON-LD or meta price when Google snippets omit it."""
    if not url or not url.startswith("http"):
        return None
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-IN,en;q=0.9",
    }
    try:
        resp = await client.get(url, headers=headers, timeout=4.0, follow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text

        # 1. Check JSON-LD "price" or "lowPrice"
        for pattern in (
            r'"(?:lowPrice|price)"\s*:\s*"?([\d,]+(?:\.\d{1,2})?)"?',
            r'property="product:price:amount"\s+content="([\d,]+(?:\.\d{1,2})?)"',
            r'itemprop="price"\s+content="([\d,]+(?:\.\d{1,2})?)"',
        ):
            m = re.search(pattern, html)
            if m:
                price = _parse_price(m.group(1))
                if price:
                    return price
    except Exception:
        return None
    return None


async def _fetch_organic_site_fallback(
    client: httpx.AsyncClient,
    api_key: str,
    query: str,
    site_domain: str,
    store_name: str,
) -> List[Dict]:
    """
    Queries Google Organic Search restricted to a specific Indian marketplace
    (e.g., site:flipkart.com or site:amazon.in) and extracts price from rich snippets.
    """
    params = {
        "engine": "google",
        "q": f"{query} site:{site_domain}",
        "google_domain": "google.co.in",
        "gl": "in",
        "hl": "en",
        "location": "India",
        "num": 5,
        "api_key": api_key,
    }
    try:
        resp = await client.get("https://serpapi.com/search.json", params=params)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    found = []
    for item in data.get("organic_results", []):
        rich = item.get("rich_snippet", {})
        top_ext = rich.get("top", {}).get("detected_extensions", {})
        bot_ext = rich.get("bottom", {}).get("detected_extensions", {})

        # 1. Try structured rich-snippet price first
        price = _parse_price(top_ext.get("price") or bot_ext.get("price"))

        # 2. Fallback: look for ₹ price inside snippet or extensions text
        if not price:
            text_blob = " ".join([
                item.get("snippet", ""),
                " ".join(rich.get("top", {}).get("extensions", [])),
                " ".join(rich.get("bottom", {}).get("extensions", [])),
            ])
            inr_match = re.search(r"(?:₹|Rs\.?\s*)\s*([\d,]+(?:\.\d{1,2})?)", text_blob)
            if inr_match:
                price = _parse_price(inr_match.group(1))
        
        # 3. Fallback: fetch structured price directly from the product page
        if not price:
            price = await _extract_price_from_url(client, item.get("link", ""))

        if not price:
            continue

        if not price:
            continue

        rating = top_ext.get("rating") or bot_ext.get("rating") or 4.3
        found.append({
            "title": item.get("title", ""),
            "source": store_name,
            "price": round(price, 2),
            "rating": float(rating),
            "link": item.get("link", f"https://{site_domain}"),
        })
        # Keep top 2 valid organic matches per store
        if len(found) >= 2:
            break

    return found


async def fetch_competitor_prices(query: str) -> Tuple[List[Dict], str]:
    cached = _get_cached(query)
    if cached:
        return cached

    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not api_key:
        return _mock_results(query), "demo_mock"

    async with httpx.AsyncClient(timeout=20.0) as client:
        listings = await _fetch_google_shopping(client, api_key, query)

        # Check if major Indian retailers already have a RELEVANT listing
        query_words = [w for w in re.sub(r"[^a-z0-9\s]", " ", query.lower()).split() if len(w) > 1]

        def _is_relevant(item: Dict) -> bool:
            title_l = (item.get("title") or "").lower()
            return all(w in title_l for w in query_words)

        def _has_store(keyword: str) -> bool:
            return any(
                keyword in (item["source"] or "").lower() and _is_relevant(item)
                for item in listings
            )

        fallback_tasks = []
        if not _has_store("amazon"):
            fallback_tasks.append(_fetch_amazon_in(client, api_key, query))

        if not _has_store("flipkart"):
            fallback_tasks.append(
                _fetch_organic_site_fallback(client, api_key, query, "flipkart.com", "Flipkart")
            )

        # Expand to Croma & Reliance Digital when Google Shopping returns fewer than 5 results
        
            if not _has_store("croma"):
                fallback_tasks.append(
                    _fetch_organic_site_fallback(client, api_key, query, "croma.com", "Croma")
                )
            if not _has_store("reliance"):
                fallback_tasks.append(
                    _fetch_organic_site_fallback(
                        client, api_key, query, "reliancedigital.in", "Reliance Digital"
                    )
                )

        source_mode = "serpapi_india"
        if fallback_tasks:
            fallback_results = await asyncio.gather(*fallback_tasks)
            added_any = False
            for batch in fallback_results:
                if batch:
                    listings.extend(batch)
                    added_any = True
            if added_any:
                source_mode = "serpapi_india+organic"

    if listings:
        _set_cache(query, listings, source_mode)
        return listings, source_mode

    return _mock_results(query), "demo_mock_fallback"