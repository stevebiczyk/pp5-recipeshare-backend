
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
