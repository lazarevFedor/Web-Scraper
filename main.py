import asyncio
import os

from twisted.internet import asyncioreactor

asyncioreactor.install()

import pandas as pd
import cache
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
    try:
        df = pd.read_excel(file_path, dtype={"Артикул": str})
    except Exception:
        df = pd.read_excel(file_path, converters={"Артикул": lambda x: str(x).strip() if not pd.isna(x) else None})

    if "Артикул" not in df.columns:
        print(f"[ERROR] Колонка 'Артикул' не найдена в {file_path}!")
        return []

    return df["Артикул"].dropna().astype(str).str.strip().tolist()


async def main():
    EXCEL_FILE = "Product_price_list.xlsx"

    cache.init_db()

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
        spider_name = getattr(spider_cls, "name", spider_cls.__name__)
        spider_articles = [a for a in articles_to_parse if not cache.is_processed(spider_name, a)]
        if not spider_articles:
            print(f"[MAIN] Для паука {spider_name} нет новых артикулов — пропускаем.", flush=True)
            continue
        results = []
        results_lists.append(results)
        d = runner.crawl(spider_cls, articles=spider_articles, results=results)
        deferreds.append(d)

    futures = [d.asFuture(loop) for d in deferreds]
    await asyncio.gather(*futures)
    for lst in results_lists:
        all_results.extend(lst)
    print("[MAIN] Асинхронный пул задач завершен.")

    rows = []
    for res in all_results:
        rows.append({
            "Артикул": res.get("article"),
            "Сайт": res.get("site"),
            "Цена": res.get("price"),
            "Ссылка на товар": res.get("url", ""),
        })

    if rows:
        df_out = pd.DataFrame(rows)
        out_file = "results.xlsx"
        df_out.to_excel(out_file, index=False)
        print(f"[MAIN] Результаты сохранены в {out_file}", flush=True)
    else:
        print("[MAIN] Результаты пусты, файл не создан", flush=True)


if __name__ == "__main__":
    from twisted.internet import reactor

    future = asyncio.ensure_future(main())

    def stop_reactor(result):
        reactor.stop()

    future.add_done_callback(stop_reactor)

    reactor.run()
