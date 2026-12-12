import os
import re
from typing import Dict, List, Tuple
import numpy as np
from pydantic import BaseModel

try:
    from google import genai
except ImportError:
    genai = None

try:
    from sentence_transformers import CrossEncoder
except ImportError:
    CrossEncoder = None

_cross_encoder = None

VARIANT_MODIFIERS = {
    "pro", "max", "plus", "ultra", "mini", "lite", "air", "se", "fe",
    "neo", "prime", "turbo", "xl", "fold", "flip", "slim",
}
ACCESSORY_PHRASES = (
    "empty box", "mouse pad", "mousepad", "carry case", "travel case",
    "protective case", "silicone cover", "back cover", "flip cover",
    "screen guard", "screen protector", "tempered glass", "charging cable",
    "replacement ear", "ear pads", "ear cushions", "spare battery",
    "compatible with", "suitable for",
)
STRICT_ACCESSORY_WORDS = {
    "case", "cover", "skin", "pouch", "sleeve", "strap", "band",
    "charger", "cable", "adapter", "protector", "decal", "sticker",
}
BUNDLE_PHRASES = (
    "streamer pack", "starter pack", "creator pack", "combo pack",
    "value pack", "gift pack", "pack of", "set of", "kit with",
    "bundle with", "combo with",
)
BUNDLE_WORDS = {"bundle", "combo", "kit"}

REFURBISHED_PHRASES = (
    "refurbished", "renewed", "pre-owned", "preowned", "open box",
    "open-box", "unboxed", "second hand", "fair grade", "superb grade",
    "good grade",
)
REFURBISHED_WORDS = {"used", "refurb"}
STORAGE_PATTERN = re.compile(r"\b(\d+(?:gb|tb))\b")


class FilterResult(BaseModel):
    valid_indices: List[int]


def _get_cross_encoder():
    global _cross_encoder
    if _cross_encoder is None and CrossEncoder is not None:
        _cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L6-v2")
    return _cross_encoder


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    cleaned = re.sub(r"\b(\d+)\s+(gb|tb|mb|mah|hz|mm|cm|kg|w)\b", r"\1\2", cleaned)
    return cleaned.strip()


def _tokenize(text: str) -> List[str]:
    return [t for t in _normalize(text).split() if t]


def _compute_match_score(query_tokens: List[str], title_tokens: List[str]) -> int:
    if not query_tokens or not title_tokens:
        return 0
    title_set = set(title_tokens)
    matched = sum(1 for t in query_tokens if t in title_set)
    return int(round((matched / len(query_tokens)) * 100))


def _is_refurbished_title(title: str, query_norm: str) -> bool:
    """Returns True if title indicates a refurbished/used item not requested in the query."""
    if any(p in query_norm for p in REFURBISHED_PHRASES) or any(
        w in query_norm.split() for w in REFURBISHED_WORDS
    ):
        return False
    title_norm = _normalize(title)
    if any(p in title_norm for p in REFURBISHED_PHRASES):
        return True
    if any(w in title_norm.split() for w in REFURBISHED_WORDS):
        return True
    return False


def _score_and_group(product_query: str, listings: List[Dict]) -> Tuple[List[Dict], str | None]:
    """
    Stage 1 & 2:
    - Scores all (query, title) pairs with a local Cross-Encoder to drop obvious ads.
    - Identifies the canonical Google Shopping product_id of the highest-scoring listing.
    """
    if not listings:
        return [], None

    encoder = _get_cross_encoder()
    if encoder is None:
        return [dict(x) for x in listings], None

    pairs = [(product_query, item.get("title", "")) for item in listings]
    logits = encoder.predict(pairs)
    probs = 1.0 / (1.0 + np.exp(-np.array(logits, dtype=float)))

    scored = []
    for item, logit, prob in zip(listings, logits, probs):
        enriched = dict(item)
        enriched["_ce_logit"] = float(logit)
        enriched["match_score"] = int(round(float(prob) * 100))
        scored.append(enriched)

    top_pid = None
    pid_candidates = [x for x in scored if x.get("product_id") and x["_ce_logit"] > 0.0]
    if pid_candidates:
        best_pid_item = max(pid_candidates, key=lambda x: x["_ce_logit"])
        top_pid = best_pid_item["product_id"]

    filtered = [
        x for x in scored
        if (top_pid and x.get("product_id") == top_pid) or x["_ce_logit"] > -4.5
    ]

    if len(filtered) < 5:
        filtered = sorted(scored, key=lambda x: x["_ce_logit"], reverse=True)[:15]

    return filtered, top_pid


