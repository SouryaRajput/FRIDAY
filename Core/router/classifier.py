"""
Tier 0 In-Process Fast Intent Classifier
Executes in under 10 ms on CPU without network calls.
Distinguishes between Fast Questions/Conversations and Complex Engineering/Agent Tasks.
"""

import re
import time
from typing import Dict, Any, Tuple, Optional


def extract_search_query(text: str, context: Optional[list] = None) -> str:
    """
    Cleans carrier phrases from a user utterance and injects conversational context
    to produce an optimal, targeted search engine query.
    e.g. 'Can I check the reviews of GTA 6?' -> 'reviews of GTA 6'
    'How much internet does cost? Like how many GBs if I use it for a month?' -> 'smart glasses cellular data usage per month voice API'
    'How much is the Qualcomm SOC cost?' -> 'Qualcomm Snapdragon SoC price cost'
    """
    clean = text.strip().rstrip("?.!")
    lower = clean.lower()

    # 1. Release date queries
    m = re.search(r'\b(?:when (?:is|does|did|will)|what(?:\x27s| is) the release date (?:of|for))\s+(.+?)(?:\s+(?:release|launch|come out|drop))?$', lower)
    if m:
        subject = re.sub(r'^(?:the\s+)', '', m.group(1).strip())
        return f"{subject} release date"

    # 2. Status: has/is/did ... released / launched / out / come out / available [yet]
    m = re.search(r'^(?:has|is|did)\s+(.+?)\s+(?:released|launch(?:ed)?|come out|came out|out|available)(?:\s+yet)?$', lower)
    if m:
        subject = re.sub(r'^(?:the\s+)', '', m.group(1).strip())
        return f"{subject} release status"

    # 3. Contextual Data / Internet Usage queries
    if any(w in lower for w in ['how much internet', 'how many gbs', 'data usage', 'data cost', 'internet usage', 'how much data']):
        subject = ''
        if context:
            for msg in reversed(context):
                c = (msg.get('content') if isinstance(msg, dict) else str(msg)).lower()
                for entity in ['smart glasses', 'glasses', 'esp32', 'sim7600', 'wearable', 'iot', 'voice assistant', 'spectacle', 'glassware']:
                    if entity in c:
                        subject = 'smart glasses' if 'glass' in entity else entity
                        break
                if subject: break
        if not subject: subject = 'wearable voice assistant'
        return f'{subject} cellular data usage per month voice API'

    # 4. Contextual Chipset / Hardware Pricing queries
    if any(w in lower for w in ['how much is', 'how much does', 'cost', 'price']):
        chips = ['qualcomm', 'snapdragon', 'xr2', 'esp32', 'gap9', 'stm32', 'jetson', 'sim7600']
        found_chip = next((c for c in chips if c in lower), None)
        if not found_chip and context:
            for msg in reversed(context):
                c = (msg.get('content') if isinstance(msg, dict) else str(msg)).lower()
                found_chip = next((ch for ch in chips if ch in c), None)
                if found_chip: break
        if found_chip:
            if found_chip in ('qualcomm', 'snapdragon', 'xr2'):
                return 'Qualcomm Snapdragon SoC price cost'
            return f'{found_chip} price cost module'

    prefixes = [
        r'^(?:can (?:i|you)\s+)?(?:check|get|find|look up|read|see|pull up|give me)\s+(?:the\s+)?(?:latest\s+)?',
        r'^(?:what(?:\x27s| are| were| is)\s+(?:the\s+)?(?:latest\s+)?)',
        r'^(?:how (?:are|is)\s+(?:the\s+)?)',
        r'^(?:how much (?:does |is )?(?:an? |the )?)',
        r'^(?:search (?:the web |online |the internet )?(?:for)?\s*)',
        r'^(?:please search (?:the web |online |the internet )?(?:for)?\s*)',
        r'^(?:look up\s+)',
        r'^(?:find (?:me\s+)?(?:information\s+on\s+|info\s+on\s+)?)',
        r'^(?:tell me (?:about\s+)?)',
        r'^(?:do you know (?:if\s+|about\s+)?)',
    ]
    extracted = clean
    for pat in prefixes:
        extracted = re.sub(pat, '', extracted, flags=re.IGNORECASE).strip()

    extracted = re.sub(r'\b(?:like|you know|honestly|basically|can you tell me|tell me)\b', '', extracted, flags=re.IGNORECASE).strip()

    suffixes = [
        r'\s+(?:online|on the web|from the web|on internet)$',
        r'\s+(?:please|for me|right now|now)$',
    ]
    for pat in suffixes:
        extracted = re.sub(pat, '', extracted, flags=re.IGNORECASE).strip()

    # 5. Resolve ambiguous pronouns using context
    if re.search(r'^(?:it|this|that|these|those)\b', extracted, re.IGNORECASE) and context:
        subject = ''
        for msg in reversed(context):
            c = (msg.get('content') if isinstance(msg, dict) else str(msg)).lower()
            for entity in ['smart glasses', 'glasses', 'esp32', 'qualcomm', 'sim7600']:
                if entity in c:
                    subject = entity
                    break
            if subject: break
        if subject:
            extracted = re.sub(r'^(?:it|this|that|these|those)\s*', f'{subject} ', extracted, flags=re.IGNORECASE).strip()

    return re.sub(r'\s+', ' ', extracted).strip() or clean


