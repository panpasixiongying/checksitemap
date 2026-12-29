#!/usr/bin/env python3

from xml.etree import ElementTree
from unittest.mock import Mock

import pytest
import requests
from aurornis import run

from checksitemap import __main__, fetcher, sitemap
from checksitemap.exception import InvalidSitemapError


def run_cmd(xml: str):
    return run(["checksitemap", xml])


def test_check_valid_sitemap_from_local_file():
    result = run_cmd("test_assets/valid_sitemap.xml")
    assert result.successful
    assert result.stderr == ""
    assert result.stdout == "3 of 3 URLs (100%) passed.\n"


def test_check_invalid_sitemap_from_local_file_missing_namespace():
    result = run_cmd(f"test_assets/invalid_sitemap_missing_namespace.xml")
    assert not result.successful
    assert (
        result.stderr == "Warning: missing XML namespace on <urlset> tag: "
        'add the xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" attribute.\n'
    )
    assert result.stdout == "\n3 of 3 URLs (100%) passed.\n"


def test_check_invalid_sitemap_from_local_file_invalid_tag():
    result = run_cmd(f"test_assets/invalid_sitemap_invalid_tag.xml")
    assert not result.successful
    assert result.stderr == "Error: invalid <is_a_cool_page> tag for URL n°1!\n"
    assert result.stdout == "\n2 of 3 URLs (66%) passed.\n"


def test_check_invalid_sitemap_from_local_file_missing_loc():
    result = run_cmd(f"test_assets/invalid_sitemap_missing_loc.xml")
    assert not result.successful
    assert result.stderr == "Error: URL n°1 has no mandatory <loc> tag!\n"
    assert result.stdout == "\n2 of 3 URLs (66%) passed.\n"


def test_check_invalid_sitemap_from_local_file_invalid_priority():
    result = run_cmd(f"test_assets/invalid_sitemap_invalid_priority.xml")
    assert not result.successful
    assert (
        result.stderr
        == 'Warning: invalid value "42" for <priority> tag, must be a number between 0 and 1\n'
    )
    assert result.stdout == "\n2 of 3 URLs (66%) passed.\n"


def test_check_invalid_sitemap_from_local_file_changefreq():
    result = run_cmd(f"test_assets/invalid_sitemap_changefreq.xml")
    assert not result.successful
    assert (
        result.stderr
        == "Warning: invalid value for <changefreq> tag, must be one of the following values: "
        "always, hourly, daily, weekly, monthly, yearly, never\n"
    )
    assert result.stdout == "\n2 of 3 URLs (66%) passed.\n"


def test_check_sitemap_containing_404_error_from_local_file():
    result = run_cmd("test_assets/sitemap_with_404.xml")
    assert not result.successful
    assert (
        result.stderr
        == 'Error: location "https://deuchnord.fr/blog/foo" returns an HTTP 404 status code.\n'
    )
    assert result.stdout == "\n3 of 4 URLs (75%) passed.\n"


def test_check_sitemap_on_non_existing_site():
    result = run_cmd("https://thissitedoesnotexist.dns")
    assert not result.successful
    assert (
        result.stderr
        == "Error: resource not found at https://thissitedoesnotexist.dns.\n"
    )


def test_sitemap_limits_match_protocol():
    assert fetcher.MAX_SITEMAP_SIZE == 52_428_800
    assert sitemap.MAX_SITEMAP_URLS == 50_000


@pytest.mark.parametrize("size", [63, 64])
def test_local_sitemap_within_size_limit(tmp_path, monkeypatch, size):
    monkeypatch.setattr(fetcher, "MAX_SITEMAP_SIZE", 64, raising=False)
    path = tmp_path / "sitemap.xml"
    path.write_bytes(b"x" * size)

    assert fetcher.get_sitemap(str(path)) == "x" * size


def test_local_sitemap_exceeding_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(fetcher, "MAX_SITEMAP_SIZE", 64, raising=False)
    path = tmp_path / "sitemap.xml"
    path.write_bytes(b"x" * 65)

    with pytest.raises(InvalidSitemapError, match="maximum size of 64 bytes"):
        fetcher.get_sitemap(str(path))


