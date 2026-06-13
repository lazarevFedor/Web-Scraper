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
            matches = re.findall(r"\d+(?:[.,]\d+)?", clean_text)
            if matches:
                return matches[-1].replace(",", ".")

    price_locator = page.locator(".b-nep-mstd-price")
    if price_locator.count() > 0:
        text = price_locator.last.text_content()
        if text:
            clean_text = text.replace(" ", "").replace("\xa0", "")
            matches = re.findall(r"\d+(?:[.,]\d+)?", clean_text)
            if matches:
                return matches[-1].replace(",", ".")

    return None


def handle_robot_page(page):
    page.bring_to_front()
    page.wait_for_timeout(1500)

    html_content = page.content()
    title = page.title()

    is_robot_page = (
        "нам кажется, что вы робот" in html_content
        or "captcha" in page.url
        or "капча" in html_content
        or "cloudflare" in html_content.lower()
        or "just a moment" in title.lower()
    )

    if is_robot_page:
        print(
            "\n🚨 [FORKSHOP] Обнаружена заглушка защиты от роботов или проверка браузера!",
            flush=True,
        )

        continue_button = (
            page.locator("text=Продолжить, button, .btn, input[type='submit']")
            .filter(has_text="Продолжить")
            .first
        )
        if continue_button.count() > 0:
            print("[FORKSHOP] Пробуем нажать 'Продолжить' автоматически...", flush=True)
            try:
                time.sleep(random.uniform(2.0, 3.5))
                continue_button.click()
                page.wait_for_load_state("domcontentloaded", timeout=5000)
                page.wait_for_timeout(2000)
            except Exception as click_err:
                print(f"⚠️ Не удалось автоматически кликнуть: {click_err}", flush=True)

        if (
            "нам кажется, что вы робот" in page.content()
            or "captcha" in page.url
            or "just a moment" in page.title().lower()
        ):
            print("🚨 Требуется ручное участие в Chrome!", flush=True)
            print(
                f"👉 Сейчас открыт URL: {page.url} (Заголовок: '{page.title()}')",
                flush=True,
            )
            print(
                "👉 Пожалуйста, пройдите проверку руками в окне Chrome, чтобы открылся сам сайт.",
                flush=True,
            )
            input("Как только сайт загрузится, вернитесь в консоль и нажмите ENTER...")


