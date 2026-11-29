from arcadia.common.models import ContentItem, ContentKind
from arcadia.launchers.web import WebLauncher


def _web(url):
    return ContentItem(id="web:x", title="X", kind=ContentKind.WEB,
                       target=url, section="Web")


def test_opens_via_webbrowser_when_no_cmd():
    opened = []
    wl = WebLauncher(browser_cmd="", opener=opened.append)
    res = wl.launch(_web("https://one.example.com"))
    assert res.ok
    assert opened == ["https://one.example.com"]


def test_uses_browser_cmd_template():
    calls = []
    wl = WebLauncher(browser_cmd="chromium --kiosk {url}", runner=calls.append)
    res = wl.launch(_web("https://two.example.com/"))
    assert res.ok
    assert calls == [["chromium", "--kiosk", "https://two.example.com/"]]


def test_rejects_non_http_url():
    wl = WebLauncher(opener=lambda *_: None)
    res = wl.launch(_web("file:///etc/passwd"))
    assert not res.ok
    assert "refusing" in res.detail


def test_can_handle_only_web():
    wl = WebLauncher()
    rom = ContentItem(id="r", title="R", kind=ContentKind.ROM,
                      target="/x.nes", section="Roms")
    assert wl.can_handle(_web("https://x")) is True
    assert wl.can_handle(rom) is False
