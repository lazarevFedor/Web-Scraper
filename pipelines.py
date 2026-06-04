class MemoryCollectorPipeline:
    def process_item(self, item, spider):
        results = getattr(spider, "results", None)
        if results is not None:
            results.append(item)
        return item
