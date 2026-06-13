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
    import scrapy.core.downloader.handlers.http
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

from spiders.dct_parts import DctPartsSpider
from spiders.mixtcar import MixtcarSpider
from spiders.wilmart import WilmartSpider
from spiders.gkunservice import GkunserviceSpider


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
    ]
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"[CHROME] Успешно запущен: {chrome_path}", flush=True)
        await asyncio.sleep(2)  # Даем время Chrome инициализировать порт
        return True
    except Exception as e:
        print(f"[ERROR] Ошибка при автоматическом запуске Chrome: {e}", flush=True)
        return False


def load_articles(file_path):
    if not os.path.exists(file_path):
        print(f"[ERROR] Файл {file_path} not found!")
        return []
    try:
        df = pd.read_excel(file_path, dtype={"Артикул": str})
    except Exception:
        df = pd.read_excel(
            file_path,
            converters={
                "Артикул": lambda x: str(x).strip() if not pd.isna(x) else None
            },
        )

    if "Артикул" not in df.columns:
        print(f"[ERROR] Колонка 'Артикул' не найдена в {file_path}!")
        return []

    return df["Артикул"].dropna().astype(str).str.strip().tolist()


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
        print("\n🚨 [FORKSHOP] Обнаружена заглушка защиты от роботов!", flush=True)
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
                "🚨 Пожалуйста, решите капчу вручную в открывшемся браузере Chrome.",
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

    for a in articles_to_parse:
        if cache.is_processed(spider_name, a):
            cached = cache.get_cached_result(spider_name, a)
            if cached:
                results.append(
                    {
                        "article": a,
                        "site": "forkshop.ru",
                        "price": cached.get("price"),
                        "url": cached.get("url"),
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
            browser = await p.chromium.connect_over_cdp("http://localhost:9222")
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
                    except:
                        search_input = None

                    if not search_input:
                        print(
                            f"⚠️ [FORKSHOP] Строка 'input#oem' не найдена. Пробуем перезагрузить главную...",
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
                    await search_input.evaluate("el => { el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true })); }")  # noqa: E501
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
                                raw_price = await page.evaluate('() => document.querySelector(".b-nep-mstd-price")?.textContent')  # noqa: E501
                                price = clean_forkshop_price(raw_price)
                                url = prod_url

                    if not price:
                        price = "Не найдено"
                        url = ""

                    print(
                        f"   Результат: {price} {'' if 'Найдено' in str(price) else 'руб.'}",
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
                        f"   💥 [FORKSHOP] Ошибка обработки артикула {article}: {item_err}",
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
            print(f"❌ [FORKSHOP] Критическая ошибка CDP-сессии: {e}", flush=True)

    return results


async def main(excel_file, selected_sites):
    cache.init_db()

    print(f"[MAIN] Чтение артикулов: {excel_file}...", flush=True)
    articles_to_parse = load_articles(excel_file)

    if not articles_to_parse:
        print("[MAIN] Список артикулов пуст!", flush=True)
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
            "CONCURRENT_REQUESTS": 8,
            "DOWNLOAD_DELAY": 0.3,
        }
    )

    scrapy_mapping = {
        "dct-parts.ru": DctPartsSpider,
        "mixtcar.ru": MixtcarSpider,
        "wilmart-sale.com": WilmartSpider,
        "gkunservice.ru": GkunserviceSpider,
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
            for a in articles_to_parse:
                if cache.is_processed(spider_name, a):
                    cached = cache.get_cached_result(spider_name, a)
                    if cached:
                        all_results.append(
                            {
                                "article": a,
                                "site": spider_name,
                                "price": cached.get("price"),
                                "url": cached.get("url"),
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
            futures = [d.asFuture(loop) for d in deferreds]
            await asyncio.gather(*futures)
            for lst in results_lists:
                all_results.extend(lst)
            print("[MAIN] Асинхронный пул Scrapy завершен.")
        else:
            print(
                "[MAIN] Нет новых артикулов для Scrapy пауков (все загружены из кэша)."
            )

    if "forkshop.ru" in selected_sites:
        forkshop_res = await run_forkshop_playwright(articles_to_parse)
        all_results.extend(forkshop_res)

    rows = []
    for res in all_results:
        rows.append(
            {
                "Артикул": res.get("article"),
                "Сайт": res.get("site"),
                "Цена": res.get("price"),
                "Ссылка на товар": res.get("url", ""),
            }
        )

    if rows:
        df_out = pd.DataFrame(rows)
        input_path = Path(excel_file)
        target_dir = input_path.parent

        date_prefix = datetime.now().strftime("%Y_%m_%d_%H_%M")
        out_file = target_dir / f"{date_prefix}_parsed_prices.xlsx"

        df_out.to_excel(out_file, index=False)
        print(
            f"\n[MAIN] Все задачи выполнены! Результаты сохранены в {out_file}",
            flush=True,
        )
    else:
        print("[MAIN] Результаты пусты, итоговый файл не создан", flush=True)
