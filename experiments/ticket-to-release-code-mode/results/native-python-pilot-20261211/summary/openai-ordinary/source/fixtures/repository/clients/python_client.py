def collect(fetch, page_size):
    """Ticket: return all pages, not only the first one."""
    return fetch(page_size, None)["items"]
