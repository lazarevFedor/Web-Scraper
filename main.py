import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    import scrapy.core.downloader.handlers.http11.HTTP11DownloadHandler
    import scrapy.core.downloader.handlers.http11
    import scrapy.core.downloader.handlers.https
    import scrapy.core.scheduler
    import scrapy.squeues
    import scrapy.spiderloader
    import scrapy.statscollectors
    import scrapy.logformatter
    import scrapy.extensions.logstats
    import scrapy.extensions.corestats
    import scrapy.downloadermiddlewares.robotstxt
    import scrapy.downloadermiddlewares.httpcompression
    import scrapy.downloadermiddlewares.redirect
    import scrapy.downloadermiddlewares.retry
    import scrapy.downloadermiddlewares.cookies
    import scrapy.downloadermiddlewares.useragent
    import scrapy.downloadermiddlewares.defaultheaders
    import scrapy.spidermiddlewares.httperror
    import scrapy.spidermiddlewares.offsite
except ImportError:
    pass

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from twisted.internet import asyncioreactor

asyncioreactor.install()

import scrapy.utils.misc

scrapy.utils.misc.warn_on_generator_with_return_value = lambda *args, **kwargs: None

import pandas as pd
import cache
import pipelines  # noqa: F401
from scrapy.crawler import CrawlerRunner
from scrapy.utils.log import configure_logging
import tempfile  # noqa: F401

from spiders.dct_parts import DctPartsSpider
from spiders.mixtcar import MixtcarSpider
from spiders.wilmart import WilmartSpider


def col2num(col_str):
    if col_str.isdigit():
        return int(col_str) - 1
    else:
        col_str = col_str.upper()
        expn = 0
        col_num = 0
        for char in reversed(col_str):
            col_num += (ord(char) - ord("A") + 1) * (26**expn)
            expn += 1
        return col_num - 1


def load_articles(
    file_path,
    art_col_str="A",
    rrc_col_str="NONE",
    cost_col_str="NONE",
    start_row=2,
):
    if not os.path.exists(file_path):
        print(f"[ERROR] Файл {file_path} not found!")
        return [], pd.DataFrame()

    header_idx = start_row - 2 if start_row > 1 else None

    try:
        df = pd.read_excel(file_path, header=header_idx, dtype=str)
    except Exception as e:
        print(f"[ERROR] Ошибка чтения Excel: {e}")
        return [], pd.DataFrame()

    art_idx = col2num(art_col_str)

    if art_idx >= len(df.columns):
        print(f"[ERROR] Колонка артикулов ({art_col_str}) отсутствует в таблице!")
        return [], pd.DataFrame()

    rename_map = {df.columns[art_idx]: "Артикул"}

    if rrc_col_str and rrc_col_str.upper() != "NONE":
        price_idx = col2num(rrc_col_str)
        if price_idx < len(df.columns):
            rename_map[df.columns[price_idx]] = "РРЦ"

    if cost_col_str and cost_col_str.upper() != "NONE":
        cost_idx = col2num(cost_col_str)
        if cost_idx < len(df.columns):
            rename_map[df.columns[cost_idx]] = "Себестоимость"

    df = df.rename(columns=rename_map)

    if "Артикул" not in df.columns:
        print("[ERROR] Колонка 'Артикул' не смогла быть идентифицирована!")
        return [], pd.DataFrame()

    df["Артикул"] = df["Артикул"].astype(str).str.strip()

    df = df[df["Артикул"].notna()]
    df = df[~df["Артикул"].isin(["nan", "None", "", "<NA>", "NaN"])]

    source_cols = ["Артикул"]
    if "РРЦ" in df.columns:
        source_cols.append("РРЦ")
    if "Себестоимость" in df.columns:
        source_cols.append("Себестоимость")
    df = df[source_cols]

    articles = df["Артикул"].unique().tolist()
    return articles, df


