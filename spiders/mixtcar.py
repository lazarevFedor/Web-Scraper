import scrapy
import re


class MixtcarSpider(scrapy.Spider):
    name = "mixtcar"

    # Оптимальные настройки для стабильной и быстрой работы
    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 4,  # Скорость парсинга в 4 потока
        "DOWNLOAD_DELAY": 0.3,  # Небольшая маскировочная пауза
        "RANDOMIZE_DOWNLOAD_DELAY": True,
        "AUTOTHROTTLE_ENABLED": True,  # Автоматический контроль нагрузки
        "AUTOTHROTTLE_START_DELAY": 0.5,
        "AUTOTHROTTLE_MAX_DELAY": 5.0,
        "RETRY_TIMES": 4,  # Повтор запроса при сбоях сервера
        "RETRY_HTTP_CODES": [429, 500, 502, 503, 504],
        "COOKIES_ENABLED": True,
    }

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

        # Восстановление артикула, если meta-данные потерялись при редиректах
        if not requested_article:
            urls_to_check = [response.url, response.request.url]
            if "redirect_urls" in response.meta:
                urls_to_check.extend(response.meta["redirect_urls"])

            for url in urls_to_check:
                if "#art=" in url:
                    requested_article = url.split("#art=")[-1]
                    break

        if not requested_article:
            requested_article = next((a for a in self.articles if str(a) in response.url), "Unknown")

        # 1. Если сайт при поиске сразу перекинул в одиночную карточку товара
        if response.css(".card-b__price").get() or response.css(".card-b__article").get():
            yield from self.parse_product_page(response, requested_article)
            return

        # 2. Сбор данных из сетки/плитки результатов поиска (div-блоки)
        valid_matches = []

        # Находим все карточки товаров в выдаче
        items = response.css(".pruduct_grid_item")

        for item in items:
            # Извлекаем текст с артикулом и брендом (например: "Артикул: 000000001700 Бренд: EP")
            about_text = "".join(item.css(".desc__about ::text").getall()).strip()
            # Извлекаем сырую строку цены (например: "44 \t\t\t ₽")
            price_raw = "".join(item.css(".price__count ::text").getall()).strip()

            if not about_text or not price_raw:
                continue

            # Проверяем, соответствует ли артикул в блоке искомому
            if self.match_articles(requested_article, about_text):
                # Очищаем цену от пробельных символов и знака рубля
                clean_price_str = re.sub(r"\s+", "", price_raw)
                price_match = re.search(r"[\d.,]+", clean_price_str)

                if price_match:
                    try:
                        num_str = price_match.group(0).replace(",", ".")
                        final_price = float(num_str)
                        if final_price > 0:
                            # Собираем ссылку на конкретный товар
                            link = item.css(".desc__title a::attr(href)").get() or item.css(
                                ".pruduct_grid_item_image_link::attr(href)").get()
                            item_url = response.urljoin(link) if link else response.url
                            valid_matches.append((final_price, item_url))
                    except ValueError:
                        pass

        # 3. Выбор лучшего предложения и отправка в pipeline
        if valid_matches:
            # Сортируем по цене и берем минимальную (самую выгодную)
            best_price, best_url = min(valid_matches, key=lambda x: x[0])
            yield {
                "article": requested_article,
                "site": "mixtcar.ru",
                "price": best_price,
                "url": best_url,
            }
        else:
            # Если ничего не подошло по match_articles или пустая выдача
            yield {
                "article": requested_article,
                "site": "mixtcar.ru",
                "price": "",
            }

    def parse_product_page(self, response, requested_article):
        """ Метод-fallback на случай прямого перехода внутрь карточки """
        found_sku = "".join(response.css(".card-b__article ::text").getall()).strip()
        price_raw = "".join(response.css(".card-b__price ::text").getall()).strip()

        final_price = ""
        if price_raw and found_sku and self.match_articles(requested_article, found_sku):
            clean_price_str = re.sub(r"\s+", "", price_raw)
            price_match = re.search(r"[\d.,]+", clean_price_str)
            if price_match:
                try:
                    final_price = float(price_match.group(0).replace(",", "."))
                except ValueError:
                    final_price = price_raw

        yield {
            "article": requested_article,
            "site": "mixtcar.ru",
            "price": final_price,
            "url": response.url,
        }

    def match_articles(self, requested, found_sku_text):
        if not found_sku_text or not requested:
            return False

        req_clean = "".join(c for c in str(requested).lower() if c.isalnum()).lstrip("0")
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
