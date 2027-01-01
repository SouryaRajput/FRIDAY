from contextlib import nullcontext

from agents import shopping
from memory import conversation, live_context
from voice.live_speech import speech_only


def test_chat_reset_drops_conversation_and_keeps_supported_profile(tmp_path, monkeypatch):
    profile = live_context.UserProfile(tmp_path / "profile.json")
    chat = live_context.LiveChat(profile=profile)
    monkeypatch.setattr(conversation, "SESSION_FILE", tmp_path / "daily.json")
    monkeypatch.setattr(live_context, "_reflect", lambda *a: {
        "summary": "The user is planning an ESP32 prototype.",
        "facts": [
            {"section": "projects", "key": "controller", "value": "ESP32 for my prototype"},
            {"section": "projects", "key": "false status", "value": "The prototype has already shipped"},
        ],
    })
    token = live_context.active_chat.set(chat)
    try:
        conversation.record_exchange("I want to use ESP32 for my prototype.", "We can plan the parts.")
        chat._update(chat.generation)
        assert "ESP32 prototype" in conversation.get_history()[0]["content"]
        assert not conversation.SESSION_FILE.exists()
        conversation.reset_session()
        assert conversation.get_history() == []
        assert profile.read() == {"projects": {"controller": "ESP32 for my prototype"}}
        assert chat.context()["chat_summary"] == ""
    finally:
        live_context.active_chat.reset(token)


def test_link_and_action_text_are_filtered_for_speech():
    assert speech_only("Look at [ESP32 board](https://robu.in/product/esp32/).") == "Look at ESP32 board."
    assert speech_only('route_friday_request {"name":"open_url"}\nThe cart is ready.') == "The cart is ready."


def test_cart_uses_project_context_checks_quantities_and_skips_unavailable(monkeypatch):
    class Mission:
        state = {"turns": ["Go to Robu.in and prepare my cart."]}
        goal = state["turns"][0]
        chat_context = {"recent_turns": [
            {"role": "user", "content": "I'm building EDITH-style glasses around an ESP32."},
        ]}

        def checkpoint(self, step):
            pass

        def ask(self, question):
            raise AssertionError("An already granted site should not ask for approval.")

        def collect(self):
            return False

    replies = [
        {"items": [
            {"label": "ESP32 controller", "query": "ESP32 S3", "quantity": 2},
            {"label": "Cable", "query": "USB C data cable", "quantity": 1},
        ]},
        {"path": "/product/controller/"},
    ]
    decisions = []

    def plan(prompt, data):
        decisions.append(data)
        return replies.pop(0)

    cart = {"/product/controller/": 1}
    mode = "home"
    calls = []

    def command(op, **kw):
        nonlocal mode
        calls.append((op, kw))
        if op == "shop_cart":
            mode = "cart"
        elif op == "shop_search":
            mode = kw["value"]
        elif op == "shop_product":
            mode = "product"
        elif op == "shop_add":
            assert mode == "product"
            assert kw == {"target": "/product/controller/", "value": "1"}
            cart[kw["target"]] += int(kw["value"])
            mode = "added"
        if mode == "cart":
            return {"path": "/cart/", "rows": [{"path": k, "quantity": v} for k, v in cart.items()]}
        if mode == "product":
            return {"path": "/product/controller/", "name": "ESP32-S3 Controller", "canAdd": True}
        if mode == "added":
            return {"notice": "Added"}
        if mode == "home":
            return {}
        return {
            "search": mode, "products": [{"path": "/product/controller/", "name": "ESP32-S3"}]
            if mode == "ESP32 S3" else [],
        }

    monkeypatch.setattr(shopping, "_plan", plan)
    monkeypatch.setattr(shopping, "_command", command)
    monkeypatch.setattr(shopping, "desktop_turn", lambda: nullcontext(True))
    result = shopping.prepare_cart(Mission())
    assert "1 item" in result
    assert "Still to source: Cable" in result
    assert "2 × ESP32-S3 Controller" in result
    assert "EDITH-style glasses" in str(decisions[0]["context"])
    assert calls[-1][0] == "shop_read"
    assert sum(op == "shop_add" for op, _ in calls) == 1


def test_read_robu_cart_only_navigates_and_reads(monkeypatch):
    from agents import shopping

    calls = []
    pages = iter([
        {"path": "/"},
        {"path": "/"},
        {"navigating": True},
        {"path": "/cart/", "rows": [{"quantity": 2, "path": "/product/demo/", "name": "Demo board"}],
         "total": "₹400"},
    ])

    def tab(op, **kwargs):
        calls.append(op)
        return next(pages)

    monkeypatch.setattr(shopping, "tab", tab)
    monkeypatch.setattr(shopping.time, "sleep", lambda _: None)
    assert shopping.read_cart() == "Your Robu cart contains 2 × Demo board. The displayed total is ₹400."
    assert calls == ["shop_read", "shop_read", "shop_cart", "shop_read"]



def test_read_robu_cart_resumes_after_tab_grant(monkeypatch):
    from agents import shopping

    responses = iter([
        "Error: Open FRIDAY Tab Control.",
        "Error: Open FRIDAY Tab Control.",
        {"path": "/cart/", "empty": True},
        {"path": "/cart/", "empty": True},
    ])
    opened, prompts = [], []
    monkeypatch.setattr(shopping, "tab", lambda *_: next(responses))
    monkeypatch.setattr(shopping.time, "sleep", lambda _: None)
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert shopping.read_cart(on_wait=prompts.append) == "Your Robu cart is empty."
    assert opened == ["https://robu.in/cart/"] and len(prompts) == 1
