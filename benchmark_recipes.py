
from time import perf_counter
from statistics import median

from django.contrib.auth.models import User
from recipes.querysets import recipe_queryset


def measure_queryset(queryset_factory, repetitions=30):
    timings = []

    for _ in range(repetitions):
        start = perf_counter()
        list(queryset_factory()[:10])
        timings.append((perf_counter() - start) * 1000)

    return median(timings)


anonymous_ms = measure_queryset(lambda: recipe_queryset())
print(f"Anonymous: {anonymous_ms:.3f} ms")

user = User.objects.first()

if user:
    authenticated_ms = measure_queryset(
        lambda: recipe_queryset(user)
    )
    print(f"Authenticated: {authenticated_ms:.3f} ms")
