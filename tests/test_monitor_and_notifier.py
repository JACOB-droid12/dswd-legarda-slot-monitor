import base64
from contextlib import nullcontext
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import monitor
import notifier


@pytest.fixture(autouse=True)
def clean_session_env(monkeypatch):
    monkeypatch.delenv("APPSHEET_SESSION_B64", raising=False)


def encode(value):
    return base64.b64encode(value.encode()).decode()


def test_storage_from_environment(monkeypatch, tmp_path):
    state = {"cookies": [], "origins": []}
    monkeypatch.setenv("APPSHEET_SESSION_B64", encode(json.dumps(state)))
    assert monitor.load_storage_state(tmp_path / "session.json") == (
        state, "env:APPSHEET_SESSION_B64"
    )


@pytest.mark.parametrize("value", ["a", encode("{"), encode("{}"), encode("[]")])
def test_invalid_storage(monkeypatch, tmp_path, value):
    monkeypatch.setenv("APPSHEET_SESSION_B64", value)
    with pytest.raises(RuntimeError, match="Failed to decode APPSHEET_SESSION_B64"):
        monitor.load_storage_state(tmp_path / "session.json")


def test_storage_from_file(tmp_path):
    path = tmp_path / "session.json"
    path.write_text('{"cookies": []}', encoding="utf-8")
    assert monitor.load_storage_state(path) == ({"cookies": []}, f"file:{path.resolve()}")


def test_missing_storage(tmp_path):
    with pytest.raises(FileNotFoundError):
        monitor.load_storage_state(tmp_path / "session.json")


def test_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_NEW", raising=False)
    monkeypatch.delenv("TEST_COMMENT", raising=False)
    monkeypatch.setenv("TEST_EXISTING", "original")
    path = tmp_path / ".env"
    path.write_text('# TEST_COMMENT=ignored\nTEST_NEW = "a=b"\nTEST_EXISTING=replaced\n', encoding="utf-8")
    monitor.load_dotenv_if_present(path)
    assert monitor.os.environ["TEST_NEW"] == "a=b"
    assert monitor.os.environ["TEST_EXISTING"] == "original"
    assert "TEST_COMMENT" not in monitor.os.environ


@pytest.mark.parametrize(("url", "expected"), [
    ("https://www.appsheet.com/account/login", True),
    ("https://accounts.google.com/signin", True),
    ("https://WWW.APPSHEET.COM/Account/Login", True),
    ("https://www.appsheet.com/start/example", False),
    ("", False),
])
def test_login_url(url, expected):
    assert monitor.is_login_url(url) is expected


class Locator:
    def __init__(self, text="", visible=False, items=()):
        self.text = text
        self.visible = visible
        self.items = items
        self.first = self
        self.click = Mock()
        self.metadata = {"text": text}

    def filter(self, *, has_text):
        return next((item for item in self.items if has_text.search(item.text)), self)

    def count(self):
        return int(self.visible)

    def is_visible(self):
        return self.visible

    def inner_text(self):
        return self.text

    def evaluate(self, _script):
        return self.metadata

    def scroll_into_view_if_needed(self, **_kwargs):
        pass

    def wait_for(self, **_kwargs):
        assert self.visible


@pytest.mark.parametrize(("field", "label"), [
    ("text", "Save"), ("aria", "Submit"), ("testid", "Confirm Appointment")
])
def test_safe_click_blocks(field, label):
    target = Locator()
    target.metadata[field] = label
    with pytest.raises(RuntimeError, match="^SAFETY BLOCK"):
        monitor.safe_click(target, label)
    target.click.assert_not_called()


@pytest.mark.parametrize("label", ["Next", "CASH"])
def test_safe_click_permits(label):
    target = Locator(label)
    monitor.safe_click(target, label)
    target.click.assert_called_once()


class Page:
    def __init__(self):
        self.url = monitor.ROOT_URL
        self.locators = {}
        self.sign_in = Locator()
        self.banner = Locator()
        self.live = False
        self.redirect = None
        self.screenshot = Mock()
        self.wait_for_timeout = Mock()

    def locator(self, selector):
        return self.locators.get(selector, Locator())

    def get_by_role(self, *_args, **_kwargs):
        return self.sign_in

    def get_by_text(self, _pattern):
        return self.banner

    def on(self, event, callback):
        assert event == "response"
        self.response = callback

    def goto(self, url, **_kwargs):
        self.url = self.redirect or url
        if self.live:
            self.response(SimpleNamespace(
                request=SimpleNamespace(method="POST"),
                url=f"https://example.invalid{monitor.LIVE_SYNC_API_FRAGMENT}",
                status=200,
                headers={},
            ))


def set_ready(page, *, closed=False):
    buttons = [Locator("Home", True)]
    if closed:
        buttons.append(Locator("Maintenance", True))
    page.locators.update({
        "button": Locator(items=buttons),
        monitor.SEL_MODE_BUTTON: Locator(items=[Locator("CASH", True)]),
        monitor.SEL_NEXT_BUTTON: Locator("Next", True),
    })


