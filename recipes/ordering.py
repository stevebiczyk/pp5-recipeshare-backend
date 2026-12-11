
from rest_framework.filters import OrderingFilter


class StableOrderingFilter(OrderingFilter):
    """Resolve ordering ties using the recipe's primary key."""

    def filter_queryset(self, request, queryset, view):
        ordering = self.get_ordering(request, queryset, view)

        if not ordering:
            return queryset

        # Preserve the requested ordering and resolve ties consistently.
        if "pk" not in [field.lstrip("-") for field in ordering]:
            ordering = (*ordering, "-pk")

        return queryset.order_by(*ordering)
