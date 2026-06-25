import scrapy
import re


class MixtcarSpider(scrapy.Spider):
    name = "mixtcar"

    def __init__(self, articles=None, results=None, results_sink=None, *args, **kwargs):
        super(MixtcarSpider, self).__init__(*args, **kwargs)
        self.articles = articles or []

        if results is not None:
            self.results = results
        elif results_sink is not None:
            self.results = results_sink
        else:
            self.results = []

        self.start_urls = []
        self.article_map = {}

        search_url_template = "https://www.mixtcar.ru/search/?q={}&brand=&s="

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
        requested_article = response.meta.get("requested_article") or response.meta.get("original_article")

        # 2. Если meta потерялась, достаем артикул из хэш-тега #art= в URL
        if not requested_article:
            # Собираем все возможные URL: финальный, текущего запроса и всю историю редиректов
            urls_to_check = [response.url, response.request.url]
            if "redirect_urls" in response.meta:
                urls_to_check.extend(response.meta["redirect_urls"])

            # Ищем, в каком из URL сохранился наш маркер #art=
            for url in urls_to_check:
                if "#art=" in url:
                    # Разделяем строку по '#art=' и берем последний элемент (сам артикул)
                    requested_article = url.split("#art=")[-1]
                    break

        # 3. Последний рубеж (fallback): если хэша нигде нет, ищем подстроку артикула в URL карточки
        if not requested_article:
            requested_article = next((a for a in self.articles if str(a) in response.url), "Unknown")

        if (
            response.css(".card-b__price").get()
            or response.css(".card-b__article").get()
        ):
            yield from self.parse_product(response)
            return

        product_links = response.css(
            ".list_item--desc .desc__title a::attr(href)"
        ).getall()

        if not product_links:
            product_links = response.css(".desc__title a::attr(href)").getall()

        if product_links:
            for link in product_links:
                yield response.follow(
                    url=link,
                    callback=self.parse_product,
                    meta={
                        "requested_article": requested_article,
                        "original_article": response.meta.get(
                            "original_article", requested_article
                        ),
                    },
                    dont_filter=True,
                )
        else:
            yield {
                "article": requested_article,
                "site": "mixtcar.ru",
                "price": "",
            }

    def parse_product(self, response):
        requested_article = (
            response.meta.get("requested_article")
            or response.meta.get("original_article")
            or next((a for a in self.articles if str(a) in response.url), "Unknown")
        )

        found_sku = "".join(response.css(".card-b__article ::text").getall()).strip()

        if found_sku and self.match_articles(requested_article, found_sku):
            price_raw = "".join(response.css(".card-b__price ::text").getall()).strip()

            final_price = ""
            if price_raw:
                clean_price_str = re.sub(r"\s+", "", price_raw)

                price_match = re.search(r"[\d.,]+", clean_price_str)

                if price_match:
                    try:
                        num_str = price_match.group(0).replace(",", ".")
                        final_price = float(num_str)
                    except ValueError:
                        final_price = price_raw
                else:
                    final_price = price_raw

            yield {
                "article": requested_article,
                "site": "mixtcar.ru",
                "price": final_price,
                "url": response.url,
            }
        else:
            yield {
                "article": requested_article,
                "site": "mixtcar.ru",
                "price": "",
            }

    def match_articles(self, requested, found_sku_text):
        if not found_sku_text or not requested:
            return False

        req_clean = "".join(c for c in str(requested).lower() if c.isalnum()).lstrip(
            "0"
        )
        if not req_clean:
            return False

        sku_text_clean = re.sub(
            r"(?i)артикул\s*(товара)?\s*:\s*",
            "",
            str(found_sku_text).lower(),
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
