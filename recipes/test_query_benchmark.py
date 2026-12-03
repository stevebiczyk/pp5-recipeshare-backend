from unittest.mock import patch

from django.db.models import (
    Count, DateTimeField, F, IntegerField,
    OuterRef, Subquery, Value,
)
from django.db.models.functions import Coalesce

from recipes.querysets import recipe_queryset


from statistics import median
from time import perf_counter

from django.contrib.auth.models import User
from django.db import connection
from rest_framework.test import APITestCase
from django.test.utils import CaptureQueriesContext

from comments.models import Comment
from recipes.models import Recipe
from votes.models import Vote


def recipe_queryset_subqueries(user=None):
    """Experimental queryset: avoid joining vote and comment counts."""

    def vote_count(vote_type):
        return (
            Vote.objects
            .filter(
                recipe_id=OuterRef("pk"),
                vote_type=vote_type,
            )
            .order_by()
            .values("recipe_id")
            .annotate(total=Count("pk"))
            .values("total")[:1]
        )

    comment_count = (
        Comment.objects
        .filter(recipe_id=OuterRef("pk"))
        .order_by()
        .values("recipe_id")
        .annotate(total=Count("pk"))
        .values("total")[:1]
    )

    queryset = (
        Recipe.objects
        .select_related("owner__profile")
        .annotate(
            upvotes_count=Coalesce(
                Subquery(vote_count("upvote")),
                Value(0),
                output_field=IntegerField(),
            ),
            downvotes_count=Coalesce(
                Subquery(vote_count("downvote")),
                Value(0),
                output_field=IntegerField(),
            ),
            comments_count=Coalesce(
                Subquery(comment_count),
                Value(0),
                output_field=IntegerField(),
            ),
        )
        .annotate(
            votes_count=F("upvotes_count") - F("downvotes_count")
        )
    )

    if user is not None and user.is_authenticated:
        vote = Vote.objects.filter(
            owner=user,
            recipe_id=OuterRef("pk"),
        ).order_by()

        queryset = queryset.annotate(
            current_vote_id=Subquery(vote.values("id")[:1]),
            current_vote_type=Subquery(
                vote.values("vote_type")[:1]
            ),
            current_vote_created_at=Subquery(
                vote.values("created_at")[:1]
            ),
        )
    else:
        queryset = queryset.annotate(
            current_vote_created_at=Value(
                None,
                output_field=DateTimeField(),
            ),
        )

    return queryset.order_by("-created_at")