def test_local_sitemap_size_is_measured_in_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(fetcher, "MAX_SITEMAP_SIZE", 1, raising=False)
    path = tmp_path / "sitemap.xml"
    path.write_bytes("é".encode("utf-8"))

    with pytest.raises(InvalidSitemapError, match="maximum size of 1 bytes"):
        fetcher.get_sitemap(str(path))


@pytest.fixture
def sitemap_response(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response.url = "https://example.com/sitemap.xml"
    response.headers["Content-Type"] = "text/xml"
    response.encoding = "utf-8"
    response._content = b"x" * 64
    monkeypatch.setattr(fetcher.requests, "get", Mock(return_value=response))
    monkeypatch.setattr(fetcher, "MAX_SITEMAP_SIZE", 64, raising=False)
    return response


@pytest.mark.parametrize("size", [63, 64])
def test_web_sitemap_within_size_limit(sitemap_response, size):
    sitemap_response._content = b"x" * size
    sitemap_response.headers["Content-Length"] = "1000"

    assert fetcher.get_sitemap(sitemap_response.url) == "x" * size


@pytest.mark.parametrize("content_length", [None, "1", "65", "invalid"])
def test_web_sitemap_exceeding_size_limit(sitemap_response, content_length):
    sitemap_response._content = b"x" * 65
    if content_length is not None:
        sitemap_response.headers["Content-Length"] = content_length

    with pytest.raises(InvalidSitemapError, match="maximum size of 64 bytes"):
        fetcher.get_sitemap(sitemap_response.url)


def test_web_sitemap_checks_decompressed_size(sitemap_response):
    # Requests exposes the decompressed body through response.content.
    sitemap_response._content = b"x" * 65
    sitemap_response.headers["Content-Encoding"] = "gzip"
    sitemap_response.headers["Content-Length"] = "24"

    with pytest.raises(InvalidSitemapError, match="maximum size of 64 bytes"):
        fetcher.get_sitemap(sitemap_response.url)


def test_web_sitemap_checks_size_after_fallback(sitemap_response, monkeypatch):
    sitemap_response._content = b"x" * 65
    html_response = Mock(headers={"content-type": "text/html"})
    monkeypatch.setattr(
        fetcher.requests, "get", Mock(side_effect=[html_response, sitemap_response])
    )

    with pytest.raises(InvalidSitemapError, match="maximum size of 64 bytes"):
        fetcher.get_sitemap("https://example.com")


def test_sitemap_accepts_maximum_url_count(monkeypatch):
    xml = ElementTree.fromstring(
        f'<urlset xmlns="{sitemap.XML_NAMESPACE}">'
        + "<url><loc>https://example.com/</loc></url>" * 50_000
        + "</urlset>"
    )
    monkeypatch.setattr(sitemap, "validate_url", lambda url: True)

    assert sitemap.check_sitemap(xml) == (True, 50_000, 50_000)


def test_sitemap_rejects_excess_urls_before_checking_pages(monkeypatch):
    xml = ElementTree.fromstring(
        f'<urlset xmlns="{sitemap.XML_NAMESPACE}">' + "<url/>" * 50_001 + "</urlset>"
    )
    check_url = Mock(return_value=True)
    monkeypatch.setattr(sitemap, "is_url_correct", check_url)

    with pytest.raises(InvalidSitemapError, match="maximum of 50000 URLs"):
        sitemap.check_sitemap(xml)
    check_url.assert_not_called()


def test_cli_reports_sitemap_size_limit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetcher, "MAX_SITEMAP_SIZE", 64, raising=False)
    path = tmp_path / "sitemap.xml"
    path.write_bytes(b"x" * 65)
    monkeypatch.setattr("sys.argv", ["checksitemap", str(path)])

    with pytest.raises(SystemExit) as result:
        __main__.main()

    assert result.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "Error: sitemap exceeds the maximum size of 64 bytes.\n"


def test_cli_reports_sitemap_url_limit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sitemap, "MAX_SITEMAP_URLS", 1, raising=False)
    path = tmp_path / "sitemap.xml"
    path.write_text(f'<urlset xmlns="{sitemap.XML_NAMESPACE}"><url/><url/></urlset>')
    monkeypatch.setattr("sys.argv", ["checksitemap", str(path)])

    with pytest.raises(SystemExit) as result:
        __main__.main()

    assert result.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "Error: sitemap exceeds the maximum of 1 URLs.\n"
