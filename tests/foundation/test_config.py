import shutil

import pytest

from pipeline import config
from pipeline.config import load_commodities, load_companies, load_links, load_ports, load_warnings


def test_companies_are_complete():
    companies = load_companies()
    assert len(companies) >= 10
    assert len({c.ticker for c in companies}) == len({c.cik for c in companies}) == len(companies)
    for c in companies:
        assert len(c.cik) == 10 and c.cik.isdigit()
        assert c.wikipedia_articles and c.reason
        assert c.exposure and set(c.exposure) <= {"shipping", "consumer"}


def test_every_company_is_in_one_of_the_four_industries():
    baskets = {}
    for company in load_companies():
        baskets.setdefault(company.industry, []).append(company.ticker)
    assert baskets == {
        "Retail": ["AMZN", "WMT", "TGT", "COST"], "Consumer brands": ["NKE", "CROX", "MAT", "WHR"],
        "Ocean shipping": ["MATX", "ZIM"], "Parcel and freight": ["FDX", "UPS", "EXPD"],
    }


def test_ports_links_and_warnings_are_valid():
    ports = load_ports()
    assert all(port.name and port.country and port.reason for port in ports)
    assert {link.ticker for link in load_links()} <= {c.ticker for c in load_companies()}
    assert any("Strait of Hormuz" in warning.places for warning in load_warnings())


def test_every_commodity_has_trade_and_a_price():
    commodities = load_commodities()
    assert [c.id for c in commodities] == [
        "crude_oil", "refined_oil", "lng", "urea", "dap", "potash", "copper_ore", "refined_copper", "cobalt", "rare_earths", "lithium",
    ]
    assert {c.group for c in commodities} == {"oil", "lng", "fertilizer", "copper", "cobalt", "rare_earths", "lithium"}
    assert config.price_metrics("yahoo_futures")["HG=F"] == "futures_close_usd_per_pound"
    assert config.price_metrics("imf_prices")["PCOBA"] == "price_month_usd_per_tonne"


@pytest.mark.parametrize(
    ("file", "old", "new", "error"),
    [
        ("exposure.toml", 'ticker = "WMT"', 'ticker = "WMTT"', "unknown ticker WMTT"),
        ("exposure.toml", 'ports = ["port231"]', 'ports = ["port9999"]', "unknown port port9999"),
        ("exposure.toml", '["Suez Canal"]', '["Suez"]', "unknown chokepoint Suez"),
        ("exposure.toml", 'evidence = "named"', 'evidence = "guessed"', "unknown evidence guessed"),
        ("exposure.toml", 'countries = ["Vietnam", "Thailand"]', 'countries = ["Vietnam"]', "unknown country of a port Thailand"),
        ("exposure.toml", 'ports = ["port231"]', "", "names no place"),
        ("exposure.toml", 'url = "https://www.cnbc.com', 'url = "www.cnbc.com', "needs a document"),
        ("exposure.toml", 'places = ["port776"]', 'places = ["port9999"]', "unknown place port9999"),
        ("ports.toml", 'id = "port839"', 'id = "port664"', "a port twice"),
        ("ports.toml", 'id = "port839"', 'id = "Oakland"', "not a PortWatch port id"),
        ("commodities.toml", 'id = "urea"', 'id = "dap"', "a commodity twice"),
        ("commodities.toml", 'hs_codes = ["270900"]', 'hs_codes = ["2709"]', "2709 is not a valid HS code"),
        ("commodities.toml", '"CHN", "USA", "IND"', '"CHN", "USA", "CHN"', "no importer, or one twice"),
        ("commodities.toml", 'source = "imf_prices"', 'source = "imf"', "unknown price source imf"),
        ("commodities.toml", "futures_close_usd_per_barrel", "futures_close", "not a valid price metric"),
        ("commodities.toml", "futures_close_usd_per_pound", "futures_close_usd_per_tonne", "HG=F two metrics"),
    ],
)
def test_mistakes_in_config_are_refused(tmp_path, monkeypatch, file, old, new, error):
    shutil.copytree(config.ROOT / "config", tmp_path / "config")
    text = (tmp_path / "config" / file).read_text()
    assert old in text
    (tmp_path / "config" / file).write_text(text.replace(old, new, 1))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    with pytest.raises(ValueError, match=error):
        load_links()
        load_warnings()
        config.price_metrics("yahoo_futures")


def test_the_number_of_ports_is_limited(monkeypatch):
    monkeypatch.setattr(config, "MOST_PORTS", 5)
    with pytest.raises(ValueError, match="lists 45 ports"):
        load_ports()
