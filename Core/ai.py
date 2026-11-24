import requests
import json
from dotenv import load_dotenv
import os
from Core.policy import get_system_prompt
from memory.conversation import add_user_message, add_assistant_message
from Core.thinking import think_before_reply
import re

from Identity.manager import load_identity

from groq import Groq

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    print("⚠️ WARNING: GROQ_API_KEY is not set in .env")

import httpx
import socket

# Force IPv4 to prevent 5-second macOS IPv6 DNS timeouts
old_getaddrinfo = socket.getaddrinfo
def new_getaddrinfo(*args, **kwargs):
    responses = old_getaddrinfo(*args, **kwargs)
    return [r for r in responses if r[0] == socket.AF_INET]
socket.getaddrinfo = new_getaddrinfo

# Use Groq client for low latency with healthy keepalive
http_client = httpx.Client(
    limits=httpx.Limits(keepalive_expiry=120.0, max_keepalive_connections=10),
    timeout=httpx.Timeout(15.0, connect=5.0)
)
groq_client = Groq(api_key=GROQ_API_KEY, http_client=http_client) if GROQ_API_KEY else None
MODEL_NAME = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")

# --------------------------------------------------
# STREAMING RESPONSE (voice + web)
# --------------------------------------------------

def ai_reply_stream(text, is_urgent=False, mood="neutral"):

    # Run the Thinking Layer
    context_packet = think_before_reply(text)
    from Core.latency import tracker
    tracker.mark_checkpoint_once("LLM Context Ready")
    
    system_prompt = get_system_prompt()
    system_prompt += f"""\n
SITUATIONAL AWARENESS:
{context_packet['time_context']}
USER URGENCY: {'HIGH (Speak fast, use no filler words, be direct)' if is_urgent else 'NORMAL'}
USER MOOD: {mood.upper()}

USER PROFILE:
{context_packet['profile']}

RELEVANT MEMORIES:
{context_packet['memories']}

CRITICAL VOICE RULES (HYPER-REALISTIC ACTING):
- You are speaking out loud to a human. This is a VOICE conversation.
- ACT HUMAN. Do not sound like a perfectly polished AI.
- Use filler words naturally ("Well...", "Uh...", "Like", "You know,").
- Use em-dashes (—) frequently to show self-correction or shifting thoughts.
- Use lots of commas (,) to force yourself to take natural breathing pauses.
- Use exclamation marks (!) for excitement or high energy.
- Use ellipses (...) for trailing off or thinking.
- Keep responses to 1-3 sentences MAX. Be extremely concise.
- NEVER use markdown, bullet points, numbered lists, or headers.
- NEVER output internal tags like <tool_call>, <think>, </think>, or XML scaffolding in your spoken response. Speak naturally and directly.
- NEVER unpromptedly bring up old past tasks (like previous PDF downloads, past client outreach, or old scripts) or ask if you should resume them. Only answer the user's immediate current query.
- You are fully integrated with real-time web search, system commands, local files, and email tools. NEVER say "I can't browse the live web" or "I can't send or draft emails" or claim you are in an isolated environment. If asked to draft an email, draft it immediately and note that you can dispatch it once they confirm.
- CRITICAL FACTUAL GROUNDING: NEVER claim that a game, product, movie, or software has not released, does not exist, or has no reviews based on internal memory alone. Your internal weights have a fixed cutoff. If asked about reviews, ratings, release status, or recent events without live web data, never declare it unreleased or non-existent; state that you will check or offer to search.
- If the topic is complex, give the key insight casually and offer to elaborate.
"""

    messages = [{"role": "system", "content": system_prompt}]
    messages += context_packet['history']

    messages.append({
        "role": "user",
        "content": context_packet['user_text']
    })

    if not groq_client:
        yield "Groq API key missing."
        return

    try:
        tracker.mark_checkpoint_once("LLM Request Start")
        stream = groq_client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            temperature=0.4,
            max_tokens=450,
            stream=True
        )
    except Exception as e:
        print("[GROQ API ERROR]", e)
        try:
            from Core.providers import default_gateway
            gw_resp = default_gateway.complete(tier="fast", messages=messages)
            full_reply = gw_resp.content.strip()
            if text and text.strip():
                add_user_message(text)
            if full_reply:
                add_assistant_message(full_reply)
            yield full_reply
            return
        except Exception as gw_e:
            print("[GATEWAY FALLBACK ERROR]", gw_e)
            yield "Sorry, I am having trouble connecting to the model service right now."
            return

    full_reply = ""

    try:
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                full_reply += delta
                yield delta
    except Exception as stream_err:
        print(f"[STREAMING ERROR] {stream_err}")

    # Fallback if streaming produced zero tokens or failed mid-stream
    if not full_reply.strip():
        print("[AI] Groq stream yielded empty response. Initiating gateway fallback...")
        try:
            from Core.providers import default_gateway
            gw_resp = default_gateway.complete(tier="fast", messages=messages)
            if gw_resp and gw_resp.content and gw_resp.content.strip():
                full_reply = gw_resp.content.strip()
                yield full_reply
        except Exception as gw_e:
            print(f"[GATEWAY FALLBACK ERROR] {gw_e}")

    # Final guarantee: never emit empty silence
    if not full_reply.strip():
        full_reply = "I'm here. Could you tell me a bit more about what you'd like to do?"
        yield full_reply

    # Store conversation after stream finishes (only non-empty messages)
    if text and text.strip():
        add_user_message(text)
    if full_reply and full_reply.strip():
        add_assistant_message(full_reply)


