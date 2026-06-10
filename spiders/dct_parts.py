import scrapy


class DctPartsSpider(scrapy.Spider):
    name = "dct_parts"
    allowed_domains = ["dct-parts.ru"]

    def __init__(self, articles=None, results=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.articles = articles if articles is not None else []
        self.results = results if results is not None else []

        print(f"[SPIDER] __init__ called with articles: {self.articles}", flush=True)

        self.start_urls = []
        self.article_map = {}
        search_url_template = "https://dct-parts.ru/?s={}&post_type=product"

        for article in self.articles:
            url = search_url_template.format(article)
            self.start_urls.append(url)
            self.article_map[url] = article
            print(f"[SPIDER] Добавлена URL: {url}", flush=True)

    def start_requests(self):
        for url in self.start_urls:
            orig = self.article_map.get(url, "Unknown")
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                meta={"requested_article": orig, "original_article": orig},
                dont_filter=True,
            )

    def _requested_article_from_response(self, response):
        # Сначала из requested_article, затем из original_article
        return response.meta.get("requested_article") or response.meta.get("original_article", "Unknown")

    @staticmethod
    def _normalize_price(found_price):
        final_price = "Не найдено"

        if found_price:
            try:
                clean_price = "".join(
                    c for c in str(found_price) if c.isdigit() or c in ".,"
                )
                clean_price = clean_price.replace(",", ".")

                if clean_price:
                    final_price = float(clean_price)
            except ValueError:
                final_price = found_price

        return final_price

    def parse(self, response):
        # Берём артикул из meta, затем из original_article, иначе пытаемся найти артикул в URL
        requested_article = (
            response.meta.get("requested_article")
            or response.meta.get("original_article")
            or next((a for a in self.articles if str(a) in response.url), "Unknown")
        )

        print(
            f"[SPIDER] Получен ответ для артикула {requested_article} "
            f"(Статус: {response.status})",
            flush=True,
        )

        found_price = None
        rows = response.css("tr.wcpt-row")

        if len(rows) == 0:
            print(
                "[SPIDER] Таблица wcpt-row не найдена, парсим цену по структуре "
                "карточки товара",
                flush=True,
            )

            found_price = response.css(
                ".entry-summary p.price span.woocommerce-Price-amount bdi::text"
            ).get()

            if not found_price:
                found_price = response.css("p.price bdi::text").get()

            if found_price:
                print(
                    f"[SPIDER] Найдена сырая цена в карточке товара: {found_price!r}",
                    flush=True,
                )
        else:
            print(f"[SPIDER] Найдено строк в таблице: {len(rows)}", flush=True)

            for row in rows:
                sku = row.css("span.wcpt-sku::attr(data-wcpt-sku)").get()
                if not sku:
                    sku = row.css("span.wcpt-sku::text").get()

                if sku:
                    clean_sku = "".join(filter(str.isdigit, str(sku)))
                    clean_req = "".join(filter(str.isdigit, str(requested_article)))

                    if clean_req in clean_sku:
                        found_price = (
                            row.css("[data-wcpt-price]::attr(data-wcpt-price)").get()
                            or row.attrib.get("data-wcpt-price")
                        )

                        if not found_price:
                            found_price = row.css(
                                "td.wcpt-column-price::text, .wcpt-price::text"
                            ).get()

                        if found_price:
                            print(
                                f"[SPIDER] Найдена цена в таблице результатов: "
                                f"{found_price!r}",
                                flush=True,
                            )
                            break

        yield {
            "article": requested_article,
            "site": "dct-parts.ru",
            "price": self._normalize_price(found_price),
            "url": response.url,
        }
