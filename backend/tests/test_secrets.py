"""API keys never reach logs, the zip is checked at packaging."""
import logging

from app.core.observability import JsonFormatter, redact, setup_logging


def test_redact_url_keys():
    s = 'GET https://api.twelvedata.com/price?symbol=XAU%2FUSD&apikey=FAKEKEY123 "200 OK"'
    assert "FAKEKEY123" not in redact(s) and "apikey=***" in redact(s)
    assert redact("wss://x/?token=abc&x=1") == "wss://x/?token=***&x=1"
    rec = logging.LogRecord("httpx", logging.INFO, "", 0, "url %s", ("https://a?apikey=SECRET1",), None)
    assert "SECRET1" not in JsonFormatter().format(rec)


def test_http_client_logs_silenced():
    setup_logging("INFO")
    assert logging.getLogger("httpx").level == logging.WARNING
