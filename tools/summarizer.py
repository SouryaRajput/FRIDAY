import json
import os
import requests
from dotenv import load_dotenv

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = "google/gemini-2.5-flash"


def summarize_conversation(messages):
    text = ""
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        text += f"{role}: {content}\n"

    prompt = f"""
Summarize the following conversation so an assistant maintains complete context and continuity across turns.
CRITICAL REQUIREMENT: Explicitly capture and preserve all user design decisions, hardware specifications, constraints (e.g. 'prototype has NO camera', 'audio-only', 'ESP32 chip', 'cloud API calls', 'cellular SIM module', 'battery/thermal constraints'), and current project goals.
You MUST output a valid JSON object matching this exact schema:
{{
  "topic_tags": ["list", "of", "topics", "discussed"],
  "important_facts": ["crucial user constraints, hardware specs, and decisions made"],
  "summary": "Concise summary preserving all active constraints, decisions, and goals"
}}

Conversation:
{text}
"""

    # 1. Try fast local Groq client first
    try:
        from Core.ai import groq_client
        if groq_client:
            model_name = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
            res = groq_client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.2
            )
            content = res.choices[0].message.content
            return json.loads(content)
    except Exception as e:
        pass

    # 2. Fallback to OpenRouter if Groq is unavailable
    if OPENROUTER_API_KEY:
        try:
            response = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": OPENROUTER_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.2
                },
                timeout=10
            )
            data = response.json()
            if "choices" in data and len(data["choices"]) > 0:
                content = data["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception as e:
            print("[SUMMARIZER ERROR]", e)

    return {"topic_tags": [], "important_facts": [], "summary": ""}
