import asyncio
import os

from twisted.internet import asyncioreactor

asyncioreactor.install()

import pandas as pd
from scrapy.crawler import CrawlerRunner
from scrapy.utils.log import configure_logging

from spiders.dct_parts import DctPartsSpider
from spiders.mixtcar import MixtcarSpider
from spiders.wilmart import WilmartSpider
from spiders.gkunservice import GkunserviceSpider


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

    if not articles_to_parse:
        return

    configure_logging({"LOG_LEVEL": "INFO"})

    all_results = []

    runner = CrawlerRunner(settings={
        "USER_AGENT": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "ROBOTSTXT_OBEY": False,
        "ITEM_PIPELINES": {"pipelines.MemoryCollectorPipeline": 100},
        "CONCURRENT_REQUESTS": 8,
        "DOWNLOAD_DELAY": 0.3,
    })

    print("[MAIN] Запуск асинхронного паука Scrapy...")

    loop = asyncio.get_running_loop()

    spiders_to_run = [DctPartsSpider, MixtcarSpider, WilmartSpider, GkunserviceSpider]

    deferreds = []
    results_lists = []
    for spider_cls in spiders_to_run:
        results = []
        results_lists.append(results)
        d = runner.crawl(spider_cls, articles=articles_to_parse, results=results)
        deferreds.append(d)

    futures = [d.asFuture(loop) for d in deferreds]
    await asyncio.gather(*futures)
    for lst in results_lists:
        all_results.extend(lst)
    print("[MAIN] Асинхронный пул задач завершен.")

    print("\n" + "=" * 40)
    print("ФИНАЛЬНЫЙ ОТЧЕТ ПАРСИНГА:")
    print("=" * 40)
    for res in all_results:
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
