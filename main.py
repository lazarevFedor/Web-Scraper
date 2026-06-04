import os
import asyncio

from twisted.internet import asyncioreactor

asyncioreactor.install()

import pandas as pd
import scrapy
from scrapy.crawler import CrawlerRunner
from scrapy.utils.log import configure_logging

PARSING_RESULTS = []


class MemoryCollectorPipeline:
    def process_item(self, item, spider=None):
        PARSING_RESULTS.append(item)
        return item

class DctPartsSpider(scrapy.Spider):
    name = "dct_parts"

    def __init__(self, articles=None, *args, **kwargs):
        super(DctPartsSpider, self).__init__(*args, **kwargs)
        self.articles = articles or []
        print(f"[SPIDER] __init__ called with articles: {self.articles}", flush=True)

        self.start_urls = []
        self.article_map = {}
        search_url_template = "https://dct-parts.ru/?s={}&post_type=product"
        for article in self.articles:
            url = search_url_template.format(article)
            self.start_urls.append(url)
            self.article_map[url] = article
            print(f"[SPIDER] Добавлена URL: {url}", flush=True)

    def make_requests_from_url(self, url):
        article = self.article_map.get(url, "Unknown")
        return scrapy.Request(
            url=url,
            callback=self.parse,
            meta={"requested_article": article},
            dont_filter=True
        )

    def parse(self, response):
        requested_article = response.meta.get("requested_article")

        if not requested_article:
            url = response.url

            import re
            match = re.search(r'[?&]s=([^&]+)', url)
            if match:
                requested_article = match.group(1)
            else:
                match = re.search(r'-(\d+)(?:/|$)', url)
                if match:
                    requested_article = match.group(1)
                else:
                    requested_article = "Unknown"

        print(f"[SPIDER] Получен ответ для артикула {requested_article} (Статус: {response.status})", flush=True)

        found_price = None

        rows = response.css("tr.wcpt-row")

        if len(rows) == 0:
            print(f"[SPIDER] Таблица wcpt-row не найдена, парсим цену по структуре карточки товара", flush=True)

            found_price = response.css(".entry-summary p.price span.woocommerce-Price-amount bdi::text").get()

            if not found_price:
                found_price = response.css("p.price bdi::text").get()

            if found_price:
                print(f"[SPIDER] Найдена сырая цена в карточке товара: {found_price!r}", flush=True)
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
                        found_price = row.css("[data-wcpt-price]::attr(data-wcpt-price)").get() or row.attrib.get(
                            "data-wcpt-price")

                        if not found_price:
                            found_price = row.css("td.wcpt-column-price::text, .wcpt-price::text").get()

                        if found_price:
                            print(f"[SPIDER] Найдена цена в таблице результатов: {found_price!r}", flush=True)
                            break

        final_price = "Не найдено"
        if found_price:
            try:
                clean_price = "".join(c for c in str(found_price) if c.isdigit() or c in ".,")
                clean_price = clean_price.replace(",", ".")

                if clean_price:
                    final_price = float(clean_price)
            except ValueError:
                final_price = found_price

        yield {
            "article": requested_article,
            "site": "dct-parts.ru",
            "price": final_price,
        }


def load_articles(file_path):
    if not os.path.exists(file_path):
        print(f"[ERROR] Файл {file_path} not found!")
        return []
    df = pd.read_excel(file_path)
    return df["Артикул"].dropna().astype(str).tolist()


async def main():
    EXCEL_FILE = "Product_price_list.xlsx"

    print("[MAIN] Чтение артикулов...")
    articles_to_parse = load_articles(EXCEL_FILE)
    print(f"[MAIN] Будет обработано: {articles_to_parse}")

    if not articles_to_parse:
        return

    configure_logging({"LOG_LEVEL": "INFO"})

    runner = CrawlerRunner(settings={
        "USER_AGENT": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "ROBOTSTXT_OBEY": False,
        "ITEM_PIPELINES": {"__main__.MemoryCollectorPipeline": 100},
        "CONCURRENT_REQUESTS": 2,
        "DOWNLOAD_DELAY": 1.0,
    })

    print("[MAIN] Запуск асинхронного паука Scrapy...")

    loop = asyncio.get_event_loop()

    deferred = runner.crawl(DctPartsSpider, articles=articles_to_parse)

    future = loop.create_future()

    def on_success(result):
        future.set_result(result)

    def on_error(failure):
        future.set_exception(failure.value)

    deferred.addCallbacks(on_success, on_error)

    await future
    print("[MAIN] Асинхронный пул задач завершен.")

    print("\n" + "=" * 40)
    print("ФИНАЛЬНЫЙ ОТЧЕТ ПАРСИНГА:")
    print("=" * 40)
    for res in PARSING_RESULTS:
        if isinstance(res['price'], (int, float)):
            print(f"Артикул: {res['article']:<15} | Цена: {res['price']:,} руб.".replace(",", " "))
        else:
            print(f"Артикул: {res['article']:<15} | Цена: {res['price']} руб.")
    print("=" * 40)


if __name__ == "__main__":
    from twisted.internet import reactor

    future = asyncio.ensure_future(main())


    def stop_reactor(result):
        reactor.stop()


    future.add_done_callback(stop_reactor)

    reactor.run()