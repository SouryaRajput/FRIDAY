from unittest.mock import Mock

from agents.mission import Mission
from Core import packages, workstation


def test_stale_native_link_falls_back_to_verified_current_package(monkeypatch):
    old = packages.Package(
        "Pacman", "tailscale", "https://mirror.example/tailscale-1.pkg.tar.zst", "a" * 64, repository="extra"
    )
    fresh = packages.Package(
        "Pacman", "tailscale", "https://mirror.example/tailscale-2.pkg.tar.zst", "b" * 64,
        1234, "tailscale-2.pkg.tar.zst", "extra", b"signature",
    )
    monkeypatch.setattr(packages, "pacman", Mock(return_value=old))
    monkeypatch.setattr(packages, "flatpak", Mock(side_effect=ValueError))
    monkeypatch.setattr(packages, "mirrors", Mock(return_value=["https://mirror.example"]))
    monkeypatch.setattr(packages, "_repository_entry", Mock(return_value=fresh))
    download = Mock(side_effect=[workstation.DownloadHTTPError(404), "Downloaded tailscale-2.pkg.tar.zst"])
    monkeypatch.setattr(workstation, "download", download)
    ask = Mock(side_effect=AssertionError("Download is already requested"))

    result = Mission("Friday, can you download Tailscale?", ask).run()

    assert "Downloaded tailscale-2.pkg.tar.zst" in result
    assert [call.args[0] for call in download.call_args_list] == [old.url, fresh.url]
    assert download.call_args.kwargs["checksum"] == fresh.checksum
    assert download.call_args.kwargs["expected_size"] == 1234
    assert callable(download.call_args.kwargs["verify"])
    ask.assert_not_called()


def test_look_up_then_download_uses_same_named_app(monkeypatch):
    ask = Mock(side_effect=AssertionError("No input required"))
    install = Mock(return_value="Installed and verified org.gnome.Calculator")
    monkeypatch.setattr(workstation, "install", install)
    monkeypatch.setattr(workstation, "_flathub_ref", Mock(return_value="app/org.gnome.Calculator/x86_64/stable"))
    monkeypatch.setattr(packages, "flatpak", Mock(return_value=packages.Package("Flathub", "org.gnome.Calculator")))

    question = "Look up the app GNOME Calculator"
    assert "Found GNOME Calculator on Flathub" in Mission(question, ask).run()
    install.assert_not_called()

    result = Mission("Download it", ask, chat_context={
        "recent_turns": [{"role": "user", "content": question}]
    }).run()
    assert "Installed and verified" in result
    assert install.call_args.args[0] == "org.gnome.Calculator"
    ask.assert_not_called()


def test_plain_package_request_never_installs_flatpak(monkeypatch):
    find_app = Mock()
    monkeypatch.setattr(packages, "flatpak", find_app)
    monkeypatch.setattr(packages, "pacman", Mock(return_value=packages.Package(
        "Pacman", "tree", "https://mirror.example/tree.pkg.tar.zst", "a" * 64
    )))
    download = Mock(return_value="Downloaded tree.pkg.tar.zst")
    monkeypatch.setattr(workstation, "download", download)
    assert "Downloaded tree.pkg.tar.zst" in Mission("Download the package tree", Mock()).run()
    find_app.assert_not_called()


def test_rfc_uses_publisher_directly(monkeypatch):
    download = Mock(return_value="Downloaded rfc9110.txt")
    monkeypatch.setattr(workstation, "download", download)
    ask = Mock(side_effect=AssertionError("No input required"))
    assert "Downloaded rfc9110.txt" in Mission("Download RFC 9110", ask).run()
    assert download.call_args.args[0] == "https://www.rfc-editor.org/rfc/rfc9110.txt"


def test_spoken_app_menu_request_uses_matching_github_linux_release(monkeypatch, tmp_path):
    import hashlib

    from Core import github_apps

    binary = b"\x7fELF" + bytes(4) + b"AI\x02" + b"fixture"
    digest = hashlib.sha256(binary).hexdigest()
    asset = "SampleApp-linux-x86_64.AppImage"
    repo = "publisher/SampleApp"
    url = f"https://github.com/{repo}/releases/download/v1/{asset}"
    index = {"items": [{"name": "SampleApp", "full_name": repo}, {
        "name": "SampleApp-fork", "full_name": "someone/SampleApp-fork", "fork": True,
    }]}
    release = {"assets": [
        {"name": "SampleApp-macos-x64.dmg"},
        {"name": asset, "size": len(binary), "digest": "sha256:" + digest, "browser_download_url": url},
    ]}
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "local"))
    monkeypatch.setattr(packages, "flatpak", Mock(side_effect=ValueError))
    monkeypatch.setattr(github_apps.platform, "system", lambda: "Linux")
    monkeypatch.setattr(github_apps.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(packages, "metadata", Mock(side_effect=[
        Mock(**{"json.return_value": index}), Mock(**{"json.return_value": release}),
        Mock(**{"json.return_value": index}), Mock(**{"json.return_value": release}),
    ]))

    def download(source, cancelled, *, filename, checksum, expected_size, folder):
        assert (source, filename, checksum, expected_size) == (url, asset, digest, len(binary))
        (folder / filename).write_bytes(binary)

    transfer = Mock(side_effect=download)
    monkeypatch.setattr(workstation, "download", transfer)
    ask = Mock(side_effect=AssertionError("The app menu and publisher match need no follow-up"))
    request = "Friday, can you download Sample App to my apps menu?"
    assert "Installed and verified SampleApp" in Mission(request, ask).run()
    launcher = tmp_path / "local/applications/friday.github.publisher.sampleapp.desktop"
    assert launcher.is_file()
    assert "Name=SampleApp" in launcher.read_text()
    assert "already in your Linux app menu" in Mission(request, ask).run()
    transfer.assert_called_once()


def test_opaque_search_redirect_is_not_sent_to_scraper():
    from Core.web_searcher import _result_url

    assert not _result_url("/go/v1/opaque")
    assert _result_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fdownload") == "https://example.org/download"
