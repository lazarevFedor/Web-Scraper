import asyncio
import os
import re
import random
from twisted.internet import asyncioreactor

# Обязательная установка реактора до импорта Scrapy
asyncioreactor.install()

import pandas as pd
import cache
from scrapy.crawler import CrawlerRunner
from scrapy.utils.log import configure_logging
from playwright.async_api import async_playwright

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


def clean_forkshop_price(text):
    if not text:
        return None
    # Очищаем от пробелов и валюты
    clean_text = text.replace(" ", "").replace("\xa0", "").replace("р.", "").replace("руб", "")
    matches = re.findall(r'\d+(?:[.,]\d+)?', clean_text)
    if matches:
        try:
            return float(matches[-1].replace(",", "."))
        except ValueError:
            return matches[-1]
    return None


async def handle_robot_page(page):
    """Проверка и обработка страницы блокировки 'Вы робот'"""
    await page.bring_to_front()
    html_content = await page.content()

    if "нам кажется, что вы робот" in html_content or "captcha" in page.url:
        print("\n🚨 [FORKSHOP] Обнаружена заглушка защиты от роботов!", flush=True)

        # Ищем кнопку "Продолжить" (как на image_968b3b.png)
        continue_button = page.locator("button, input[type='submit'], .btn").filter(has_text="Продолжить").first
        if await continue_button.count() > 0:
            print("[FORKSHOP] Пробуем автоматически нажать 'Продолжить'...", flush=True)
            await asyncio.sleep(random.uniform(1.5, 2.5))
            await continue_button.click()
            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(2)

        # Если автоматика не помогла — ждем ручного решения в Хроме
        if "нам кажется, что вы робот" in await page.content() or "captcha" in page.url:
            print("🚨 Авто-клик не помог. Пожалуйста, решите капчу/нажмите кнопку прямо в окне Chrome.", flush=True)
            print("👉 Скрипт автоматически продолжит работу, как только вы пройдете проверку.", flush=True)
            while "нам кажется, что вы робот" in await page.content() or "captcha" in page.url:
                await asyncio.sleep(2)
            print("[FORKSHOP] Заглушка успешно пройдена! Возвращаемся к парсингу.", flush=True)


