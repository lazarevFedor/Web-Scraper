import scrapy
import re


class GkunserviceSpider(scrapy.Spider):
    name = "gkunservice"

    def __init__(self, articles=None, results=None, results_sink=None, *args, **kwargs):
        super(GkunserviceSpider, self).__init__(*args, **kwargs)
        self.articles = articles or []

        if results is not None:
            self.results = results
        elif results_sink is not None:
            self.results = results_sink
        else:
            self.results = []

        self.start_urls = []
        self.article_map = {}

        search_url_template = "https://gkunservice.ru/magazin/search?search_text={}"

        for article in self.articles:
            url = search_url_template.format(article)
            self.start_urls.append(url)
            self.article_map[url] = article

    def start_requests(self):
        for url in self.start_urls:
            orig = self.article_map.get(url, "Unknown")
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                meta={"requested_article": orig, "original_article": orig},
                dont_filter=True
            )

    def parse(self, response):
        # Берём артикул из meta, затем из original_article, иначе пытаемся найти артикул в URL
        requested_article = (
            response.meta.get("requested_article")
            or response.meta.get("original_article")
            or next((a for a in self.articles if str(a) in response.url), "Unknown")
        )

        items = response.css('.product-item__inner')

        for item in items:
            article_raw = " ".join(item.css('.product-article *::text, .product-article::text').getall())

            if self.match_articles(requested_article, article_raw):
                price_raw = "".join(item.css('.price-current strong::text').getall()).strip()

                if not price_raw:
                    price_raw = "".join(item.css('.price-current *::text').getall()).strip()

                # ПРОВЕРКА: Если цена «по запросу», сразу пишем "Не найдено"
                if "запрос" in price_raw.lower():
                    final_price = "Не найдено"
                else:
                    # Очищаем строку от пробелов и переносов
                    clean_price_str = re.sub(r'\s+', '', price_raw.replace('\xa0', ''))
                    price_match = re.search(r'[\d.,]+', clean_price_str)

                    final_price = "Не найдено"
                    if price_match:
                        try:
                            final_price = float(price_match.group(0).replace(",", "."))
                        except ValueError:
                            final_price = "Не найдено"  # Защита на случай некорректного формата данных

                yield {
                    "article": response.meta.get("requested_article") or response.meta.get("original_article", requested_article),
                    "site": "gkunservice.ru",
                    "price": final_price,
                    "url": response.url,
                }
                return

        yield {
            "article": requested_article,
            "site": "gkunservice.ru",
            "price": "Не найдено",
            "url": response.url,
        }

    def match_articles(self, requested, found_text):
        if not found_text or not requested:
            return False

        req_clean = "".join(c for c in str(requested).lower() if c.isalnum()).lstrip('0')
        if not req_clean:
            return False

        found_clean = re.sub(r'(?i)артикул\s*:\s*', '', str(found_text).lower()).strip()
        tokens = re.split(r'[;,\n\r\s\-\"]+', found_clean)

        for token in tokens:
            token_clean = "".join(c for c in token if c.isalnum()).lstrip('0')
            if token_clean == req_clean:
                return True

        full_clean = "".join(c for c in found_clean if c.isalnum()).lstrip('0')
        if full_clean == req_clean:
            return True

        return False