def run_forkshop(articles_list, bypass_cache=False):
    spider_name = "forkshop"

    if bypass_cache:
        articles_to_parse = articles_list
        print(f"[FORKSHOP] Режим полного парсинга. Кэш отключен.", flush=True)
    else:
        articles_to_parse = [
            a for a in articles_list if not cache.is_processed(spider_name, a)
        ]

    if not articles_to_parse:
        print(
            "[FORKSHOP] Нет новых артикулов для forkshop.ru — пропускаем.", flush=True
        )
        return []

    print(
        f"\n=== ФАЗА 2: Запуск парсинга forkshop.ru ({len(articles_to_parse)} арт.) ===",
        flush=True,
    )
    print("[FORKSHOP] Подключаемся к запущенному Chrome через CDP...", flush=True)

    local_results = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp("http://localhost:9222")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()

            print("[FORKSHOP] Переходим на главную страницу...", flush=True)
            page.goto(
                "https://forkshop.ru/", wait_until="domcontentloaded", timeout=25000
            )
            page.wait_for_timeout(2000)
            handle_robot_page(page)

            search_selectors = [
                'input[name="oem"]',
                'input[name="search"]',
                'input[name="q"]',
                'input[placeholder*="поиск" i]',
                'input[placeholder*="артикул" i]',
                "#title-search-input",
                'input[type="search"]',
                'input[class*="search" i]',
                'input[id*="search" i]',
            ]

            for index, article in enumerate(articles_to_parse, 1):
                print(
                    f"[{index}/{len(articles_to_parse)}] [FORKSHOP] Ищем артикул: {article}",
                    flush=True,
                )
                time.sleep(random.uniform(4.5, 7.0))

                try:
                    handle_robot_page(page)

                    search_input = None
                    for selector in search_selectors:
                        locator = page.locator(selector).first
                        if locator.count() > 0:
                            search_input = locator
                            break

                    if not search_input:
                        print(
                            f"⚠️ [FORKSHOP] Не вижу поисковую строку на {page.url}. Запуск сканера элементов...",
                            flush=True,
                        )
                        print(f"   [ТЕКУЩИЙ ЗАГОЛОВОК]: {page.title()}", flush=True)

                        all_inputs = page.locator("input")
                        count = all_inputs.count()
                        print(f"   [ВСЕГО INPUT-ПОЛЕЙ НАЙДЕНО]: {count}", flush=True)

                        for i in range(count):
                            inp = all_inputs.nth(i)
                            inp_type = inp.get_attribute("type") or "text"
                            if inp_type in ["text", "search", "placeholder", None]:
                                n = inp.get_attribute("name") or ""
                                _id = inp.get_attribute("id") or ""
                                pl = inp.get_attribute("placeholder") or ""
                                cl = inp.get_attribute("class") or ""
                                print(
                                    f"     -> Поле #{i}: name='{n}', id='{_id}', placeholder='{pl}', class='{cl}'",
                                    flush=True,
                                )

                        print(
                            "[FORKSHOP] Пробуем обновить главную страницу...",
                            flush=True,
                        )
                        page.goto("https://forkshop.ru/", wait_until="domcontentloaded")
                        page.wait_for_timeout(2000)
                        handle_robot_page(page)

                        for selector in search_selectors:
                            locator = page.locator(selector).first
                            if locator.count() > 0:
                                search_input = locator
                                break

                    if not search_input:
                        print(
                            f"💥 [FORKSHOP] Ошибка: Поисковая строка не найдена. Пропускаем артикул {article}",
                            flush=True,
                        )
                        local_results.append(
                            {
                                "article": article,
                                "site": "forkshop.ru",
                                "price": "Ошибка поиска",
                                "url": page.url,
                            }
                        )
                        continue

                    search_input.click()
                    time.sleep(random.uniform(0.3, 0.6))

                    search_input.press("Control+A")
                    search_input.press("Delete")
                    time.sleep(random.uniform(0.2, 0.5))

                    search_input.press_sequentially(
                        article, delay=random.randint(80, 210)
                    )
                    time.sleep(random.uniform(0.4, 0.8))

                    search_input.press("Enter")
                    page.wait_for_load_state("domcontentloaded", timeout=25000)
                    page.wait_for_timeout(1500)

                    page.mouse.move(random.randint(200, 600), random.randint(200, 600))
                    page.evaluate("window.scrollBy(0, window.innerHeight / 5)")
                    time.sleep(random.uniform(0.5, 1.0))
                    page.evaluate("window.scrollBy(0, -window.innerHeight / 5)")

                    price = extract_actual_price(page)
                    url = page.url

                    if not price:
                        product_link_locator = page.locator("a.b-nep-mstd-pname").first
                        if product_link_locator.count() > 0:
                            href = product_link_locator.get_attribute("href")
                            if href:
                                product_url = (
                                    href
                                    if href.startswith("http")
                                    else f"https://forkshop.ru{href}"
                                )
                                page.goto(
                                    product_url,
                                    wait_until="domcontentloaded",
                                    timeout=25000,
                                )
                                handle_robot_page(page)
                                price = extract_actual_price(page)
                                url = product_url

                    if not price:
                        price = ""
                        url = ""

                    if price.replace(".", "", 1).isdigit():
                        print(f"   Результат: {price} руб.", flush=True)
                    else:
                        print(f"   Результат: {price}", flush=True)

                    local_results.append(
                        {
                            "article": article,
                            "site": "forkshop.ru",
                            "price": price,
                            "url": url,
                        }
                    )

                    if not bypass_cache:
                        cache.mark_processed(spider_name, article)

                except Exception as e:
                    print(
                        f"   💥 [FORKSHOP] Ошибка при обработке {article}: {e}",
                        flush=True,
                    )
                    local_results.append(
                        {
                            "article": article,
                            "site": "forkshop.ru",
                            "price": "",
                            "url": "",
                        }
                    )

        except Exception as e:
            print(f"❌ [FORKSHOP] Критическая ошибка во время работы: {e}", flush=True)

    return local_results
