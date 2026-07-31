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
        return response.meta.get("requested_article") or response.meta.get(
            "original_article", "Unknown"
        )

    @staticmethod
    def _normalize_price(found_price):
        final_price = ""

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

    @staticmethod
    def _normalize_availability(found_value):
        if found_value is None:
            return False

        value = str(found_value).strip()
        if not value:
            return False

        lowered = value.lower()
        if lowered in {"yes", "1", "true", "да", "в наличии"}:
            return True
        if lowered in {"no", "0", "false", "нет", "нет в наличии"}:
            return False

        try:
            num = int("".join(c for c in value if c.isdigit()))
            return num > 0
        except (ValueError, TypeError):
            pass

        return False

    def _extract_row_availability(self, row):
        raw_value = row.attrib.get("data-wcpt-stock")
        if raw_value is None:
            raw_value = row.css("::attr(data-wcpt-stock)").get()

        if raw_value is None or str(raw_value).strip() == "":
            return row.css("[data-wcpt-stock]").get() is not None

        return self._normalize_availability(raw_value)

    def _extract_product_availability(self, response):
        raw_value = "".join(response.css("p.stock.in-stock ::text").getall()).strip()
        if not raw_value:
            raw_value = response.css("p.stock.in-stock::text").get(default="").strip()

        if raw_value:
            return self._normalize_availability(raw_value)

        if response.css("p.stock.out-of-stock").get():
            return False

        return False

    def parse(self, response):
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
        availability = False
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

            availability = self._extract_product_availability(response)
        else:
            print(f"[SPIDER] Найдено строк в таблице: {len(rows)}", flush=True)

            matches = []

            for row in rows:
                sku = row.css("span.wcpt-sku::attr(data-wcpt-sku)").get()
                if not sku:
                    sku = row.css("span.wcpt-sku::text").get()

                if sku:
                    clean_sku = "".join(filter(str.isdigit, str(sku)))
                    clean_req = "".join(filter(str.isdigit, str(requested_article)))

                    if clean_req in clean_sku:
                        raw_price = row.css(
                            "[data-wcpt-price]::attr(data-wcpt-price)"
                        ).get() or row.attrib.get("data-wcpt-price")

                        if not raw_price:
                            raw_price = row.css(
                                "td.wcpt-column-price::text, .wcpt-price::text"
                            ).get()

                        normalized_price = self._normalize_price(raw_price)
                        if normalized_price != "":
                            row_availability = self._extract_row_availability(row)
                            matches.append(
                                {
                                    "price": normalized_price,
                                    "availability": row_availability,
                                }
                            )
                            print(
                                f"[SPIDER] Найдена цена в таблице результатов: "
                                f"{raw_price!r}, availability={row_availability}",
                                flush=True,
                            )

            numeric_matches = [
                m
                for m in matches
                if isinstance(m.get("price"), (int, float))
            ]
            available_numeric = [m for m in numeric_matches if m.get("availability")]

            if available_numeric:
                best_match = min(available_numeric, key=lambda m: float(m["price"]))
                found_price = best_match["price"]
                availability = True
            elif numeric_matches:
                best_match = min(numeric_matches, key=lambda m: float(m["price"]))
                found_price = best_match["price"]
                availability = bool(best_match.get("availability"))

        yield {
            "article": requested_article,
            "site": "dct-parts.ru",
            "price": self._normalize_price(found_price),
            "url": response.url if self._normalize_price(found_price) != "" else "",
            "availability": availability,
        }
