"""
Opt-in pagination for list endpoints.

The task asks for "list all" endpoints, so without query parameters a list
endpoint returns the complete result as a plain JSON array. Clients that work
with large data sets opt in with ?page= and/or ?page_size= and receive a page
envelope instead ({"count", "next", "previous", "results"}).

Why opt-in rather than off: measured with seed data (10,000 flights, ~947,000
reservations), an unpaginated /reservations/ response is ~237 MB, takes ~36 s
and raises the server's memory to ~1.4 GB. Paging keeps every response small
and bounded for the clients that need it.
"""

from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class OptionalPageNumberPagination(PageNumberPagination):
    page_query_param = "page"
    page_size_query_param = "page_size"
    page_size = 20
    max_page_size = 100  # larger requested sizes are capped, as DRF does by default
    page_query_description = (
        'Page number (1-based, or "last"). Optional: when neither page nor page_size '
        "is given, the full list is returned as a plain array."
    )
    page_size_query_description = (
        f"Results per page (default {page_size}, max {max_page_size}). Optional; "
        "giving it turns pagination on."
    )

    def paginate_queryset(self, queryset, request, view=None):
        params = request.query_params
        if self.page_query_param not in params and self.page_size_query_param not in params:
            return None  # opt-in: no parameters -> full list, plain array
        if params.get(self.page_query_param) not in self.last_page_strings:  # ?page=last
            self._validate_positive_int(params, self.page_query_param)
        self._validate_positive_int(params, self.page_size_query_param)
        # Out-of-range pages (e.g. ?page=999) raise NotFound -> 404, as in DRF.
        return super().paginate_queryset(queryset, request, view)

    @staticmethod
    def _validate_positive_int(params, name):
        # DRF silently falls back to the default size on a bad page_size and
        # answers a malformed page with 404 "Invalid page."; the API rejects
        # malformed query parameters with 400 instead (same as its filters).
        if name not in params:
            return
        value = params[name]
        if not value.isdigit() or int(value) < 1:
            raise ValidationError({name: ["A positive integer is required."]})

    def get_paginated_response_schema(self, schema):
        # Documents both shapes: plain array (default) or page envelope (opt-in).
        return {"oneOf": [schema, super().get_paginated_response_schema(schema)]}


def list_response(view, queryset, serializer_class):
    """
    List response for custom @action endpoints, honouring the view's opt-in
    pagination exactly like the built-in list action does.
    """
    page = view.paginate_queryset(queryset)
    if page is not None:
        return view.get_paginated_response(serializer_class(page, many=True).data)
    return Response(serializer_class(queryset, many=True).data)
