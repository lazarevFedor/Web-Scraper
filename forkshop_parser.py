import time
import random
import re
from cloakbrowser import launch
import cache

BLACK_LIST = [
    "mc.yandex.ru",
    "google-analytics.com",
    "googletagmanager.com",
    "top-fwz1.mail.ru",
    "vk.com",
    "facebook.net",
]


def extract_actual_price(page):
    try:
        page.wait_for_selector(".b-nep-mstd-price, .sale-price-content", timeout=5000)
    except:  # noqa:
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


def run_forkshop_cloak(articles_list, bypass_cache=False):  # noqa
    spider_name = "forkshop.ru"

    if bypass_cache:
        articles_to_parse = articles_list
        print("[FORKSHOP] Режим полного парсинга. Кэш отключен.", flush=True)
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
        f"\n=== ЗАПУСК FORKSHOP ЧЕРЕЗ CLOAKBROWSER ({len(articles_to_parse)} арт.) ===",
        flush=True,
    )
    local_results = []

    try:
        browser = launch(headless=False, humanize=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        page.set_viewport_size({"width": 1366, "height": 768})

        page.route(
            "**/*",
            lambda route: (
                route.abort()
                if route.request.resource_type in ["image", "media", "font"]
                or any(domain in route.request.url.lower() for domain in BLACK_LIST)
                else route.continue_()
            ),
        )

        print("[FORKSHOP] Открываем главную страницу...", flush=True)
        page.goto("https://forkshop.ru/", timeout=30000)
        page.wait_for_timeout(1500)

        search_selectors = [
            'input[name="oem"]',
            'input[name="search"]',
            'input[name="q"]',
            'input[placeholder*="поиск" i]',
            'input[placeholder*="артикул" i]',
            "#title-search-input",
            'input[type="search"]',
        ]

        for index, article in enumerate(articles_to_parse, 1):
            print(
                f"[{index}/{len(articles_to_parse)}] [FORKSHOP] Ищем артикул: {article}",
                flush=True,
            )
            time.sleep(random.uniform(1.0, 2.0))

            try:
                try:
                    page.wait_for_selector(
                        'input[name="search"], input[name="oem"], #title-search-input',
                        timeout=3000,
                    )
                except:  # noqa
                    pass

                search_input = None
                for selector in search_selectors:
                    locator = page.locator(selector).first
                    if locator.count() > 0:
                        search_input = locator
                        break

                if not search_input:
                    print(
                        "[FORKSHOP] Поисковая строка не найдена на текущей странице. Сброс на главную...",
                        flush=True,
                    )
                    page.goto("https://forkshop.ru/")
                    page.wait_for_timeout(1500)
                    continue

                search_input.click()
                search_input.evaluate(
                    "el => { el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true })); }"
                )
                page.wait_for_timeout(150)

                search_input.press_sequentially(
                    str(article), delay=random.randint(20, 40)
                )
                page.wait_for_timeout(200)

                search_button = page.locator(
                    'button[type="submit"], input[type="submit"], .search-submit, .search-btn, button[class*="search" i]'  # noqa
                ).first

                intercepted_html = None
                try:
                    print(
                        "[FORKSHOP] Включаем сетевой перехватчик и отправляем запрос...",
                        flush=True,
                    )

                    with page.expect_response(
                        lambda res: ("ajax" in res.url or "search" in res.url)
                        and res.status == 200,
                        timeout=4000,
                    ) as response_info:

                        if search_button.count() > 0 and search_button.is_visible():
                            search_button.click()
                        else:
                            search_input.focus()
                            page.keyboard.press("Enter")

                    response = response_info.value
                    intercepted_html = response.text()
                    print(
                        f"[FORKSHOP] Успешно перехвачен пакет! Длина данных: {len(intercepted_html)} симв.",
                        flush=True,
                    )

                except Exception as net_err:
                    print(
                        f"[FORKSHOP] Перехват не состоялся (возможно, прямой редирект): {net_err}",
                        flush=True,
                    )
                    if intercepted_html is None:
                        try:
                            if search_button.count() > 0 and search_button.is_visible():
                                search_button.click()
                            else:
                                search_input.focus()
                                page.keyboard.press("Enter")
                        except:  # noqa:
                            pass

                page.wait_for_timeout(400)

                try:
                    loader = page.get_by_text("подождите", exact=False).first
                    if loader.count() > 0 and loader.is_visible():
                        print(
                            "[FORKSHOP] Обнаружено окно ожидания результатов. Замораживаем парсер...",
                            flush=True,
                        )
                        loader.wait_for(state="hidden", timeout=5000)
                        print(
                            "[FORKSHOP] Окно ожидания исчезло, продолжаем.", flush=True
                        )
                except:  # noqa
                    pass

                if page.url in ["https://forkshop.ru/", "https://forkshop.ru"]:
                    try:
                        search_input.evaluate("el => el.form ? el.form.submit() : null")
                    except:  # noqa:
                        pass

                try:
                    page.wait_for_load_state("domcontentloaded", timeout=6000)
                except:  # noqa:
                    pass

                page.wait_for_timeout(800)
                page.evaluate("window.scrollBy(0, 200)")

                direct_price = extract_actual_price(page)
                current_url = page.url

                if direct_price:
                    print(
                        f"[FORKSHOP] Прямое попадание в товар: {direct_price} руб. | URL: {current_url}",
                        flush=True,
                    )
                    local_results.append(
                        {
                            "article": article,
                            "site": "forkshop.ru",
                            "price": direct_price,
                            "url": current_url,
                        }
                    )
                    if not bypass_cache:
                        cache.mark_processed(
                            spider_name, article, price=direct_price, url=current_url
                        )

                else:
                    links_locator = page.locator(
                        "a.b-nep-mstd-pname, .product-title a, a[href*='/product/']"
                    )
                    links_count = links_locator.count()

                    if links_count > 0:
                        product_urls = []
                        for i in range(links_count):
                            href = links_locator.nth(i).get_attribute("href")
                            if href:
                                full_url = (
                                    href
                                    if href.startswith("http")
                                    else f"https://forkshop.ru{href}"
                                )
                                if full_url not in product_urls:
                                    product_urls.append(full_url)

                        print(
                            f"[FORKSHOP] По артикулу {article} найдено товаров в выдаче: {len(product_urls)}",
                            flush=True,
                        )

                        for p_url in product_urls:
                            try:
                                print(
                                    f"[FORKSHOP] Переходим в карточку вариации: {p_url}",
                                    flush=True,
                                )
                                page.goto(p_url, timeout=12000)
                                page.wait_for_timeout(500)

                                variant_price = extract_actual_price(page)
                                if variant_price:
                                    print(
                                        f"-> Результат вариации: {variant_price} руб. | URL: {p_url}",
                                        flush=True,
                                    )
                                    local_results.append(
                                        {
                                            "article": article,
                                            "site": "forkshop.ru",
                                            "price": variant_price,
                                            "url": p_url,
                                        }
                                    )
                                    if not bypass_cache:
                                        cache.mark_processed(
                                            spider_name,
                                            article,
                                            price=variant_price,
                                            url=p_url,
                                        )
                                else:
                                    # Карточка открылась, но цены/наличия нет
                                    local_results.append(
                                        {
                                            "article": article,
                                            "site": "forkshop.ru",
                                            "price": "",
                                            "url": p_url,
                                        }
                                    )
                            except Exception as url_err:
                                print(
                                    f"[FORKSHOP] Ошибка при сборе вариации {p_url}: {url_err}",
                                    flush=True,
                                )
                                local_results.append(
                                    {
                                        "article": article,
                                        "site": "forkshop.ru",
                                        "price": "",
                                        "url": p_url,
                                    }
                                )
                    else:
                        print(f"Результат артикула {article}: Не найдено", flush=True)
                        local_results.append(
                            {
                                "article": article,
                                "site": "forkshop.ru",
                                "price": "",
                                "url": "",
                            }
                        )

            except Exception as e:
                print(
                    f"[FORKSHOP] Ошибка при обработке артикула {article}: {e}",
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

        browser.close()

    except Exception as e:
        print(f"[FORKSHOP] Критическая ошибка CloakBrowser: {e}", flush=True)

    return local_results
