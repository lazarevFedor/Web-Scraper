import scrapy
import re


class WilmartSpider(scrapy.Spider):
    name = "wilmart"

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
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                meta={"requested_article": self.article_map.get(url, "Unknown")},
                dont_filter=True
            )

    def parse(self, response):
        requested_article = response.meta.get("requested_article") or "Unknown"

        if requested_article == "Unknown":
            match = re.search(r'[?&]q=([^&]+)', response.url)
            if match:
                requested_article = match.group(1)

        # НАДЕЖНОЕ ОПРЕДЕЛЕНИЕ СТРАНИЦЫ:
        # Если в URL нет слова /search/ или на странице есть блоки цен из карточки — это товар
        is_product_page = (
                '/search/' not in response.url or
                response.css('.prices_block').get() or
                response.css('.wrap_buy').get() or
                response.css('div[data-tabs="accordion-wrapper"]').get()
        )

        if is_product_page:
            yield from self.parse_product(response)
            return

        # Сценарий 2: Мы точно на странице поиска
        # Используем точный селектор из вашей структуры
        product_links = response.css('.search_list .item .name a::attr(href)').getall()
        product_links = list(set(product_links))

        if product_links:
            for link in product_links:
                yield response.follow(
                    url=link,
                    callback=self.parse_product,
                    meta={"requested_article": requested_article},
                    dont_filter=True
                )
        else:
            # Если на странице поиска ничего нет — жестко пишем "Не найдено" и не гуляем по сайту
            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": "Не найдено",
            }

    def parse_product(self, response):
        """Обработка карточки товара wilmart-sale.com"""
        requested_article = response.meta.get("requested_article")

        # 1. Собираем ВСЕ возможные артикулы из таблицы характеристик
        found_skus = []
        rows = response.css('div[data-tabs="accordion-wrapper"] table tr')
        if not rows:
            rows = response.xpath('//table//tr')

        for row in rows:
            prop_name = row.xpath('./td[1]//text()').get(default="").strip().lower()
            prop_value = row.xpath('./td[2]//text()').get(default="").strip()

            if "артикул" in prop_name and prop_value:
                found_skus.append(prop_value)

        # 2. Проверяем, совпал ли хоть один из найденных артикулов (включая аналоги)
        is_match = any(self.match_articles(requested_article, sku) for sku in found_skus)

        if is_match:
            final_price = "Не найдено"

            # 3. Достаем цену по приоритетам верстки
            meta_price = response.css('meta[itemprop="price"]::attr(content)').get()
            price_value_text = response.css('.price_value::text').get()

            if meta_price:
                try:
                    final_price = float(meta_price)
                except ValueError:
                    final_price = meta_price
            elif price_value_text:
                # Сценарий для матрицы цен из нового скриншота (.price_value)
                price_raw = "".join(response.css('.price_value ::text').getall()).strip()
                clean_price_str = re.sub(r'\s+', '', price_raw)
                price_match = re.search(r'[\d.,]+', clean_price_str)
                if price_match:
                    try:
                        final_price = float(price_match.group(0).replace(",", "."))
                    except ValueError:
                        final_price = price_raw
            else:
                # Резервный текстовый сбор по всем блокам цен
                price_raw = "".join(response.css('.wrap_price .price *::text, .prices_block *::text').getall()).strip()
                if price_raw:
                    clean_price_str = re.sub(r'\s+', '', price_raw)
                    price_match = re.search(r'[\d.,]+', clean_price_str)
                    if price_match:
                        try:
                            final_price = float(price_match.group(0).replace(",", "."))
                        except ValueError:
                            final_price = price_raw

            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": final_price,
            }
        else:
            yield {
                "article": requested_article,
                "site": "wilmart-sale.com",
                "price": "Не найдено",
            }

    def match_articles(self, requested, found_sku_text):
        if not found_sku_text or not requested:
            return False

        req_clean = "".join(c for c in str(requested).lower() if c.isalnum()).lstrip('0')
        if not req_clean:
            return False

        sku_text_clean = re.sub(r'(?i)артикул\s*(товара|аналогов)?\s*:\s*', '', str(found_sku_text).lower()).strip()
        tokens = re.split(r'[;,\n\r\s\-]+', sku_text_clean)

        for token in tokens:
            token_clean = "".join(c for c in token if c.isalnum()).lstrip('0')
            if token_clean == req_clean:
                return True

        full_clean = "".join(c for c in sku_text_clean if c.isalnum()).lstrip('0')
        if full_clean == req_clean:
            return True

        return False
