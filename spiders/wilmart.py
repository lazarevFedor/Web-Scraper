import scrapy
import re


class WilmartSpider(scrapy.Spider):
    name = "wilmart"

    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 32,
        "DOWNLOAD_DELAY": 0.75,
        "RANDOMIZE_DOWNLOAD_DELAY": True,
        "AUTOTHROTTLE_ENABLED": True,
        "AUTOTHROTTLE_START_DELAY": 1.0,
        "AUTOTHROTTLE_MAX_DELAY": 15.0,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
        "RETRY_TIMES": 1,
        "RETRY_HTTP_CODES": [403, 429, 500, 502, 503, 504],
        "COOKIES_ENABLED": False,
        "USER_AGENT": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "DEFAULT_REQUEST_HEADERS": {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Cache-Control": "max-age=0",
            "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        },
    }

    def __init__(self, articles=None, results=None, results_sink=None, *args, **kwargs):
        super(WilmartSpider, self).__init__(*args, **kwargs)
        self.articles = articles or []

        if results is not None:
            self.results = results
        elif results_sink is not None:
            self.results = results_sink
        else:
            self.results = []

        self.start_urls = []
        self.article_map = {}

        search_url_template = "https://wilmart-sale.com/search/?q={}&s="

        for article in self.articles:
            url = search_url_template.format(article)
            self.start_urls.append(url)
            self.article_map[url] = article

    def start_requests(self):
        for url in self.start_urls:
            orig = self.article_map.get(url, "Unknown")
            protected_url = f"{url}#art={orig}"
            yield scrapy.Request(
                url=protected_url,
                callback=self.parse,
                meta={"requested_article": orig, "original_article": orig},
                dont_filter=True,
            )

    def parse(self, response):
        requested_article = response.meta.get("requested_article") or response.meta.get(
            "original_article"
        )

        if not requested_article:
            urls_to_check = [response.url, response.request.url]
            if "redirect_urls" in response.meta:
                urls_to_check.extend(response.meta["redirect_urls"])
            for url in urls_to_check:
                if "#art=" in url:
                    requested_article = url.split("#art=")[-1]
                    break

        if not requested_article:
            requested_article = next(
                (a for a in self.articles if str(a) in response.url), "Unknown"
            )

        is_product_page = (
            "/search/" not in response.url
            or response.css(".prices_block").get()
            or response.css(".wrap_buy").get()
            or response.css('div[data-tabs="accordion-wrapper"]').get()
        )

        if is_product_page:
            yield from self.parse_product_page(response, requested_article)
            return

        valid_matches = []

        items = response.css(".search_list .item")

        for item in items:
            raw_sku_text = "".join(item.css(".kod ::text").getall()).strip()
            raw_price_text = "".join(item.css(".price ::text").getall()).strip()

            if not raw_sku_text or not raw_price_text:
                continue

            if self.match_articles(requested_article, raw_sku_text):
                clean_price_str = re.sub(r"\s+", "", raw_price_text)
                price_match = re.search(r"[\d.,]+", clean_price_str)

                if price_match:
                    try:
                        num_str = price_match.group(0).replace(",", ".")
                        final_price = float(num_str)
                        if final_price > 0:
                            link = (
                                item.css(".name a::attr(href)").get()
                                or item.css("a.img::attr(href)").get()
                            )
                            item_url = response.urljoin(link) if link else response.url
                            valid_matches.append(
                                (
                                    final_price,
                                    item_url,
                                    self.extract_availability(item, response),
                                )
                            )
                    except ValueError:
                        pass

        if valid_matches:
            available_matches = [m for m in valid_matches if m[2]]

            source = available_matches if available_matches else valid_matches

            best_price, best_url, best_availability = min(
                source,
                key=lambda x: x[0]
            )

            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": best_price,
                "url": best_url,
                "availability": best_availability,
            }
        else:
            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": "",
                "availability": False,
            }

    def parse_product_page(self, response, requested_article):
        found_skus = []
        rows = response.css('div[data-tabs="accordion-wrapper"] table tr')
        if not rows:
            rows = response.xpath("//table//tr")

        for row in rows:
            prop_name = row.xpath("./td[1]//text()").get(default="").strip().lower()
            prop_value = row.xpath("./td[2]//text()").get(default="").strip()
            if "артикул" in prop_name and prop_value:
                found_skus.append(prop_value)

        is_match = any(
            self.match_articles(requested_article, sku) for sku in found_skus
        )

        if is_match:
            final_price = ""
            availability = self.extract_availability(response=response)
            meta_price = response.css('meta[itemprop="price"]::attr(content)').get()
            price_value_text = response.css(".price_value::text").get()

            if meta_price:
                try:
                    final_price = float(meta_price)
                except ValueError:
                    final_price = meta_price
            elif price_value_text:
                price_raw = "".join(
                    response.css(".price_value ::text").getall()
                ).strip()
                clean_price_str = re.sub(r"\s+", "", price_raw)
                price_match = re.search(r"[\d.,]+", clean_price_str)
                if price_match:
                    try:
                        final_price = float(price_match.group(0).replace(",", "."))
                    except ValueError:
                        final_price = price_raw
            else:
                price_raw = "".join(
                    response.css(
                        ".wrap_price .price *::text, .prices_block *::text"
                    ).getall()
                ).strip()
                if price_raw:
                    clean_price_str = re.sub(r"\s+", "", price_raw)
                    price_match = re.search(r"[\d.,]+", clean_price_str)
                    if price_match:
                        try:
                            final_price = float(price_match.group(0).replace(",", "."))
                        except ValueError:
                            final_price = price_raw

            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": final_price,
                "url": response.url,
                "availability": availability,
            }
        else:
            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": "",
                "availability": self.extract_availability(response=response),
            }

    @staticmethod
    def normalize_availability(raw_value):
        if not raw_value:
            return False

        text = re.sub(r"\s+", " ", str(raw_value)).strip()
        lowered = text.lower()

        if re.search(r"\bнет\b", lowered):
            return False
        if re.search(r"\bда\b", lowered):
            return True

        try:
            num = int("".join(c for c in text if c.isdigit()))
            return num > 0
        except (ValueError, TypeError):
            pass

        return False

    def extract_availability(self, item=None, response=None):
        parts = []

        if item is not None:
            parts.extend(item.css(".sklad ::text").getall())
            parts.extend(item.css(".sklad .nal.yes ::text").getall())
            parts.extend(item.css(".sklad .nal.no ::text").getall())
            parts.extend(item.css(".name_block em ::text").getall())
            parts.extend(item.css(".name_block ::text").getall())

        if response is not None:
            parts.extend(response.css(".sklad ::text").getall())
            parts.extend(response.css(".sklad .nal.yes ::text").getall())
            parts.extend(response.css(".sklad .nal.no ::text").getall())
            parts.extend(response.css(".name_block em ::text").getall())
            parts.extend(response.css(".name_block ::text").getall())

        raw_value = " ".join(part.strip() for part in parts if part and part.strip())
        return self.normalize_availability(raw_value)

    def match_articles(self, requested, found_sku_text):
        if not found_sku_text or not requested:
            return False

        req_clean = "".join(c for c in str(requested).lower() if c.isalnum()).lstrip(
            "0"
        )
        if not req_clean:
            return False

        sku_text_clean = re.sub(
            r"(?i)артикул\s*(товара|аналогов)?\s*:\s*", "", str(found_sku_text).lower()
        ).strip()
        tokens = re.split(r"[;,\n\r\s\-]+", sku_text_clean)

        for token in tokens:
            token_clean = "".join(c for c in token if c.isalnum()).lstrip("0")
            if token_clean == req_clean:
                return True

        full_clean = "".join(c for c in sku_text_clean if c.isalnum()).lstrip("0")
        if full_clean == req_clean:
            return True

        return False
