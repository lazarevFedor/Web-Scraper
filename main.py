import asyncio
import os
import re
import random
import sys
import socket
import subprocess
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
from playwright.async_api import async_playwright
import tempfile  # noqa: F401

from spiders.dct_parts import DctPartsSpider
from spiders.mixtcar import MixtcarSpider
from spiders.wilmart import WilmartSpider


def is_chrome_port_open(port=9222):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


async def ensure_chrome_debugging():
    if is_chrome_port_open(9222):
        print("[CHROME] Порт отладки 9222 уже открыт. Подключаемся...", flush=True)
        return True

    print(
        "[CHROME] Порт 9222 закрыт. Пытаемся автоматически запустить Chrome...",
        flush=True,
    )

    paths = []
    if sys.platform == "win32":
        paths = [
            Path(os.environ.get("ProgramFiles", "C:\\Program Files"))
            / "Google\\Chrome\\Application\\chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"))
            / "Google\\Chrome\\Application\\chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google\\Chrome\\Application\\chrome.exe",
        ]
    elif sys.platform == "darwin":
        paths = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    else:
        paths = [Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium-browser")]

    chrome_path = None
    for p in paths:
        if p.exists():
            chrome_path = str(p)
            break

    if not chrome_path:
        print(
            "[ERROR] Не удалось автоматически найти Google Chrome в системе!",
            flush=True,
        )
        return False

    args = [
        chrome_path,
        "--remote-debugging-port=9222",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={os.path.join(tempfile.gettempdir(), 'chrome_dev_profile')}",
    ]
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"[CHROME] Успешно запущен: {chrome_path}", flush=True)
        await asyncio.sleep(2)
        return True
    except Exception as e:
        print(f"[ERROR] Ошибка при автоматическом запуске Chrome: {e}", flush=True)
        return False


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


def load_articles(file_path, art_col_str="A", price_col_str="NONE", start_row=2):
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

    if price_col_str and price_col_str.upper() != "NONE":
        price_idx = col2num(price_col_str)
        if price_idx < len(df.columns):
            rename_map[df.columns[price_idx]] = "Цена"

    df = df.rename(columns=rename_map)

    if "Артикул" not in df.columns:
        print("[ERROR] Колонка 'Артикул' не смогла быть идентифицирована!")
        return [], pd.DataFrame()

    df["Артикул"] = df["Артикул"].astype(str).str.strip()

    df = df[df["Артикул"].notna()]
    df = df[~df["Артикул"].isin(["nan", "None", "", "<NA>", "NaN"])]

    articles = df["Артикул"].unique().tolist()
    return articles, df


def clean_forkshop_price(text):
    if not text:
        return None
    clean_text = (
        text.replace(" ", "").replace("\xa0", "").replace("р.", "").replace("руб", "")
    )
    matches = re.findall(r"\d+(?:[.,]\d+)?", clean_text)
    if matches:
        try:
            return float(matches[-1].replace(",", "."))
        except ValueError:
            return matches[-1]
    return None


async def handle_robot_page(page):
    await page.bring_to_front()
    html_content = await page.content()

    if "нам кажется, что вы робот" in html_content or "captcha" in page.url:
        print("\n[FORKSHOP] Обнаружена заглушка защиты от роботов!", flush=True)
        continue_button = (
            page.locator("button, input[type='submit'], .btn")
            .filter(has_text="Продолжить")
            .first
        )
        if await continue_button.count() > 0:
            await asyncio.sleep(random.uniform(1.5, 2.5))
            await continue_button.click()
            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(2)

        if "нам кажется, что вы робот" in await page.content() or "captcha" in page.url:
            print(
                "Пожалуйста, решите капчу вручную в открывшемся браузере Chrome.",
                flush=True,
            )
            while (
                "нам кажется, что вы робот" in await page.content()
                or "captcha" in page.url
            ):
                await asyncio.sleep(2)
            print("[FORKSHOP] Заглушка пройдена!", flush=True)