async def run_forkshop_playwright(articles_to_parse):
    """Асинхронный парсер ForkShop через CDP подключение"""
    spider_name = "forkshop"
    forkshop_articles = [a for a in articles_to_parse if not cache.is_processed(spider_name, a)]

    if not forkshop_articles:
        print("[MAIN -> FORKSHOP] Нет новых артикулов для forkshop.ru — пропускаем.", flush=True)
        return []

    print(f"\n=== ФАЗА 2: Запуск парсинга forkshop.ru через CDP ({len(forkshop_articles)} арт.) ===", flush=True)
    results = []

    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp("http://localhost:9222")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()

            print("[FORKSHOP] Переходим на главную страницу...", flush=True)
            await page.goto("https://forkshop.ru/", wait_until="domcontentloaded", timeout=30000)
            await handle_robot_page(page)

            for index, article in enumerate(forkshop_articles, 1):
                print(f"[{index}/{len(forkshop_articles)}] [FORKSHOP] Ищем артикул: {article}", flush=True)
                await asyncio.sleep(random.uniform(4.0, 6.5))  # Безопасная пауза

                try:
                    await handle_robot_page(page)

                    # Ждем появления поисковой строки
                    try:
                        await page.wait_for_selector("input#oem", timeout=5000)
                        search_input = page.locator("input#oem").first
                    except:
                        search_input = None

                    if not search_input:
                        print(f"⚠️ [FORKSHOP] Строка 'input#oem' не найдена. Пробуем перезагрузить главную...",
                              flush=True)
                        await page.goto("https://forkshop.ru/", wait_until="domcontentloaded")
                        await handle_robot_page(page)
                        search_input = page.locator("input#oem").first

                    # === НАДЕЖНАЯ ТРЕХСТУПЕНЧАТАЯ ОЧИСТКА ПОЛЯ ===
                    await search_input.click()

                    # Шаг 1: Тройной клик (выделяет весь текст внутри input) и удаление
                    await search_input.click(click_count=3)
                    await page.keyboard.press("Backspace")
                    await asyncio.sleep(0.1)

                    # Шаг 2: Стандартная очистка через fill
                    await search_input.fill("")

                    # Шаг 3: Жесткое обнуление через JS (на случай заклинивания автокомплита)
                    await search_input.evaluate(
                        "el => { el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true })); }")
                    await asyncio.sleep(0.3)
                    # =============================================

                    # Печатаем артикул посимвольно (имитация человека)
                    await search_input.press_sequentially(article, delay=random.randint(60, 150))
                    await asyncio.sleep(0.5)
                    await page.keyboard.press("Enter")

                    await page.wait_for_load_state("domcontentloaded", timeout=25000)
                    await asyncio.sleep(1.5)

                    # Забираем актуальную цену
                    raw_price = await page.evaluate('''() => {
                        const salePrice = document.querySelector(".b-nep-mstd-price .sale-price-content");
                        if (salePrice) return salePrice.textContent.trim();
                        const anyPrice = document.querySelector(".b-nep-mstd-price");
                        if (anyPrice) return anyPrice.textContent.trim();
                        return null;
                    }''')

                    price = clean_forkshop_price(raw_price)
                    url = page.url

                    # Если на странице поиска не нашлось, проверяем ссылку на товар
                    if not price:
                        product_link = page.locator("a.b-nep-mstd-pname").first
                        if await product_link.count() > 0:
                            href = await product_link.get_attribute("href")
                            if href:
                                prod_url = href if href.startswith("http") else f"https://forkshop.ru{href}"
                                await page.goto(prod_url, wait_until="domcontentloaded")
                                await handle_robot_page(page)
                                raw_price = await page.evaluate(
                                    '() => document.querySelector(".b-nep-mstd-price")?.textContent')
                                price = clean_forkshop_price(raw_price)
                                url = prod_url

                    if not price:
                        price = "Не найдено"
                        url = ""

                    print(f"   Результат: {price} {'' if 'Найдено' in str(price) else 'руб.'}", flush=True)

                    results.append({
                        "article": article,
                        "site": "forkshop.ru",
                        "price": price,
                        "url": url
                    })

                    cache.mark_processed(spider_name, article)

                except Exception as item_err:
                    print(f"   💥 [FORKSHOP] Ошибка обработки артикула {article}: {item_err}", flush=True)
                    results.append({
                        "article": article, "site": "forkshop.ru", "price": "Ошибка загрузки", "url": page.url
                    })

        except Exception as e:
            print(f"❌ [FORKSHOP] Критическая ошибка CDP-сессии: {e}", flush=True)

    return results


async def main():
    EXCEL_FILE = "Product_price_list.xlsx"

    cache.init_db()

    print("[MAIN] Чтение артикулов...")
    articles_to_parse = load_articles(EXCEL_FILE)

    if not articles_to_parse:
        return

    configure_logging({"LOG_LEVEL": "INFO"})
    all_results = []

    # --- ФАЗА 1: SCRAPY SPIDERS ---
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

    print("[MAIN] Запуск асинхронного пула Scrapy...")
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

    if deferreds:
        futures = [d.asFuture(loop) for d in deferreds]
        await asyncio.gather(*futures)
        for lst in results_lists:
            all_results.extend(lst)
        print("[MAIN] Асинхронный пул Scrapy завершен.")
    else:
        print("[MAIN] Нет новых артикулов для Scrapy пауков.")

    # --- ФАЗА 2: PLAYWRIGHT (FORKSHOP) ---
    forkshop_res = await run_forkshop_playwright(articles_to_parse)
    all_results.extend(forkshop_res)

    # --- ФАЗА 3: СОХРАНЕНИЕ РЕЗУЛЬТАТОВ ---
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
        print(f"\n[MAIN] Все задачи выполнены! Результаты сохранены в {out_file}", flush=True)
    else:
        print("[MAIN] Результаты пусты, итоговый файл не создан", flush=True)


if __name__ == "__main__":
    from twisted.internet import reactor

    future = asyncio.ensure_future(main())


    def stop_reactor(result):
        reactor.stop()


    future.add_done_callback(stop_reactor)
    reactor.run()