class RecipeQueryBenchmark(APITestCase):
    """Measure recipe-list performance using temporary test data."""

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create(username="benchmark_author")
        cls.voters = [
            User.objects.create(username=f"benchmark_voter_{i}")
            for i in range(8)
        ]

        Recipe.objects.bulk_create([
            Recipe(
                owner=cls.author,
                title=f"Benchmark Recipe {i}",
                ingredients="Tomatoes and pasta",
                instructions="Cook and serve.",
                cooking_time=30,
            )
            for i in range(300)
        ])

        recipes = list(Recipe.objects.all())

        Vote.objects.bulk_create([
            Vote(
                owner=voter,
                recipe=recipe,
                vote_type=(
                    "upvote" if index % 2 == 0 else "downvote"
                ),
            )
            for recipe in recipes
            for index, voter in enumerate(cls.voters)
        ])

        Comment.objects.bulk_create([
            Comment(
                owner=cls.author,
                recipe=recipe,
                content=f"Benchmark comment {i}",
            )
            for recipe in recipes
            for i in range(12)
        ])

    def measure(self, label, repetitions=10):
        timings = []
        query_counts = []

        for _ in range(repetitions):
            start = perf_counter()

            with CaptureQueriesContext(connection) as queries:
                response = self.client.get("/recipes/")

            timings.append(
                (perf_counter() - start) * 1000
            )
            query_counts.append(len(queries))

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["count"], 300)
            self.assertEqual(len(response.data["results"]), 10)

        print(
            f"\n{label}: "
            f"{median(timings):.3f} ms median, "
            f"{min(query_counts)}-{max(query_counts)} queries"
        )

    def test_recipe_list_performance(self):
        self.measure("Anonymous")

        self.client.force_authenticate(user=self.voters[0])
        self.measure("Authenticated")


    def test_compare_queryset_implementations(self):
        implementations = [
            ("Original", recipe_queryset),
            ("Subqueries", recipe_queryset_subqueries),
  ]

        for label, queryset_factory in implementations:
            with patch(
                "recipes.views.recipe_queryset",
                queryset_factory,
            ):
                # Anonymous request
                self.client.force_authenticate(user=None)
                self.measure(f"{label} — anonymous")

                # Authenticated request
                self.client.force_authenticate(user=self.voters[0])
                self.measure(f"{label} — authenticated")
                
    
    def test_queryset_implementations_return_identical_results(self):
        """Both queryset strategies must preserve API responses."""

        recipe_id = Recipe.objects.first().pk

        urls = [
            "/recipes/",
            "/recipes/?page=2",
            "/recipes/?ordering=-votes_count",
            "/recipes/?ordering=-comments_count",
            "/recipes/?ordering=cooking_time",
            "/recipes/?search=Benchmark",
            (
                "/recipes/?votes__owner__profile="
                f"{self.voters[0].profile.pk}"
            ),
            "/recipes/?ordering=-current_vote_created_at",
            f"/recipes/{recipe_id}/",
        ]

        for user in [None, self.voters[0]]:
            self.client.force_authenticate(user=user)

            for request_url in urls:
                with self.subTest(
                    username=user.username if user else "anonymous",
                    url=request_url,
                ):
                    with patch(
                        "recipes.views.recipe_queryset",
                        recipe_queryset,
                    ):
                        original = self.client.get(request_url)

                    with patch(
                        "recipes.views.recipe_queryset",
                        recipe_queryset_subqueries,
                    ):
                        optimized = self.client.get(request_url)

                    self.assertEqual(
                        original.status_code,
                        200,
                        f"Original failed for {request_url}: "
                        f"{original.content[:300]!r}",
                    )

                    self.assertEqual(
                        optimized.status_code,
                        200,
                        f"Subqueries failed for {request_url}: "
                        f"{optimized.content[:300]!r}",
                    )

                    self.assertEqual(
                        original.data,
                        optimized.data,
                        (
                            f"Response mismatch for {request_url}, "
                            f"user={user}"
                        ),
                    )

        # def test_queryset_implementations_return_identical_results(self):
        """Both query strategies must preserve API responses."""

        urls = [
            "/recipes/",
            "/recipes/?page=2",
            "/recipes/?ordering=-votes_count",
            "/recipes/?ordering=-comments_count",
            "/recipes/?ordering=cooking_time",
            "/recipes/?search=Benchmark",
            "/recipes/?votes__owner__profile=",
            f"{self.voters[0].profile.pk}",
            "/recipes/?ordering=-current_vote_created_at",
            f"/recipes/{Recipe.objects.first().pk}/",
        ]

        users = [None, self.voters[0]]

        for user in users:
            self.client.force_authenticate(user=user)

            for url in urls:
                with self.subTest(user=user, url=url):
                    with patch(
                        "recipes.views.recipe_queryset",
                        recipe_queryset,
                    ):
                        original = self.client.get(url)

                with patch(
                    "recipes.views.recipe_queryset",
                    recipe_queryset_subqueries,
                ):
                    optimized = self.client.get(url)

                
                # Both endpoints must return a successful response.
                self.assertEqual(
                    original.status_code,
                    200,
                    f"Original queryset failed for {url}: "
                    f"{original.content[:300]!r}",
                )

                self.assertEqual(
                    optimized.status_code,
                    200,
                    f"Optimized queryset failed for {url}: "
                    f"{optimized.content[:300]!r}",
                )

                # Compare the complete DRF response payloads.
                self.assertEqual(
                    original.data,
                    optimized.data,
                    f"Response mismatch for {url}, user={user}",
                )

                
                self.assertEqual(
                    original.status_code,
                    optimized.status_code,
                )

                self.assertEqual(
                    original.data,
                    optimized.data,
                    f"Response mismatch for {url}",
                )