async def run_forkshop_playwright(articles_to_parse):
    spider_name = "forkshop"

    forkshop_articles = []
    results = []

    cached_data = cache.get_cached_results_bulk(spider_name, articles_to_parse)

    for a in articles_to_parse:
        if a in cached_data:
            for item in cached_data[a]:
                results.append(
                    {
                        "article": a,
                        "site": "forkshop.ru",
                        "price": item["price"],
                        "url": item["url"],
                    }
                )
        else:
            forkshop_articles.append(a)

    if not forkshop_articles:
        print(
            "[MAIN -> FORKSHOP] Нет новых артикулов для forkshop.ru — все данные загружены из кэша.",
            flush=True,
        )
        return results

    await ensure_chrome_debugging()

    print(
        f"\n=== ФАЗА 2: Запуск парсинга forkshop.ru через CDP ({len(forkshop_articles)} арт.) ===",
        flush=True,
    )

    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()

            print("[FORKSHOP] Переходим на главную страницу...", flush=True)
            await page.goto(
                "https://forkshop.ru/", wait_until="domcontentloaded", timeout=30000
            )
            await handle_robot_page(page)

            for index, article in enumerate(forkshop_articles, 1):
                print(
                    f"[{index}/{len(forkshop_articles)}] [FORKSHOP] Ищем артикул: {article}",
                    flush=True,
                )
                await asyncio.sleep(random.uniform(4.0, 6.5))

                try:
                    await handle_robot_page(page)

                    try:
                        await page.wait_for_selector("input#oem", timeout=5000)
                        search_input = page.locator("input#oem").first
                    except:  # noqa:
                        search_input = None

                    if not search_input:
                        print(
                            "[FORKSHOP] Строка 'input#oem' не найдена. Пробуем перезагрузить главную...",
                            flush=True,
                        )
                        await page.goto(
                            "https://forkshop.ru/", wait_until="domcontentloaded"
                        )
                        await handle_robot_page(page)
                        search_input = page.locator("input#oem").first

                    await search_input.click()
                    await search_input.click(click_count=3)
                    await page.keyboard.press("Backspace")
                    await asyncio.sleep(0.1)
                    await search_input.fill("")
                    await search_input.evaluate(
                        "el => { el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true })); }"
                    )  # noqa: E501
                    await asyncio.sleep(0.3)

                    await search_input.press_sequentially(
                        article, delay=random.randint(60, 150)
                    )
                    await asyncio.sleep(0.5)
                    await page.keyboard.press("Enter")

                    await page.wait_for_load_state("domcontentloaded", timeout=25000)
                    await asyncio.sleep(1.5)

                    raw_price = await page.evaluate("""() => {
                        const salePrice = document.querySelector(".b-nep-mstd-price .sale-price-content");
                        if (salePrice) return salePrice.textContent.trim();
                        const anyPrice = document.querySelector(".b-nep-mstd-price");
                        if (anyPrice) return anyPrice.textContent.trim();
                        return null;
                    }""")  # noqa: E501

                    price = clean_forkshop_price(raw_price)
                    url = page.url

                    if not price:
                        product_link = page.locator("a.b-nep-mstd-pname").first
                        if await product_link.count() > 0:
                            href = await product_link.get_attribute("href")
                            if href:
                                prod_url = (
                                    href
                                    if href.startswith("http")
                                    else f"https://forkshop.ru{href}"
                                )
                                await page.goto(prod_url, wait_until="domcontentloaded")
                                await handle_robot_page(page)
                                raw_price = await page.evaluate(
                                    '() => document.querySelector(".b-nep-mstd-price")?.textContent'
                                )  # noqa: E501
                                price = clean_forkshop_price(raw_price)
                                url = prod_url

                    if not price:
                        price = "Не найдено"
                        url = ""

                    print(
                        f"Результат: {price} {'' if 'Найдено' in str(price) else 'руб.'}",
                        flush=True,
                    )

                    results.append(
                        {
                            "article": article,
                            "site": "forkshop.ru",
                            "price": price,
                            "url": url,
                        }
                    )

                    cache.mark_processed(
                        spider_name, article, price=str(price), url=url
                    )

                except Exception as item_err:
                    print(
                        f"[FORKSHOP] Ошибка обработки артикула {article}: {item_err}",
                        flush=True,
                    )
                    results.append(
                        {
                            "article": article,
                            "site": "forkshop.ru",
                            "price": "Ошибка загрузки",
                            "url": page.url,
                        }
                    )

        except Exception as e:
            print(f"[FORKSHOP] Критическая ошибка CDP-сессии: {e}", flush=True)

    return results


async def main(excel_file, selected_sites, art_col="A", price_col="NONE", start_row=2):
    cache.init_db()

    print(f"[MAIN] Чтение артикулов: {excel_file}...", flush=True)

    articles_to_parse, df_source = load_articles(
        excel_file, art_col, price_col, start_row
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
            "CONCURRENT_REQUESTS": 32,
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
            print(
                f"[CACHE DEBUG] Для паука '{spider_name}' найдено в кэше: {len(cached_data)} из {len(articles_to_parse)} запрашиваемых артикулов.",
                flush=True,
            )

            for a in articles_to_parse:
                if a in cached_data:
                    for item in cached_data[a]:
                        all_results.append(
                            {
                                "article": a,
                                "site": spider_name,
                                "price": item["price"],
                                "url": item["url"],
                            }
                        )
                else:
                    spider_articles.append(a)

            if spider_articles:
                print(
                    f"[CACHE DEBUG] Первые 10 артикулов, которых НЕТ в кэше для '{spider_name}':",
                    spider_articles[:10],
                    flush=True,
                )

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

            # Объединяем деферреды силами самого Twisted
            dl = DeferredList(deferreds)
            # Конвертируем в единую asyncio-футуру и ждем её завершения
            await dl.asFuture(loop)

            for lst in results_lists:
                all_results.extend(lst)
            print("[MAIN] Асинхронный пул Scrapy завершен.")
        else:
            print(
                "[MAIN] Нет новых артикулов для Scrapy пауков (все загружены из кэша)."
            )

    if "forkshop.ru" in selected_sites:
        from forkshop_parser import run_forkshop_cloak

        print("[MAIN] Запуск Forkshop через изолированный поток asyncio.to_thread...")
        forkshop_res = await asyncio.to_thread(run_forkshop_cloak, articles_to_parse)
        all_results.extend(forkshop_res)

    rows = []
    for res in all_results:
        rows.append(
            {
                "Артикул": res.get("article"),
                "Сайт": res.get("site"),
                "Цена конкурента": res.get("price"),
                "Ссылка на товар": res.get("url", ""),
            }
        )

    if rows:
        df_results = pd.DataFrame(rows)
        df_results = df_results.drop_duplicates()

        final_df = pd.merge(df_source, df_results, on="Артикул", how="left")
        final_df = final_df.loc[:, ~final_df.columns.str.contains("^Unnamed")]
        cols = final_df.columns.tolist()
        if "Артикул" in cols:
            cols.insert(0, cols.pop(cols.index("Артикул")))
            final_df = final_df[cols]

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
