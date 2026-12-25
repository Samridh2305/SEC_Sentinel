import pytest

from common.config import settings
from ingestion.filing_downloader import FilingDownloader


class FakeSECClient:
    """Stands in for the SEC website."""
    headers = {}

    def get_company_cik(self, ticker):
        return "0000320193"

    def get_latest_filing(self, cik, form_type):
        return {
            "accessionNumber": "0000320193-26-000001",
            "filingDate": "2026-11-03",
            "primaryDocument": f"aapl-{form_type}.htm",
        }


@pytest.mark.parametrize("form_type", ["10-K", "10-Q", "8-K"])
def test_download_latest_filings(monkeypatch, tmp_path, form_type):
    urls = []

    def fake_download(self, url):
        urls.append(url)
        return "<html>filing</html>"

    monkeypatch.setattr(FilingDownloader, "_download_text", fake_download)
    monkeypatch.setattr(settings, "RAW_FILINGS_DIR", tmp_path)

    filing = FilingDownloader(FakeSECClient()).download_latest_filing(
        ticker="AAPL", form_type=form_type
    )

    assert urls == [
        f"{settings.SEC_ARCHIVES_URL}320193/000032019326000001/"
        f"aapl-{form_type}.htm"
    ]
    assert filing.path == tmp_path / f"aapl-{form_type}.htm"
    assert filing.path.read_text() == "<html>filing</html>"
    assert filing.metadata.form_type == form_type
    assert filing.metadata.filing_date == "2026-11-03"
