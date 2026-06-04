import asyncio
import os

from twisted.internet import asyncioreactor

asyncioreactor.install()

import pandas as pd
from scrapy.crawler import CrawlerRunner
from scrapy.utils.log import configure_logging

from spiders.dct_parts import DctPartsSpider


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

    parsing_results = []

    runner = CrawlerRunner(settings={
        "USER_AGENT": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "ROBOTSTXT_OBEY": False,
        "ITEM_PIPELINES": {"pipelines.MemoryCollectorPipeline": 100},
        "CONCURRENT_REQUESTS": 2,
        "DOWNLOAD_DELAY": 1.0,
    })

    print("[MAIN] Запуск асинхронного паука Scrapy...")

    loop = asyncio.get_running_loop()
    crawl_deferred = runner.crawl(
        DctPartsSpider,
        articles=articles_to_parse,
        results=parsing_results,
    )
    await crawl_deferred.asFuture(loop)
    print("[MAIN] Асинхронный пул задач завершен.")

    print("\n" + "=" * 40)
    print("ФИНАЛЬНЫЙ ОТЧЕТ ПАРСИНГА:")
    print("=" * 40)
    for res in parsing_results:
        price = res["price"]
        if isinstance(price, (int, float)):
            price_str = f"{price:,}".replace(",", " ")
        else:
            price_str = str(price)
        print(f"Артикул: {res['article']:<15} | Цена: {price_str} руб.")
    print("=" * 40)


if __name__ == "__main__":
    from twisted.internet import reactor

    future = asyncio.ensure_future(main())

    def stop_reactor(result):
        reactor.stop()

    future.add_done_callback(stop_reactor)

    reactor.run()
