import os
import json
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

from Core.ai import groq_client as client

def classify_intent(text):
    if not client:
        return {"intent": "general"}
        
    system_prompt = """
You are an intent classification engine.
Categorize the user's speech into one of the following intents:
1. "screen_action": The user wants you to perform a physical action on the screen (e.g. click a button, type text, press a key).
2. "screen_query": The user wants you to look at the screen and read, summarize, or describe it.
3. "system_control": The user wants you to open an application, launch a workspace, or control the OS.
4. "study_mode": The user wants to learn a topic with scholarly depth or have a book explained to them. Triggered when they say "teach me [topic] from scratch", "explain this book", "study mode", "learning mode", "simulate [topic]", or "explain NCERT [chapter]". Examples: "Teach me Special relativity from scratch", "FRIDAY explain this book to me", "Study Newton's laws", "Explain NCERT Chapter 3".
5. "web_search": The user is asking about current events, news, live weather, real-time facts, finding movies/shows/streaming options, or explicitly asking you to search the web or check online. Examples: "find me the web series Lost from the web", "what is the global news", "where can I stream Inception", "what's the weather in Tokyo", "search the web for latest AI tools".
6. "dynamic_action": The user wants you to PERFORM a real-world technical task that requires executing commands, making API calls, changing system/cloud settings, managing servers, or doing something actionable beyond just answering a question. Examples: "add my IP to MongoDB Atlas", "restart my server", "deploy my app", "check my disk space", "update my DNS records".
7. "agentic_task": Execution of specific, step-by-step physical actions on the web or system (e.g., navigating, clicking, copying data, interacting with UIs). Examples: "Go to render, copy my URL and paste it on Vercel", "Login to Github and star the repo", "Check my mail", "Read my latest emails on Gmail".
8. "scheduled_task": Tasks involving scheduling, monitoring, recurring actions, or time-based triggers. Examples: "Monitor Bitcoin price", "Every morning at 10 AM summarize AI news", "Remind me to check email at 5 PM".
9. "deep_research": Deep planning, comparisons, budgeting, or generating detailed research reports on any topic. Triggered when the user asks to "plan", "compare", "research", "budget", or "find the cheapest" options. Examples: "Plan a trip to Switzerland under 3 lakh rupees", "Compare iPhone 15 and 16 features", "Deep research the history of Rome".
10. "jee_practice": The user explicitly asks to start a JEE practice session, practice MCQs, or open the JEE practice arena.
11. "internet_detective": The user wants to investigate a company (stock analysis, financials, future plans, investment analysis), research a person (biography, career, social presence), or analyze a conversation/person they are chatting with on screen (personality profiling, reply suggestions). Use sub-types: "company" for company/stock analysis, "person" for individual research, "conversation" for analyzing chat messages and suggesting replies. Examples: "analyse Tesla", "who is Elon Musk", "analyse this person", "suggest a reply", "how does this person talk", "hook this person".
12. "singing_coach": The user explicitly asks to start the singing coach, do a vocal warm-up, practice singing, or train their pitch/voice. Examples: "open the singing coach", "I want to practice singing", "let's do a vocal warm-up", "help me train my pitch", "start singing practice".
13. "client_hunter": The user wants to find customers/clients/leads/prospects for the project they are working on, do sales research/outreach, or manage follow-ups. Examples: "find clients for this project", "who could I sell this to", "find prospects", "draft outreach", "send follow ups", "send to prospect 4", "send top 5".
14. "general": General conversation, answering academic questions, explaining concepts normally, or anything else.

IMPORTANT: 
- For live info/news, classify as "web_search". 
- For specific technical actions, classify as "dynamic_action". 
- For physical web navigation, execution, and UI interactions, classify as "agentic_task".
- For deep planning, generating reports, budgeting, or thorough research, classify as "deep_research".
- For any time-based monitoring or recurring jobs, classify as "scheduled_task".
- For investigating companies, people, or analyzing conversations, classify as "internet_detective". Set action_type to "company", "person", or "conversation".
- If they just want information or conversation, use "general".

Output ONLY valid JSON:
{
  "intent": "<intent_name>",
  "target": "<target object/app/text if applicable. If study_mode, the specific topic to teach. If dynamic_action, the full task description. If internet_detective, the company/person name or empty for conversation mode.>",
  "action_type": "<if screen_action: 'click', 'type', or 'press'. If internet_detective: 'company', 'person', or 'conversation'. Otherwise empty string>"
}
"""

    try:
        groq_model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        response = client.chat.completions.create(
            model=groq_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text}
            ],
            temperature=0.0
        )
        content = response.choices[0].message.content.strip()
        import re
        content = re.sub(r'```json|```', '', content).strip()
        return json.loads(content)
    except Exception as e:
        print("[INTENT CLASSIFIER ERROR]", e)
        return {"intent": "general"}