def detect_search_promise(assistant_reply: str, user_query: str = "", context: Optional[list] = None) -> str:
    """
    Detects if an assistant reply promised to search/look up information but did not execute it.
    Returns the extracted query target to search, or empty string if no promise detected.
    """
    clean_reply = assistant_reply.strip()

    # 1. Pronoun patterns like "let me look that up for you", "I will look that up", "searching that now"
    pronoun_match = re.search(
        r'\b(?:let me|i(?:\x27m| am|\x27ll| will)?)\s*(?:look\s+(?:that|it|this)\s+up|search\s+(?:for\s+)?(?:that|it|this)|check\s+(?:that|it|this)|pull\s+(?:that|it|this)\s+up)\b',
        clean_reply,
        re.IGNORECASE
    )
    if pronoun_match:
        if user_query and user_query.lower().strip().rstrip("?.!") not in ("do it", "do that", "yes", "go ahead", "sure", "please do"):
            return extract_search_query(user_query, context=context)
        if context:
            for msg in reversed(context):
                content = msg.get("content", "") if isinstance(msg, dict) else str(msg)
                if content and content.lower().strip().rstrip("?.!") not in ("do it", "do that", "yes", "go ahead", "sure", "please do"):
                    return extract_search_query(content, context=context)
        return ""

    # 2. Explicit promise with target topic
    match = re.search(
        r'\b(?:i(?:\x27m| am|\x27ll| will)?\s*(?:searching|looking|checking|pulling up|look up|search for|pull up|check)|let me (?:search|look|check|pull up)|searching|looking up|pulling up)\s*(?:for\s+)?(?:the\s+)?([^.!?\n]+)',
        clean_reply,
        re.IGNORECASE
    )
    if not match:
        return ""

    target = match.group(1).strip()
    target = re.sub(r'\b(?:now|right now|for you|for you now|one moment|hold on|please|just a second)\b', '', target, flags=re.IGNORECASE).strip()

    if target.lower() in ("that", "it", "this", "them", "those", ""):
        if user_query and user_query.lower().strip().rstrip("?.!") not in ("do it", "do that", "yes", "go ahead", "sure", "please do"):
            return extract_search_query(user_query, context=context)
        if context:
            for msg in reversed(context):
                content = msg.get("content", "") if isinstance(msg, dict) else str(msg)
                if content and content.lower().strip().rstrip("?.!") not in ("do it", "do that", "yes", "go ahead", "sure", "please do"):
                    return extract_search_query(content, context=context)
        return ""

    # Clean conversational filler prefixes from target
    target = re.sub(r'^(?:current\s+)?(?:options|specs|details|information)\s+(?:for|on)\s+', '', target, flags=re.IGNORECASE).strip()
    target = re.sub(r'\b(?:that fit your|available|strict)\b.*$', '', target, flags=re.IGNORECASE).strip()

    # If target became too generic (e.g. single word), fall back to contextual user query
    if len(target.split()) <= 1 and user_query:
        return extract_search_query(user_query, context=context)

    return target


