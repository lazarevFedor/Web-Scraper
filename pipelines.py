import cache


class MemoryCollectorPipeline:
    def process_item(self, item, spider):
        results = getattr(spider, "results", None)
        if results is not None:
            results.append(item)

        try:
            article = item.get("article") if isinstance(item, dict) else None
            spider_name = str(
                getattr(spider, "name", spider.__class__.__name__)
                or spider.__class__.__name__
            )
            if article and str(article) != "Unknown":
                article_str = str(article)

                price_str = str(item.get("price", ""))
                url_str = item.get("url", "")
                availability = item.get("availability", False)
                if isinstance(availability, str):
                    availability = availability.lower() in {
                        "true",
                        "да",
                        "yes",
                        "в наличии",
                    }

                cache.mark_processed(
                    spider_name,
                    article_str,
                    price=price_str,
                    url=url_str,
                    availability=bool(availability),
                )
                print(
                    f"[PIPELINE] Marked processed: {spider_name} | "
                    f"article: {article_str} | price: {price_str}",
                    flush=True,
                )
            else:
                if article:
                    print(
                        f"[PIPELINE] Skipping marking 'Unknown' article for spider {spider_name}",
                        flush=True,
                    )
        except Exception as e:
            print(f"[PIPELINE] Ошибка записи в кэш: {e}", flush=True)

        return item
