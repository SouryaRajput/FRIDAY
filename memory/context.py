from memory.manager import load_memory
import re
import math
import time

MAX_MEMORY_LINES = 5
SCORE_THRESHOLD = 0.05
HISTORICAL_MAX_AGE_DAYS = 5.0  # Ephemeral historical context expires after 5 days


def tf(word, doc):
    words = doc.split()
    if not words: return 0
    return words.count(word) / len(words)


def build_memory_context(query=None):
    memory = load_memory()
    if not memory:
        return ""

    docs = []
    now = time.time()
    for cat, items in memory.items():
        if not isinstance(items, dict): continue
        for key, entry in items.items():
            val = entry["value"] if isinstance(entry, dict) else entry
            ts = entry["timestamp"] if isinstance(entry, dict) else 0
            imp = entry["importance"] if isinstance(entry, dict) else 1.0

            days_old = max(0, (now - ts) / 86400)
            # Ephemeral past task actions from historical_context expire after 5 days
            if cat == "historical_context" and days_old > HISTORICAL_MAX_AGE_DAYS:
                continue

            doc_text = f"{cat} {key} {val}".lower()
            docs.append({
                "text": doc_text,
                "raw": f"{key}: {val}",
                "ts": ts,
                "importance": imp,
                "cat": cat,
                "days_old": days_old
            })

    # If no query → return top permanent profile/preference facts or very recent memories (<24h)
    if not query:
        non_ephemeral = [d for d in docs if d["cat"] != "historical_context" or d["days_old"] < 1.0]
        non_ephemeral.sort(key=lambda x: x["ts"] * x["importance"], reverse=True)
        return "\n".join([d["raw"] for d in non_ephemeral[:MAX_MEMORY_LINES]])

    # -----------------------------
    # TF-IDF Semantic Scoring
    # -----------------------------
    query_words = set(re.findall(r"\w+", query.lower()))

    # Filter out stop words from query for better targeting
    stop_words = {"what", "how", "is", "the", "a", "an", "do", "you", "my", "i", "can", "to", "and", "or", "so", "um", "uh"}
    query_words = {w for w in query_words if w not in stop_words}

    if not query_words:
        # Fallback to recency if query is just stop words
        non_ephemeral = [d for d in docs if d["cat"] != "historical_context" or d["days_old"] < 1.0]
        non_ephemeral.sort(key=lambda x: x["ts"] * x["importance"], reverse=True)
        return "\n".join([d["raw"] for d in non_ephemeral[:MAX_MEMORY_LINES]])

    # Calculate IDF
    idf = {}
    N = len(docs)
    for word in query_words:
        df = sum(1 for d in docs if word in d["text"])
        idf[word] = math.log((N + 1) / (df + 1)) + 1

    scored = []
    for d in docs:
        tf_idf_score = sum(tf(w, d["text"]) * idf[w] for w in query_words)

        # Exact keyword match bonus
        if any(w in d["text"] for w in query_words):
            tf_idf_score += 0.5

        # Recency multiplier: historical context decays to 0 within 5 days; profile facts decay much slower
        if d["cat"] == "historical_context":
            recency_mult = max(0.0, 1.2 - (d["days_old"] * 0.24))
        else:
            recency_mult = max(0.5, 1.2 - (d["days_old"] * 0.02))

        final_score = tf_idf_score * recency_mult * d["importance"]

        if final_score >= SCORE_THRESHOLD:
            scored.append((final_score, d["raw"]))

    # Sort by score descending
    scored.sort(key=lambda x: x[0], reverse=True)

    context = [s[1] for s in scored[:MAX_MEMORY_LINES]]
    return "\n".join(context)
