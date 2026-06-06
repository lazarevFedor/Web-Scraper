import scrapy
import re
from urllib.parse import urlparse


class SklPartsSpider(scrapy.Spider):
    name = "skl_parts"

    def __init__(
        self, articles=None, results=None, results_sink=None, *args, **kwargs
    ):
        super(SklPartsSpider, self).__init__(*args, **kwargs)
        self.articles = articles or []

        if results is not None:
            self.results = results
        elif results_sink is not None:
            self.results = results_sink
        else:
            self.results = []

        self.start_urls = []
        self.article_map = {}

        search_url_template = "https://skl-parts.su/catalog/?q={}"

        for article in self.articles:
            search_query = article.lstrip('0') or article
            url = search_url_template.format(search_query)
            self.start_urls.append(url)
            self.article_map[url] = article

    def start_requests(self):
        for url in self.start_urls:
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                meta={"requested_article": self.article_map.get(url, "Unknown")},
                dont_filter=True,
            )

    def parse(self, response):
        requested_article = response.meta.get("requested_article") or "Unknown"

        if requested_article == "Unknown":
            match = re.search(r'[?&]q=([^&]+)', response.url)
            if match:
                requested_article = match.group(1)

        found_price = None

        items = response.css(
            ".catalog_item_wrapp, .catalog_item, .item_block, .item_wrap, "
            ".product-item"
        )

        if items:
            for item in items:
                sku_candidates = item.css(
                    ".article_block .value::text, "
                    ".article .value::text, "
                    ".sku::text, "
                    "[data-sku]::attr(data-sku), "
                    ".price_matrix_wrapper::attr(data-sku)"
                ).getall()

                item_matched = False
                for sku in sku_candidates:
                    if self.match_articles(requested_article, sku):
                        item_matched = True
                        break

                if item_matched:
                    found_price = item.css(
                        ".price_value::text, .price::text, .price span::text"
                    ).get()
                    if found_price:
                        break
        else:
            candidate_skus = response.css(
                ".article_block .value::text, "
                ".article .value::text, "
                ".sku::text, "
                ".product-info-block .article::text, "
                ".item-stock .article::text, "
                "[data-sku]::attr(data-sku)"
            ).getall()

            for text in response.css("body *::text").getall():
                if "артикул" in text.lower():
                    candidate_skus.append(text)

            is_valid_product = False
            for sku in candidate_skus:
                if self.match_articles(requested_article, sku):
                    is_valid_product = True
                    break

            if not is_valid_product:
                parsed_url = urlparse(response.url)
                path_tokens = re.split(r"[-_/?.&=]+", parsed_url.path.lower())
                req_clean = "".join(
                    c for c in str(requested_article).lower() if c.isalnum()
                ).lstrip("0")

                if req_clean and req_clean in path_tokens:
                    is_valid_product = True

            if is_valid_product:
                found_price = response.css(
                    ".price_matrix_wrapper.price_noauth .price_value::text"
                ).get()
                if not found_price:
                    found_price = response.css(".prices_block .price_value::text").get()
                if not found_price:
                    found_price = response.css(".price_value::text").get()

        final_price = "Не найдено"
        if found_price:
            try:
                clean_price = "".join(
                    c for c in str(found_price) if c.isdigit() or c in ".,"
                ).replace(",", ".")
                if clean_price:
                    final_price = float(clean_price)
            except ValueError:
                final_price = found_price

        yield {
            "article": requested_article,
            "site": "skl-parts.su",
            "price": final_price,
        }

    def match_articles(self, requested, found_sku_text):
        if not found_sku_text or not requested:
            return False

        req_clean = "".join(
            c for c in str(requested).lower() if c.isalnum()
        ).lstrip("0")
        if not req_clean:
            return False

        sku_text_clean = re.sub(
            r"(?i)артикул\s*:\s*",
            "",
            str(found_sku_text).lower(),
        ).strip()

        tokens = re.split(r'[;,\n\r\s]+', sku_text_clean)

        for token in tokens:
            token_clean = "".join(c for c in token if c.isalnum()).lstrip('0')
            if token_clean == req_clean:
                return True

        full_clean = "".join(c for c in sku_text_clean if c.isalnum()).lstrip('0')
        if full_clean == req_clean:
            return True

        return False
