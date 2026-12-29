# Free customs data that names the importer

Checked on 27 December 2026 from public pages only. Nothing was signed up for, subscribed to,
accepted or downloaded.

## Answer

The free AWS listing does name the importing company, but it holds **10 days of data, 1 to 10
September 2022**, not a running feed. It is enough to see what such data looks like and no use for
a signal. No free and permitted source found here gives company-level shipments over time.

## The AWS Marketplace listing

[US Imports Data, by Trademo](https://aws.amazon.com/marketplace/pp/prodview-ei2gunhs6akus)

| Question | What the page says |
|---|---|
| Importer named? | Yes: consignee name and address, also the notify party and the shipper |
| Other fields | Arrival date, bill of lading type and number, HS codes, shipment value, ports of lading and unlading, manifest number, product keywords, TEU, container details, weight, hazardous goods, vessel, carrier |
| Period, free | 1 to 10 September 2022 |
| Period, full product | January 2014 to now, over 135 million shipments. Ask support@trademo.com; no price shown |
| Updates | "Daily" describes the full product. The free part is a fixed sample |
| Origin of the data | US Customs and Border Protection |
| Price | Free, no end date; AWS may charge for storage and transfer |
| Access | An AWS account, a subscription through AWS Data Exchange, and accepting the seller's licence (EULA). Files arrive in S3 |
| Data dictionary, preview | Neither is included |

The listing's title and description advertise the full product, so the 10-day limit is easy to miss.

## Two limits of any such source

- Customs manifest data can be published under
  [19 CFR 103.31](https://www.ecfr.gov/current/title-19/chapter-I/part-103/subpart-C/section-103.31),
  but an importer can ask for its name to be kept confidential. So a missing company does not mean
  that it stopped importing.
- The consignee is often a freight forwarder or a subsidiary. Matching names to tickers is work of its own.

## Other routes

**Census Bureau, monthly imports by port and product: free and permitted, no company names.**
[API overview](https://www.census.gov/data/developers/data-sets/international-trade.html),
[fields](https://api.census.gov/data/timeseries/intltrade/imports/porths/variables.html).
Value and weight by port, country, month and HS code, with sea freight on its own (`VES_VAL_MO`,
`VES_WGT_MO`), from January 2010. Updated monthly with the trade release, revised once a year. It
needs a free API key, which only the user can request. Best next step: footwear (HS 64) from Vietnam
through Los Angeles says something about Nike and Crocs without naming them.

**ImportYeti: names importers, by hand only.**
[Terms](https://www.importyeti.com/terms-of-service). Searching by hand is allowed. Scripts, scraping
and copying the database are not. Shipment records from a paid plan or its API have looser terms.
Useful for checking a link in `config/exposure.toml`, not for the pipeline.

**Not free:** the
[OEC's bill of lading download](https://oec.world/en/resources/bulk-download/bill-of-lading) is
marked Premium.

## Not confirmed

- The text of Trademo's licence: whether it allows storing the sample or showing results from it.
- Whether the 13 companies appear in those 10 days, under which names, or with names withheld.
- The price of the full product.
- The regulation's wording: its site refused automated reading, so the description above comes from
  search results.
- Whether customs sells the raw manifests directly today, and at what price.
