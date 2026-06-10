import time
import random
import re
from playwright.sync_api import sync_playwright
import cache


def extract_actual_price(page):
    try:
        page.wait_for_selector(".b-nep-mstd-price, .sale-price-content", timeout=5000)
    except:
        return None

    sale_locator = page.locator(".sale-price-content")
    if sale_locator.count() > 0:
        text = sale_locator.last.text_content()
        if text:
            clean_text = text.replace(" ", "").replace("\xa0", "")
            matches = re.findall(r'\d+(?:[.,]\d+)?', clean_text)
            if matches:
                return matches[-1].replace(",", ".")

    price_locator = page.locator(".b-nep-mstd-price")
    if price_locator.count() > 0:
        text = price_locator.last.text_content()
        if text:
            clean_text = text.replace(" ", "").replace("\xa0", "")
            matches = re.findall(r'\d+(?:[.,]\d+)?', clean_text)
            if matches:
                return matches[-1].replace(",", ".")

    return None


def run_forkshop(articles_list, bypass_cache=False):
    spider_name = "forkshop"

    if bypass_cache:
        articles_to_parse = articles_list
        print(f"[FORKSHOP] Режим полного парсинга. Кэш отключен.", flush=True)
    else:
        articles_to_parse = [a for a in articles_list if not cache.is_processed(spider_name, a)]

    if not articles_to_parse:
        print("[FORKSHOP] Нет новых артикулов для forkshop.ru — пропускаем.", flush=True)
        return []

    print(f"\n=== ФАЗА 2: Запуск парсинга forkshop.ru ({len(articles_to_parse)} арт.) ===", flush=True)
    print("[FORKSHOP] Подключаемся к запущенному Chrome через CDP...", flush=True)

    local_results = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp("http://localhost:9222")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()

            for index, article in enumerate(articles_to_parse, 1):
                print(f"[{index}/{len(articles_to_parse)}] [FORKSHOP] Ищем артикул: {article}", flush=True)
                search_url = f"https://forkshop.ru/price_items/search?oem={article}"

                time.sleep(random.uniform(4.0, 6.5))

                try:
                    response = page.goto(search_url, wait_until="domcontentloaded", timeout=25000)

                    if response and response.status == 429:
                        print(f"⚠️ [HTTP 429] Сайт просит притормозить. Ждем 60 секунд...", flush=True)
                        time.sleep(60)
                        response = page.goto(search_url, wait_until="domcontentloaded", timeout=25000)

                    if "captcha" in page.url or page.locator("text=капча").is_visible():
                        print("\n🚨 СТОП! Сайт выкинул капчу. Решите её руками в окне браузера!", flush=True)
                        input("Как решите капчу в Хроме, нажмите ENTER здесь...")
                        page.goto(search_url, wait_until="domcontentloaded")

                    price = extract_actual_price(page)
                    url = page.url

                    if not price:
                        product_link_locator = page.locator("a.b-nep-mstd-pname").first
                        if product_link_locator.count() > 0:
                            href = product_link_locator.get_attribute("href")
                            if href:
                                product_url = href if href.startswith("http") else f"https://forkshop.ru{href}"
                                page.goto(product_url, wait_until="domcontentloaded", timeout=25000)
                                price = extract_actual_price(page)
                                url = product_url

                    if not price:
                        price = "Не найдено"
                        url = ""

                    if price.replace('.', '', 1).isdigit():
                        print(f"   Результат: {price} руб.", flush=True)
                    else:
                        print(f"   Результат: {price}", flush=True)

                    local_results.append({
                        "article": article,
                        "site": "forkshop.ru",
                        "price": price,
                        "url": url
                    })

                    if not bypass_cache:
                        cache.mark_processed(spider_name, article)

                except Exception as e:
                    print(f"   💥 [FORKSHOP] Ошибка при обработке {article}: {e}", flush=True)
                    local_results.append({
                        "article": article,
                        "site": "forkshop.ru",
                        "price": "Ошибка загрузки",
                        "url": ""
                    })

        except Exception as e:
            print(f"❌ [FORKSHOP] Критическая ошибка во время работы: {e}", flush=True)

    return local_results