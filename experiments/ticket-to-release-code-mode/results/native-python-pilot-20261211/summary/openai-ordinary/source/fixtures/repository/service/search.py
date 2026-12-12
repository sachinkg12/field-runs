DOCUMENTS = ["doc-" + str(i) for i in range(13)]


def search(page_size=None, cursor=None):
    """Legacy search returns all documents. Ticket: implement optional pagination."""
    return list(DOCUMENTS)