async def main(
    excel_file,
    selected_sites,
    art_col="A",
    rrc_col="NONE",
    cost_col="NONE",
    start_row=2,
):
    cache.init_db()

    print(f"[MAIN] Чтение артикулов: {excel_file}...", flush=True)

    articles_to_parse, df_source = load_articles(
        excel_file, art_col, rrc_col, cost_col, start_row
    )

    if not articles_to_parse:
        print("[MAIN] Список артикулов пуст или произошла ошибка чтения!", flush=True)
        return

    print(f"[TOTAL_ARTICLES]:{len(articles_to_parse)}", flush=True)

    configure_logging({"LOG_LEVEL": "INFO"})
    all_results = []

    runner = CrawlerRunner(
        settings={
            "USER_AGENT": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "ROBOTSTXT_OBEY": False,
            "ITEM_PIPELINES": {"pipelines.MemoryCollectorPipeline": 100},
            "CONCURRENT_REQUESTS": 64,
            "CONCURRENT_REQUESTS_PER_DOMAIN": 16,
            "DOWNLOAD_DELAY": 0.1,
            "RANDOMIZE_DOWNLOAD_DELAY": True,
            "AUTOTHROTTLE_ENABLED": True,
            "AUTOTHROTTLE_START_DELAY": 0.2,
            "AUTOTHROTTLE_MAX_DELAY": 2.0,
            "AUTOTHROTTLE_TARGET_CONCURRENCY": 8.0,
            "COOKIES_ENABLED": False,
            "RETRY_ENABLED": True,
            "RETRY_TIMES": 3,
            "RETRY_HTTP_CODES": [429, 500, 502, 503, 504],
            "DNS_RESOLVER": "scrapy.resolver.CachingThreadedResolver",
            "REACTOR_THREADPOOL_MAXSIZE": 32,
            "LOG_LEVEL": "INFO",
        }
    )

    scrapy_mapping = {
        "dct-parts.ru": DctPartsSpider,
        "mixtcar.ru": MixtcarSpider,
        "wilmart-sale.com": WilmartSpider,
    }

    spiders_to_run = [
        scrapy_mapping[site] for site in selected_sites if site in scrapy_mapping
    ]

    if spiders_to_run:
        print("[MAIN] Запуск асинхронного пула Scrapy...")
        loop = asyncio.get_running_loop()

        deferreds = []
        results_lists = []

        for spider_cls in spiders_to_run:
            spider_name = getattr(spider_cls, "name", spider_cls.__name__)

            spider_articles = []
            cached_data = cache.get_cached_results_bulk(spider_name, articles_to_parse)

            for a in articles_to_parse:
                if a in cached_data:
                    for item in cached_data[a]:
                        all_results.append(
                            {
                                "article": a,
                                "site": spider_name,
                                "price": item["price"],
                                "url": item["url"],
                                "availability": item.get("availability", False),
                            }
                        )
                else:
                    spider_articles.append(a)

            if not spider_articles:
                print(
                    f"[MAIN] Для паука {spider_name} нет новых артикулов — данные добавлены из кэша.",
                    flush=True,
                )
                continue

            results = []
            results_lists.append(results)
            d = runner.crawl(spider_cls, articles=spider_articles, results=results)
            deferreds.append(d)

        if deferreds:
            from twisted.internet.defer import DeferredList

            dl = DeferredList(deferreds)
            await dl.asFuture(loop)

            for lst in results_lists:
                all_results.extend(lst)
            print("[MAIN] Асинхронный пул Scrapy завершен.")
        else:
            print(
                "[MAIN] Нет новых артикулов для Scrapy пауков (все загружены из кэша)."
            )


    results_by_article_site = {}
    for res in all_results:
        art = res.get("article")
        site = res.get("site")
        if not art or not site:
            continue

        price_raw = res.get("price", "")
        price_val = None
        try:
            if price_raw is not None and price_raw != "":
                price_val = float(price_raw)
        except Exception:
            price_val = None

        availability = res.get("availability", False)
        if isinstance(availability, str):
            availability = availability.lower() in {"true", "да", "yes", "в наличии"}
        availability = bool(availability)

        entry = {
            "price": price_val,
            "url": res.get("url", ""),
            "availability": availability,
        }
        results_by_article_site.setdefault(art, {}).setdefault(site, []).append(entry)

    rows = []
    for art in articles_to_parse:
        row = {"Артикул": art}
        for site in selected_sites:
            price_col = f"Цена ({site})"
            url_col = f"Ссылка ({site})"
            chosen_price = ""
            chosen_url = ""
            entries = results_by_article_site.get(art, {}).get(site, [])
            if entries:
                avail_entries = [
                    e
                    for e in entries
                    if e.get("availability") and e.get("price") is not None
                ]
                chosen_entry = None
                if avail_entries:
                    min_price = min(e["price"] for e in avail_entries)
                    for e in avail_entries:
                        if e.get("price") == min_price:
                            chosen_entry = e
                            break
                else:
                    other_entries = [e for e in entries if e.get("price") is not None]
                    if other_entries:
                        min_price = min(e["price"] for e in other_entries)
                        for e in other_entries:
                            if e.get("price") == min_price:
                                chosen_entry = e
                                break

                if chosen_entry:
                    chosen_price = chosen_entry.get("price", "")
                    chosen_url = chosen_entry.get("url", "")

            row[price_col] = chosen_price
            row[url_col] = chosen_url
        rows.append(row)

    if rows:
        df_results = pd.DataFrame(rows)

        final_df = pd.merge(df_source, df_results, on="Артикул", how="left")
        final_df = final_df.loc[:, ~final_df.columns.str.contains("^Unnamed")]

        base_cols = [c for c in ["Артикул", "РРЦ", "Себестоимость"] if c in final_df.columns]
        price_cols = [f"Цена ({site})" for site in selected_sites if f"Цена ({site})" in final_df.columns]
        url_cols = [f"Ссылка ({site})" for site in selected_sites if f"Ссылка ({site})" in final_df.columns]
        ordered_cols = base_cols + price_cols + url_cols
        extra_cols = [c for c in final_df.columns if c not in ordered_cols]
        final_df = final_df[ordered_cols + extra_cols]

        input_path = Path(excel_file)
        target_dir = input_path.parent

        date_prefix = datetime.now().strftime("%Y_%m_%d_%H_%M")
        out_file = target_dir / f"{date_prefix}_parsed_prices.xlsx"

        final_df.to_excel(out_file, index=False)
        print(
            f"\n[MAIN] Все задачи выполнены! Результаты сохранены в {out_file}",
            flush=True,
        )
    else:
        print("[MAIN] Результаты пусты, итоговый файл не создан", flush=True)