def _filter_with_gemini(
    product_query: str, listings: List[Dict], top_pid: str | None
) -> List[Dict] | None:
    """
    Stage 3 (Online): Uses Gemini 3.5 Flash-Lite with Structured Outputs to return
    all standalone product listings while excluding bundles, kits, and accessories.
    """
    if os.getenv("USE_GEMINI", "true").strip().lower() != "true":
        return None

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or genai is None or not listings:
        return None

    numbered_lines = "\n".join(
        f"{idx}: {item.get('title', '').strip()} (₹{item.get('price', 0)})"
        + (" [SAME_PRODUCT_ID]" if top_pid and item.get("product_id") == top_pid else "")
        for idx, item in enumerate(listings)
    )

    
    print(f"[CANDIDATES]\n{numbered_lines}")

    prompt = (
        f"Target Product: \"{product_query}\"\n\n"
        "You are an e-commerce product matcher. From the numbered listings below, return the "
        "indices of ALL listings that sell this standalone target product.\n\n"
        "INCLUDE:\n"
        "- Different colors or editions of the same model (e.g., Grey, Red, Blue, Black)\n"
        "- Minor wording or spec additions (e.g., 'Optical', 'USB', '12-Month Battery', 'Wireless Hybrid')\n"
        "- Exact model matches that omit storage/RAM in a short title (e.g., 'Samsung Galaxy S23 5G' for 'samsung galaxy s23 256gb'), unless a conflicting storage (like 128GB) is stated\n"
        "- Listings marked [SAME_PRODUCT_ID] unless they are clearly a multi-item bundle\n\n"
        "EXCLUDE:\n"
        "- Multi-product bundles, kits, combos, streamer packs, or listings with '+' joining two products\n"
        "- Accessories (cases, covers, cables, stands, screen guards, mouse pads) unless the user asked for one\n"
        "- Refurbished, renewed, used, pre-owned, or open-box items unless the user asked for one\n"
        "- Different model numbers or tiers (e.g., M171 instead of M185, or Pro/Max/Ultra/Lite mismatch)\n"
        "- Unrelated products or ads\n\n"
        f"Listings:\n{numbered_lines}"
    )

    try:
        client = genai.Client(api_key=api_key)
        interaction = client.interactions.create(
            model="gemini-3.5-flash-lite",
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": FilterResult.model_json_schema(),
            },
        )
        parsed = FilterResult.model_validate_json(interaction.output_text)
        valid_idx_set = {i for i in parsed.valid_indices if 0 <= i < len(listings)}

        query_tokens = _tokenize(product_query)
        matched = []
        for idx in sorted(valid_idx_set):
            item = dict(listings[idx])
            item.pop("_ce_logit", None)
            item.setdefault(
                "match_score",
                max(85, _compute_match_score(query_tokens, _tokenize(item.get("title", "")))),
            )
            matched.append(item)

        print(f"[GEMINI] '{product_query}' (pid={top_pid}) -> kept {len(matched)}/{len(listings)}")
        return matched
    except Exception as e:
        print(f"[WARN] Gemini filter failed, falling back to rules: {e}")
        return None