@pytest.mark.parametrize("view", ["home", "form"])
@pytest.mark.parametrize("scenario", ["redirect", "sign-in", "ready", "empty", "locator-error", "recovery"])
def test_readiness(monkeypatch, view, scenario):
    monkeypatch.setattr(monitor, "LOAD_TIMEOUT_SEC", 2)
    page = Page()
    expected = "timeout"
    if scenario == "redirect":
        page.url = "https://accounts.google.com/signin"
        expected = "login_expired"
    elif scenario == "sign-in":
        page.sign_in = Locator("Sign in", True)
        expected = "login_expired"
    elif scenario in ("ready", "recovery"):
        set_ready(page)
        expected = "open" if view == "home" else "ready"
    if scenario in ("locator-error", "recovery"):
        page.get_by_role = Mock(side_effect=RuntimeError("detached"))
    result = monitor.wait_for_home_ready(page) if view == "home" else monitor.wait_for_appsheet_ready(page, "CASH")
    assert result == (expected, page.url)


def test_home_maintenance():
    page = Page()
    set_ready(page, closed=True)
    assert monitor.wait_for_home_ready(page) == ("closed", page.url)


@pytest.mark.parametrize(("scenario", "code", "alert"), [
    ("expired", 0, "expired"),
    ("empty", 1, None),
    ("no-sync", 1, None),
    ("no-details", 1, None),
    ("no-time-slot", 1, None),
    ("wrong-office", 1, None),
    ("banner", 0, None),
    ("no-badge", 0, None),
    ("unavailable-error", 0, None),
    ("body-fallback", 0, None),
    ("open", 0, "slot"),
])
def test_monitor(monkeypatch, tmp_path, capsys, scenario, code, alert):
    page = Page()
    if scenario != "empty":
        set_ready(page)
    if scenario == "expired":
        page.redirect = "https://accounts.google.com/signin"
    page.live = scenario not in ("empty", "no-sync", "expired")
    page.locators.update({
        monitor.SEL_DETAILS_HEADER: Locator("Details", scenario != "no-details"),
        monitor.SEL_TIME_SLOT_DROPDOWN: Locator("TIME SLOT", scenario != "no-time-slot"),
        monitor.SEL_OFFICE_DROPDOWN: Locator(
            "Different Office" if scenario == "wrong-office" else monitor.TARGET_OFFICE, True
        ),
        monitor.SEL_HAS_AVAILABLE_NO: Locator("No", scenario == "no-badge"),
        monitor.SEL_ERROR_MESSAGE: Locator(monitor.UNAVAILABLE_ERROR_PHRASE, scenario == "unavailable-error"),
        "body": Locator(monitor.NO_SLOTS_BANNER if scenario == "body-fallback" else ""),
    })
    page.banner = Locator(monitor.NO_SLOTS_BANNER, scenario == "banner")

    browser = Mock()
    browser.new_context.return_value.new_page.return_value = page
    playwright = SimpleNamespace(chromium=SimpleNamespace(launch=Mock(return_value=browser)))
    monkeypatch.setattr(monitor, "sync_playwright", lambda: nullcontext(playwright))
    monkeypatch.setattr(monitor, "LOAD_TIMEOUT_SEC", 2)
    monkeypatch.setattr(monitor, "select_from_list_popup", Mock())
    monkeypatch.setattr(monitor, "trigger_manual_sync", lambda _page, syncs: syncs[-1])
    session = tmp_path / "session.json"
    session.write_text('{"cookies": []}', encoding="utf-8")
    debug = tmp_path / "debug.png"
    alerts = Mock()
    alerts.check_telegram_status_command.return_value = None

    assert monitor.run_monitor(
        session_file=session, mode_value="CASH", headless=True,
        debug_screenshot=debug, notifier=alerts
    ) == code
    assert alerts.send_session_expired_alert.call_count == int(alert == "expired")
    assert alerts.send_slot_available_alert.call_count == int(alert == "slot")
    if code == 1:
        page.screenshot.assert_called_once_with(path=str(debug), full_page=True)
    output = capsys.readouterr().out
    if scenario == "empty":
        assert "Timed out waiting" in output
    elif scenario == "no-sync":
        assert "Live freshness check failed" in output
    elif scenario in ("no-details", "no-time-slot", "wrong-office"):
        assert "Anti-false-positive guard failed" in output
    browser.close.assert_called_once()


@pytest.mark.parametrize(("chat_id", "expected"), [(999, None), (123, 7)])
def test_status_command(monkeypatch, chat_id, expected):
    response = Mock()
    response.json.return_value = {
        "result": [{"update_id": 7, "message": {"chat": {"id": chat_id}, "text": "/status"}}]
    }
    monkeypatch.setattr(notifier.requests, "get", Mock(return_value=response))
    client = notifier.Notifier(notifier.NotifierConfig(telegram_bot_token="test", telegram_chat_id="123", discord_webhook_url=None, discord_user_id=None))
    monkeypatch.setattr(client, "ack_telegram_updates", Mock())
    assert client.check_telegram_status_command() == expected


def test_telegram_caption_escapes_html(monkeypatch, tmp_path):
    post = Mock()
    monkeypatch.setattr(notifier, "_post_with_retry", post)
    client = notifier.Notifier(notifier.NotifierConfig(telegram_bot_token="test", telegram_chat_id="123", discord_webhook_url=None, discord_user_id=None))
    screenshot = tmp_path / "slot.png"
    screenshot.write_bytes(b"fake image")
    client.send_slot_available_alert(
        screenshot_path=screenshot, form_url="https://example.invalid/?a=1&b=2",
        portal_url=None, office='<>&"', address="Manila", mode="CASH", details_note=None,
    )
    payload = post.call_args.kwargs["data"]
    assert payload["parse_mode"] == "HTML"
    assert "&lt;&gt;&amp;&quot;" in payload["caption"]
    assert "?a=1&amp;b=2" in payload["caption"]
