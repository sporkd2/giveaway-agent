"""Fixture test for the eBay sold-page parser — including the §2c Best-Offer cases."""
from app.sources.ebay_sold import parse_sold_page

FIXTURE = """
<ul>
  <li class="s-item">
    <a class="s-item__link" href="https://www.ebay.com/itm/123456789012?hash=x"></a>
    <div class="s-item__title">2018 Prizm Luka Doncic RC #280 PSA 10 Gem Mint</div>
    <span class="s-item__caption">Sold Jul 26, 2026</span>
    <span class="s-item__price">$1,255.00</span>
  </li>
  <li class="s-item">
    <a class="s-item__link" href="https://www.ebay.com/itm/223456789012"></a>
    <div class="s-item__title">Luka Doncic 2018 Prizm #280 PSA 10 Mavericks RC</div>
    <span class="s-item__caption">Sold Jul 19, 2026</span>
    <span class="s-item__price"><span class="STRIKETHROUGH">$1,399.00</span></span>
    <span class="s-item__detail">Best offer accepted</span>
  </li>
  <li class="s-item">
    <a class="s-item__link" href="https://www.ebay.com/itm/323456789012"></a>
    <div class="s-item__title">Shop on eBay</div>
    <span class="s-item__price">$20.00</span>
  </li>
</ul>
"""


def test_parses_normal_sale():
    rows = parse_sold_page(FIXTURE)
    normal = [r for r in rows if r["item_id"] == "123456789012"][0]
    assert normal["price_cents"] == 125_500
    assert normal["sold_date"] == "2026-07-26"
    assert normal["bo_flag"] is False
    assert normal["bo_price_unreliable"] is False
    assert normal["currency"] == "USD"


def test_best_offer_with_struck_price_is_flagged_unreliable():
    rows = parse_sold_page(FIXTURE)
    bo = [r for r in rows if r["item_id"] == "223456789012"][0]
    assert bo["bo_flag"] is True
    assert bo["bo_price_unreliable"] is True      # §2c fallback A: excluded from medians
    assert bo["price_cents"] == 139_900           # struck ask, stored but flagged


def test_template_ghost_rows_skipped():
    rows = parse_sold_page(FIXTURE)
    assert all(r["item_id"] != "323456789012" for r in rows)
    assert len(rows) == 2