def _filter_with_rules(
    product_query: str, listings: List[Dict], top_pid: str | None = None
) -> List[Dict]:
    """Stage 3 (Offline Fallback): Deterministic rules + tightened Cross-Encoder floor."""
    query_norm = _normalize(product_query)
    query_tokens = _tokenize(product_query)
    query_set = set(query_tokens)
    query_storages = set(STORAGE_PATTERN.findall(query_norm))
    model_tokens = [
        t for t in query_tokens
        if any(ch.isdigit() for ch in t) and t not in query_storages
    ]
    query_variants = {t for t in query_tokens if t in VARIANT_MODIFIERS}

    matched_items = []
    for item in listings:
        title = item.get("title", "")
        title_norm = _normalize(title)
        title_tokens = _tokenize(title)
        title_set = set(title_tokens)
        is_top_pid = bool(top_pid and item.get("product_id") == top_pid)

        # 1. Tighter Cross-Encoder floor in offline mode (unless canonical product_id matches)
        ce_logit = item.get("_ce_logit")
        if ce_logit is not None and not is_top_pid and ce_logit <= -1.0:
            continue

        # 2. Bundles
        if " + " in title and "+" not in query_norm:
            continue
        if any(p in title_norm and p not in query_norm for p in BUNDLE_PHRASES):
            continue
        if any(w in title_set and w not in query_set for w in BUNDLE_WORDS):
            continue

        # 3. Accessories & "for <product>" structural check
        if any(p in title_norm and p not in query_norm for p in ACCESSORY_PHRASES):
            continue
        half_len = max(4, len(title_tokens) // 2)
        if any(w in title_tokens[:half_len] and w not in query_set for w in STRICT_ACCESSORY_WORDS):
            continue
        if "for" in title_tokens and "for" not in query_set:
            for_idx = title_tokens.index("for")
            first_match_idx = next((i for i, t in enumerate(title_tokens) if t in query_set), None)
            if first_match_idx is not None and for_idx < first_match_idx:
                continue

        # 4. Model numbers & storage across full title + storage conflict check
        if model_tokens and not all(mt in title_set for mt in model_tokens):
            continue
        if query_storages:
            title_storages = set(STORAGE_PATTERN.findall(title_norm))
            if title_storages and not (query_storages & title_storages):
                continue

        # 5. Variant tier check (12-word window)
        title_variants = {t for t in title_tokens[:12] if t in VARIANT_MODIFIERS}
        if query_variants != title_variants:
            continue

        # 6. Token overlap score
        score = _compute_match_score(query_tokens, title_tokens)
        if not is_top_pid and score < 60:
            continue

        enriched = dict(item)
        enriched.pop("_ce_logit", None)
        enriched.setdefault("match_score", score)
        matched_items.append(enriched)

    print(f"[RULES] '{product_query}' (pid={top_pid}) -> kept {len(matched_items)}/{len(listings)}")
    return matched_items


def clean_listings(product_query: str, listings: List[Dict]) -> Tuple[List[Dict], Dict]:
    total_fetched = len(listings)
    query_norm = _normalize(product_query)

    # Pre-filter invalid prices and refurbished/used titles (applies to both Gemini & offline modes)
    base_valid = [
        x for x in listings
        if x.get("title")
        and (x.get("price") or 0) > 0
        and not _is_refurbished_title(x["title"], query_norm)
    ]

    # Stage 1 & 2: Local Cross-Encoder pre-filter + Google product_id grouping
    candidates, top_pid = _score_and_group(product_query, base_valid)

    # Stage 3: Gemini filtering (falls back to offline rules if disabled, errored, or empty)
    matched_items = _filter_with_gemini(product_query, candidates, top_pid)
    if not matched_items:
        matched_items = _filter_with_rules(product_query, candidates, top_pid)

    # Stage 4: IQR Outlier Filtering (only when we have at least 4 valid listings)
    rejected_outliers = 0
    valid_items = matched_items
    if len(matched_items) >= 4:
        prices = np.array([x["price"] for x in matched_items], dtype=float)
        q1, q3 = np.percentile(prices, [25, 75])
        iqr = q3 - q1
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr

        valid_items = [x for x in matched_items if lower_bound <= x["price"] <= upper_bound]
        rejected_outliers = len(matched_items) - len(valid_items)

        if not valid_items:
            valid_items = matched_items
            rejected_outliers = 0

    valid_items.sort(key=lambda x: x["price"])

    # Stage 5: Deduplicate by store name (case-insensitive), keeping lowest price per store
    seen_stores = set()
    deduped_items = []
    for item in valid_items:
        store_key = (item.get("source") or "").strip().lower()
        if store_key and store_key in seen_stores:
            continue
        if store_key:
            seen_stores.add(store_key)
        deduped_items.append(item)
    valid_items = deduped_items

    # Account for both mismatches and duplicate-store drops so badge counts always sum cleanly
    rejected_mismatch = total_fetched - len(valid_items) - rejected_outliers

    stats = {
        "total_fetched": total_fetched,
        "valid_competitors": len(valid_items),
        "rejected_outliers": rejected_outliers,
        "rejected_mismatch": rejected_mismatch,
    }
    return valid_items, stats