# --------------------------------------------------
# THINK + REPLY (tool routing)
# --------------------------------------------------

def ai_think_and_reply(text, tool_result=None):

    # Run the Thinking Layer
    context_packet = think_before_reply(text)

    system_prompt = f"""
You are FRIDAY, a personal AI voice assistant.

SITUATIONAL AWARENESS:
{context_packet['time_context']}

USER PROFILE:
{context_packet['profile']}

RELEVANT MEMORIES:
{context_packet['memories']}

You have access to tools.

Available tool:
search(query) → returns recent web articles including title, summary and source.

CRITICAL VOICE RULES (HYPER-REALISTIC ACTING):
- You are SPEAKING OUT LOUD. Act perfectly human.
- Use filler words naturally ("Um...", "Actually—", "Well,").
- Use em-dashes and commas to force breathing pauses.
- Maximum 2 sentences. Be direct and casual.
- NEVER use markdown, bullet points, or lists.
- NEVER structure your answer. Just talk like a friend.
- If you need a tool, return JSON silently.

TOOL FORMAT:
If a tool is needed, return ONLY this JSON:
{{
 "intent": "tool",
 "tool": "search",
 "input": "query here"
}}

Otherwise return ONLY this JSON:
{{
 "intent": "general",
 "reply": "your short spoken response"
}}
"""

    messages = [{"role": "system", "content": system_prompt}]

    if tool_result:
        messages.append({
            "role": "system",
            "content": "Summarize the following search results naturally."
        })

        messages.append({
            "role": "assistant",
            "content": f"Search results:\n{tool_result}"
        })

    messages += context_packet['history']

    messages.append({
        "role": "user",
        "content": context_packet['user_text']
    })

    if not groq_client:
        return {"intent": "general", "reply": "Groq API key missing."}

    try:
        response = groq_client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            temperature=0.4
        )
        content = response.choices[0].message.content.strip()
    except Exception as e:
        print("[GROQ API ERROR]", e)
        return {
            "intent": "general",
            "reply": "Sorry, I am having trouble connecting to my brain servers."
        }

    # second pass after tool
    if tool_result:

        add_user_message(text)
        add_assistant_message(content)

        return {
            "intent": "general",
            "reply": content
        }

    # detect JSON tool instructions
    json_match = re.search(r"\{.*?\}", content, re.DOTALL)

    if not json_match:

        add_user_message(text)
        add_assistant_message(content)

        return {
            "intent": "general",
            "reply": content
        }

    try:
        result = json.loads(json_match.group())
    except Exception:

        add_user_message(text)
        add_assistant_message(content)

        return {
            "intent": "general",
            "reply": content
        }

    intent = result.get("intent", "general")
    reply = result.get("reply", "")
    tool = result.get("tool")
    tool_input = result.get("input")

    valid_intents = ["study", "code", "fun", "life", "general", "tool"]
    if intent not in valid_intents:
        intent = "general"

    add_user_message(text)

    if reply:
        add_assistant_message(reply)

    return {
        "intent": intent,
        "reply": reply,
        "tool": tool,
        "input": tool_input
    }