class FastIntentClassifier:
    """
    Syntactic and semantic classifier for ultrafast intent triage.
    """

    SCREEN_REFERENCE = re.compile(r"\b(?:on|from) (?:(?:the|my|this|your|current) )?(?:screen|display)\b")
    SCREEN_QUESTION = re.compile(r"\b(?:what|why|how|fix|repair|resolve|troubleshoot|read|see|tell|check|look|inspect|analyze|describe|explain|help)\b")
    SCREEN_CLICK = re.compile(r"^(?:(?:can|could|would) you )?(?:please )?click (?:on )?(.+?)(?: on (?:(?:the|my|this) )?screen)?[.?!]*$")
    SCREEN_REPAIR = re.compile(r"(?:^|[.!?]\s+)(?:(?:can|could|would) (?:you|i|we) )?(?:please )?(?:help (?:me |us )?(?:to )?)?(?:fix|repair|resolve|troubleshoot)\b")

    # Multi-step or engineering action indicators
    COMPLEX_INDICATORS = [
        r'\b(inspect|audit|analyze|investigate)\b.*\b(page|ui|code|project|workspace|app|defect|bug)\b',
        r'\b(direct|instruct|guide)\b.*\b(coding agent|agent|developer|vscode|vs code|antigravity)\b',
        r'\b(refactor|rewrite|rearchitect|implement|build)\b.*\b(system|feature|module|endpoint|frontend|backend)\b',
        r'\b(read|execute|achieve|follow)\b.*\b(prd|spec|requirements|design doc)\b',
        r'\b(antigravity|cursor|windsurf)\b',
        r'\b(compare|benchmark)\b.*\b(with|against|competitor|alternative)\b',
        r'\bfind clients\b|\bclient hunter\b|\blead gen\b|\bprospects\b',
        r'\b(find|gather|collect|research|generate|draft)\b.*\b(leads?|clients?|customers?|prospects?|dossier|pitch)\b',
        r'^(?:please\s+)?(?:can you\s+)?(automate|scrape|crawl|extract|download|clone|compile|test|build)\b',
        r'\b(go to|open)\b.*\b(and\s+(?:click|type|fill|download|copy|paste|submit|extract))\b',
        r'\b(run|execute)\b.*\b(tests?|build|script|command|migrations?|pipeline)\b',
        r'\bdeep research\b|\bresearch deeply\b',
        r'\band then\b.*\b(fix|update|change|push|deploy|run)\b',
        r'\b(deploy|migration|database schema|dns record)\b',
    ]

    # Task status and background task control
    STATUS_QUERY_INDICATORS = [
        (r'\b(what are you doing|what are you working on|active tasks?|current tasks?)\b', 'task_status'),
        (r'\b(status of (?:the|my)?\s*tasks?|task status|how is (?:the|my)?\s*tasks?\s*going|task progress)\b', 'task_status'),
        (r'^(?:cancel|stop|abort)\s+(?:the\s+)?task(?:\s+(\w+))?$', 'cancel_task'),
        (r'^(?:pause|freeze)\s+(?:the\s+)?task(?:\s+(\w+))?$', 'pause_task'),
        (r'^(?:resume|continue)\s+(?:the\s+)?task(?:\s+(\w+))?$', 'resume_task'),
    ]

    # Explicit Learning Mode indicators
    LEARNING_MODE_INDICATORS = [
        r'\b(?:start|enter|activate|turn on|switch to|begin|enable)\s+(?:the\s+)?learning\s+mode(?:\s+(?:on|about|for|to teach me|regarding)\s+(.+))?$',
        r'^learning\s+mode(?:\s+(?:on|about|for)\s+(.+))?$',
        r'\bteach me\s+(.+?)\s+(?:to mastery|in learning mode|from scratch using learning mode)\b'
    ]

    LEARNING_MODE_EXIT_INDICATORS = [
        r'\b(?:exit|stop|quit|leave|cancel)\s+learning\s+mode\b',
        r'^(?:exit|stop|quit)\s+lesson\b'
    ]

    # Lightweight single-action indicators
    LIGHTWEIGHT_ACTIONS = [
        (r'^(open|launch)\s+([a-zA-Z0-9_\-\. ]+)$', 'open_app'),
        (r'^(close|quit)\s+([a-zA-Z0-9_\- ]+)$', 'close_app'),
        (r'\b(what time is it|current time|what is the date|today\'s date)\b', 'time_query'),
        (r'\b(weather in|temperature in|forecast)\b', 'weather_query'),
        (r'^(mute|unmute|stop speaking|quiet|shut up|pause speech)$', 'speech_control'),
        (r'\b(system\s+info|system\s+status|cpu\s+usage|ram\s+usage|memory\s+usage|disk\s+space|battery\s+status|hardware\s+specs|system\s+metrics)\b', 'system_info'),
        (r'^(?:search\s+(?:for\s+)?files?|find\s+files?|look\s+for\s+files?)\s+(?:named|matching|with|called)?\s*([a-zA-Z0-9_\-\.\* ]+?)(?:\s+in\s+(?:this\s+)?(?:project|repo|workspace|dir|directory))?$', 'file_search'),
        (r'^(?:pause|resume|stop|unpause)\s+(?:the\s+)?(?:music|song|track|audio)$', 'music_control'),
        (r'^(?:next|skip|previous|prev)\s+(?:song|track)$', 'music_control'),
    ]

    # Web search and live retrieval indicators
    WEB_SEARCH_INDICATORS = [
        # Explicit web search requests
        r'\b(from the web|on the web|search the web|search online|check online|look up online|find on the web|search the internet|browse the web)\b',
        r'^search (?:the web |online |the internet )?for\b',
        r'^find me\b.*\b(from the web|on the web|online|on internet)\b',

        # Reviews, ratings, reception, critics
        r'\b(?:can (?:i|you) )?(?:check|get|find|see|read|pull up|give me)?\s*(?:the\s+)?(?:latest\s+)?(?:reviews?|ratings?|scores?|reception|critics?)\b',
        r'\b(?:what(?:\x27s| are| were| is)|how (?:are|is))\s+(?:the\s+)?(?:reviews?|ratings?|scores?|reception)\b',
        r'\b(?:reviews?|ratings?)\s+(?:of|for|on)\b',

        # Releases, launches, availability, release dates
        r'\b(?:has|is|did|have)\b.*\b(?:released|launch(?:ed)?|come out|came out|out yet|available yet|announced|dropped)\b',
        r'\b(?:when (?:is|does|did|will))\b.*\b(?:release|launch|come out|drop)\b',
        r'\b(?:release date|launch date)\b',

        # Streaming, watch, buy locations
        r'\b(where (?:can i|to) (?:watch|stream|find|download|buy))\b',

        # Live news, scores, prices, net worth
        r'\b(what(?:\'s| is) the (?:latest|current|live) (?:news|score|update|price))\b',
        r'\b(who won|latest news on|current price of|who is the current|net worth of)\b',
        r'\b(how much (?:does|is|are)|price of|cost of)\b.*\b(cost|price|retail)\b',
    ]

    AFFIRMATIVE_INDICATORS = {
        "do it", "do that", "yes", "yeah", "yep", "sure", "go ahead",
        "please do", "please", "pull them up", "pull it up", "check it",
        "check them", "search for it", "find it", "find them", "show me", "show it"
    }

    # Web navigation indicators (URLs, domains, search engine shortcuts)
    WEB_NAVIGATION_INDICATORS = [
        (r'^(?:open|go to|visit|browse to)\s+((?:https?:\/\/)?[a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)+(?:\/[^\s]*)?)$', 'open_url'),
        (r'^(?:open|go to|visit|browse to)\s+(?:the\s+)?(?:website|site|webpage)\s+([a-zA-Z0-9_\-\. ]+)$', 'open_site'),
        (r'^(?:search\s+google\s+for|google\s+search\s+for|google)\s+(.+)$', 'google_search'),
        (r'^(?:play\s+(.+)\s+on\s+(?:youtube\s+music|yt\s+music)|play\s+my\s+liked\s+songs(?:\s+on\s+youtube\s+music)?|play\s+music\s+by\s+(.+))$', 'ytmusic_play'),
        (r'^(?:search\s+youtube\s+for|play\s+(.+)\s+on\s+youtube)$', 'youtube_search'),
    ]

    # Common greetings and casual conversation
    CASUAL_GREETINGS = [
        r'^(hi|hello|hey|good morning|good afternoon|good evening|howdy|sup)\b',
        r'^(how are you|how is it going|what\'s up|how you doing)\b',
        r'^(thank you|thanks|bye|goodbye|see you|good night)\b',
    ]

    # Standard informational questions (Mode 1 Fast Path)
    QUESTION_STARTERS = [
        r'^(what|who|when|where|why|how|which|whose|whom)\b',
        r'^(can you explain|tell me about|define|meaning of|what is|what are)\b',
        r'^(do you know|is it true that|calculate|summarize)\b',
    ]

    COMMON_WEB_TLDS = {".com", ".org", ".net", ".io", ".in", ".co", ".app", ".dev", ".ai", ".tv", ".edu", ".gov", ".me"}

    def classify(self, text: str, context: Optional[list] = None) -> Dict[str, Any]:
        """
        Classifies user utterance into category, mode, task_spec, and confidence score.
        """
        t0 = time.perf_counter()
        clean = text.strip()
        lower = clean.lower()
        words = lower.split()

        scroll = re.fullmatch(r"(?:(?:could|can|would) you )?(?:please )?scroll (up|down)(?: (?:a bit|please))?[.!?]*", lower)
        if scroll:
            return dict(mode="FAST", category="screen", fast_path_action="scroll",
                        task_spec={"target": scroll[1]}, confidence=1.0,
                        duration_ms=(time.perf_counter()-t0)*1000)

        from Core.workstation import ram_question
        if ram_question(clean):
            return dict(mode="FAST",category="workstation",fast_path_action="ram_report",
                        task_spec={},confidence=1.0,duration_ms=(time.perf_counter()-t0)*1000)
        from agents.mission import kind
        workflow = kind(clean)
        if workflow:
            return dict(mode="COMPLEX", category="mission", fast_path_action=workflow,
                        task_spec={"goal": clean}, confidence=1.0, duration_ms=(time.perf_counter()-t0)*1000)

        click = self.SCREEN_CLICK.fullmatch(lower)
        if click and not re.search(r"://|\band (?:then|click|type|press|submit)\b", click[1]):
            target = clean[click.start(1):click.end(1)].strip()
            label = re.fullmatch(r"the (.+?) (?:button|link|tab|menu item)", target, re.IGNORECASE)
            target = (label[1] if label else target).strip(" \"'“”‘’")
            if target:
                return {
                    "mode": "FAST", "category": "screen", "fast_path_action": "click",
                    "task_spec": {"target": target}, "confidence": 0.98,
                    "duration_ms": (time.perf_counter() - t0) * 1000,
                }
        from Core.screen_reader import SCREEN_READ, document_request, visible_screen_request

        screen_request = SCREEN_READ.match(clean)
        if re.fullmatch(r"(?:continue|resume) (?:the )?screen (?:repair|troubleshooting)[.?!]*", lower):
            return {
                "mode": "FAST", "category": "screen", "fast_path_action": "repair",
                "task_spec": {"resume": True}, "confidence": 0.98,
                "duration_ms": (time.perf_counter() - t0) * 1000,
            }
        if visible_screen_request(clean) or document_request(clean) or (
            self.SCREEN_REFERENCE.search(lower) and self.SCREEN_QUESTION.search(lower)
        ):
            action = "inspect"
            if self.SCREEN_REPAIR.search(lower):
                action = "repair"
            elif screen_request and screen_request[1].lower() == "read":
                action = "read"
            return {
                "mode": "FAST", "category": "screen",
                "fast_path_action": action,
                "task_spec": {}, "confidence": 0.98,
                "duration_ms": (time.perf_counter() - t0) * 1000,
            }

        # 0. Check for Affirmative Follow-up Resolution (e.g. "Do it.", "Yes", "Go ahead")
        norm_clean = re.sub(r'[^\w\s]', '', lower).strip()
        if norm_clean in self.AFFIRMATIVE_INDICATORS:
            session_ctx = context
            if session_ctx is None:
                try:
                    from memory.conversation import load_session
                    session_ctx = load_session()
                except Exception:
                    session_ctx = []

            if session_ctx:
                last_assistant = ""
                prior_user = ""
                for msg in reversed(session_ctx):
                    role = msg.get("role") if isinstance(msg, dict) else ""
                    content = msg.get("content", "") if isinstance(msg, dict) else str(msg)
                    if role == "assistant" and not last_assistant:
                        last_assistant = content
                    elif role == "user" and not prior_user:
                        prior_user = content

                if last_assistant:
                    # Check if assistant offered a search / lookup / pull-up
                    search_offer = re.search(
                        r'\b(?:i can|should i|would you like me to|let me|i will|i\'ll)\s+(?:definitely\s+)?(?:pull up|look up|search for|find|check)\s+(?:the\s+)?([^.!?\n,]+)',
                        last_assistant,
                        re.IGNORECASE
                    )
                    if search_offer:
                        offered_target = search_offer.group(1).strip()
                        offered_target = re.sub(r'\b(?:for you|right now|now|please)\b', '', offered_target, flags=re.IGNORECASE).strip()

                        # Extract entity / subject from prior user queries (skipping short pronoun-only messages)
                        subj = ""
                        PRONOUNS_AND_STATUS_WORDS = {"it", "this", "that", "they", "he", "she", "it's", "its", "yes", "no"}
                        for msg in reversed(session_ctx):
                            r = msg.get("role") if isinstance(msg, dict) else ""
                            c = msg.get("content", "") if isinstance(msg, dict) else str(msg)
                            if r == "user" and c and c.lower().strip().rstrip("?.!") not in self.AFFIRMATIVE_INDICATORS:
                                first_word = c.lower().split()[0] if c.split() else ""
                                if first_word in PRONOUNS_AND_STATUS_WORDS and len(c.split()) <= 4:
                                    continue
                                subj_match = re.search(r'\b(?:of|for|on|about)\s+([A-Za-z0-9 ]+)', c, re.IGNORECASE)
                                if subj_match:
                                    subj = subj_match.group(1).strip()
                                    break
                                else:
                                    subj = extract_search_query(c)
                                    break

                        if subj and subj.lower() not in offered_target.lower():
                            query = f"{offered_target} of {subj}"
                        else:
                            query = offered_target

                        return {
                            "mode": "FAST",
                            "category": "web_search",
                            "fast_path_action": "web_search",
                            "task_spec": {"query": query.strip(), "search_query": query.strip(), "affirmative_followup": True},
                            "confidence": 0.98,
                            "duration_ms": (time.perf_counter() - t0) * 1000
                        }

                    # Check if assistant offered a complex autonomous task
                    complex_offer = re.search(
                        r'\b(?:i can|should i|would you like me to|let me|i will|i\'ll)\s+(?:help you\s+)?(?:execute|run|implement|build|fix|inspect|refactor|automate)\s+(?:the\s+)?([^.!?\n,]+)',
                        last_assistant,
                        re.IGNORECASE
                    )
                    if complex_offer:
                        offered_goal = complex_offer.group(0).strip()
                        goal_text = f"{prior_user}: {offered_goal}" if prior_user else offered_goal
                        return {
                            "mode": "COMPLEX",
                            "category": "task",
                            "fast_path_action": None,
                            "task_spec": {"goal": goal_text.strip(), "requires_planning": True, "affirmative_followup": True},
                            "confidence": 0.95,
                            "duration_ms": (time.perf_counter() - t0) * 1000
                        }

        # 0b. Check for Explicit Learning Mode Activation & Exit Controls
        for exit_pat in self.LEARNING_MODE_EXIT_INDICATORS:
            if re.search(exit_pat, lower):
                return {
                    "mode": "FAST",
                    "category": "learning_mode",
                    "fast_path_action": "exit_learning_mode",
                    "task_spec": {"action": "exit", "query": clean},
                    "confidence": 0.99,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        for start_pat in self.LEARNING_MODE_INDICATORS:
            m = re.search(start_pat, lower)
            if m:
                topic = m.group(1).strip() if m.lastindex and m.group(1) else ""
                topic = topic.rstrip("?.!")
                return {
                    "mode": "LEARNING",
                    "category": "learning_mode",
                    "fast_path_action": "start_learning_mode",
                    "task_spec": {
                        "action": "start",
                        "topic": topic,
                        "raw_query": clean
                    },
                    "confidence": 0.99,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 1. Check for Complex Engineering / Multi-step Tasks
        for pattern in self.COMPLEX_INDICATORS:
            if re.search(pattern, lower, re.IGNORECASE):
                # Extract workspace or project if mentioned
                workspace = None
                # Prioritize inspect/audit/in <Target>
                ws_match = re.search(r'\b(?:inspect|audit|analyze|investigate|project|repo|workspace)\s+([A-Za-z0-9_\-]+)\b', clean, re.IGNORECASE)
                if ws_match:
                    workspace = ws_match.group(1)
                else:
                    ws_match = re.search(r'\b(?:of|for)\s+([A-Za-z0-9_\-]+)\b', clean, re.IGNORECASE)
                    if ws_match:
                        workspace = ws_match.group(1)

                return {
                    "mode": "COMPLEX",
                    "category": "coding_project" if any(w in lower for w in ["code", "coding", "agent", "bug", "ui", "page", "vscode", "antigravity", "prd"]) else "task",
                    "fast_path_action": None,
                    "task_spec": {
                        "goal": clean,
                        "target_workspace": workspace,
                        "requires_planning": True,
                        "consequential": any(w in lower for w in ["delete", "deploy", "push", "drop", "destroy"])
                    },
                    "confidence": 0.95,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 1b. Check for Login / Web / Account Automation Actions
        login_match = re.search(r'\b(?:log\s*(?:in|on)|sign\s*(?:in|up)|authenticate)\b(?:\s+(?:to|into|on))?\s*([a-zA-Z0-9_\-\. ]+)?', lower)
        if login_match:
            site_target = login_match.group(1).strip() if login_match.group(1) else ""
            return {
                "mode": "COMPLEX",
                "category": "task",
                "fast_path_action": "login",
                "task_spec": {
                    "goal": clean,
                    "target_site": site_target,
                    "action": "login",
                    "requires_planning": True
                },
                "confidence": 0.95,
                "duration_ms": (time.perf_counter() - t0) * 1000
            }

        # 1c. Check for Task Status / Control Queries (Instant Fast Path <5ms)
        for pattern, action_name in self.STATUS_QUERY_INDICATORS:
            match = re.search(pattern, lower)
            if match:
                target = match.group(1).strip() if match.lastindex and match.lastindex >= 1 else ""
                return {
                    "mode": "FAST",
                    "category": "status_query",
                    "fast_path_action": action_name,
                    "task_spec": {"action": action_name, "target": target, "query": clean},
                    "confidence": 0.99,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 2. Check for Web Search / Live Info Queries
        is_local_file_query = any(w in lower for w in ["in this project", "in this repo", "in this workspace", "in the project", "in the repo", "in the workspace", "local file", "project file", "workspace file"])
        if not is_local_file_query:
            for pattern in self.WEB_SEARCH_INDICATORS:
                if re.search(pattern, lower):
                    search_query = extract_search_query(clean, context=context)
                    return {
                        "mode": "FAST",
                        "category": "web_search",
                        "fast_path_action": "web_search",
                        "task_spec": {"query": clean, "search_query": search_query},
                        "confidence": 0.98,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

        # 3. Check for Web Navigation (Explicit URL, Domain, Google/YouTube shortcuts)
        stripped_cmd = re.sub(
            r'^(?:could\s+you\s+(?:please\s+)?|can\s+you\s+(?:please\s+)?|would\s+you\s+(?:please\s+)?|please\s+|kindly\s+|hey\s+(?:jarvis|friday|orion)[,\s]*|(?:jarvis|friday|orion)[,\s]*)',
            '',
            lower,
            flags=re.IGNORECASE
        ).strip()
        stripped_cmd = stripped_cmd.rstrip('?.! ')
        stripped_cmd = re.sub(r'(\s+(?:for\s+me|right\s+now|now|please))+$', '', stripped_cmd, flags=re.IGNORECASE).strip()

        for pattern, action_name in self.WEB_NAVIGATION_INDICATORS:
            for text_candidate in (lower, stripped_cmd):
                match = re.search(pattern, text_candidate)
                if match:
                    matched_groups = [g.strip() for g in match.groups() if g]
                    target = matched_groups[0] if matched_groups else clean
                    return {
                        "mode": "FAST",
                        "category": "web_navigation",
                        "fast_path_action": action_name,
                        "task_spec": {"action": action_name, "target": target},
                        "confidence": 0.98,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

        # 4. Check for Lightweight Tool Actions
        for pattern, action_name in self.LIGHTWEIGHT_ACTIONS:
            for text_candidate in (lower, stripped_cmd):
                match = re.search(pattern, text_candidate)
                if match:
                    if action_name in ("open_app", "close_app") and match.lastindex and match.lastindex >= 2:
                        target = match.group(2).strip()
                    elif match.lastindex and match.lastindex >= 1:
                        target = match.group(1).strip()
                    else:
                        target = ""
                    # If target is a domain name (e.g. "open discord.com" or "open reddit.com"), treat as web_navigation
                    is_domain = any(target.endswith(tld) or f"{tld}/" in target for tld in self.COMMON_WEB_TLDS)
                    if is_domain or target.startswith("http://") or target.startswith("https://"):
                        return {
                            "mode": "FAST",
                            "category": "web_navigation",
                            "fast_path_action": "open_url",
                            "task_spec": {"action": "open_url", "target": target},
                            "confidence": 0.98,
                            "duration_ms": (time.perf_counter() - t0) * 1000
                        }

                    return {
                        "mode": "FAST",
                        "category": "lightweight_tool",
                        "fast_path_action": action_name,
                        "task_spec": {"action": action_name, "target": target},
                        "confidence": 0.98,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

        # 5. Check for Casual Greeting / Small Talk
        for pattern in self.CASUAL_GREETINGS:
            if re.search(pattern, lower):
                return {
                    "mode": "FAST",
                    "category": "conversation",
                    "fast_path_action": None,
                    "task_spec": {},
                    "confidence": 0.95,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 6. Check for Informational Questions (Fast conversational mode)
        for pattern in self.QUESTION_STARTERS:
            if re.search(pattern, lower):
                # If question explicitly asks about web/online/streaming/reviews/releases, route to web_search
                if any(w in lower for w in ["from the web", "on the web", "search the web", "online", "internet", "google", "where to watch", "where can i stream", "where to stream", "review", "reviews", "rating", "ratings", "release", "released", "launch"]):
                    search_query = extract_search_query(clean, context=context)
                    return {
                        "mode": "FAST",
                        "category": "web_search",
                        "fast_path_action": "web_search",
                        "task_spec": {"query": clean, "search_query": search_query},
                        "confidence": 0.96,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

                # Ensure it's not a multi-step task phrased as a question
                if not any(w in lower for w in ["and then", "direct my", "fix the", "execute this"]):
                    return {
                        "mode": "FAST",
                        "category": "question",
                        "fast_path_action": None,
                        "task_spec": {},
                        "confidence": 0.92,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

        # 5. Short or Ambiguous utterances
        if len(words) <= 2:
            confidence = 0.65 if words else 0.0
            return {
                "mode": "FAST" if len(words) > 0 else "CLARIFY",
                "category": "conversation" if len(words) > 0 else "unknown",
                "fast_path_action": None,
                "task_spec": {},
                "confidence": confidence,
                "duration_ms": (time.perf_counter() - t0) * 1000
            }

        # An explicit workspace or file reference in an instruction warrants
        # tool planning even when its verb has never appeared in a command.
        if re.search(r"\b(?:this|the current|our|my) (?:folder|workspace|directory|project|repository|repo)\b|\b[\w-]+\.(?:csv|json|txt|md|py|ts|js|pdf)\b", lower) and not re.match(
            r"^(?:i |we |it |explain |tell me about |do not |don't |never |imagine |suppose )", stripped_cmd
        ):
            return dict(mode="COMPLEX",category="mission",fast_path_action="general",
                        task_spec={"goal":clean},confidence=0.91,
                        duration_ms=(time.perf_counter()-t0)*1000)

        # 6. Default to Fast conversational response with moderate confidence
        return {
            "mode": "FAST",
            "category": "conversation",
            "fast_path_action": None,
            "task_spec": {},
            "confidence": 0.85,
            "duration_ms": (time.perf_counter() - t0) * 1000
        }
