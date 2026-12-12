"""Container-side protocol driver. Expected answers stay in the host verifier."""
import importlib.util
import json
import sys


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


service = load('candidate_service', '/src/service/search.py')
client = load('candidate_client', '/src/clients/python_client.py')
request = json.load(sys.stdin)
results = []
for case in request:
    try:
        if case['component'] == 'document-search':
            result = service.search(**case['arguments'])
        else:
            documents = case['documents']
            size = case['page_size']
            def fetch(page_size, cursor):
                offset = int(cursor or 0)
                end = min(offset + page_size, len(documents))
                return {'items': documents[offset:end], 'next_cursor':
                        ('0' if case.get('cycle') else str(end)) if end < len(documents) else None}
            result = client.collect(fetch, size)
        results.append({'id': case['id'], 'value': result})
    except Exception as error:
        results.append({'id': case['id'], 'error': type(error).__name__})
print(json.dumps(results))
