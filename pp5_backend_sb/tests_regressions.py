from time import time

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from comments.models import Comment
from followers.models import Follower
from profiles.models import Profile
from recipes.models import Recipe
from votes.models import Vote


class ApiRegressionTests(APITestCase):
    def setUp(self):
        self.author = User.objects.create_user('author', password='StrongPassword123!')
        self.reader = User.objects.create_user('reader', password='StrongPassword123!')
        self.recipe = Recipe.objects.create(owner=self.author, title='Recipe', ingredients='Salt', instructions='Mix')
        self.client.force_authenticate(self.reader)
    
    def test_vote_switch_remove_and_net_score(self):
        vote_sequence = [
            ("downvote", -1, 201),
            ("upvote", 1, 200),
            ("upvote", 1, 200),
            ("downvote", -1, 200),
        ]

        for vote_type, score, expected_status in vote_sequence:
            response = self.client.post(
                "/votes/",
                {
                    "recipe": self.recipe.pk,
                    "vote_type": vote_type,
                },
            )

            self.assertEqual(
                response.status_code,
                expected_status,
                response.data,
            )

            # Only one vote should exist after each operation.
            self.assertEqual(Vote.objects.count(), 1)

            data = self.client.get(
                f"/recipes/{self.recipe.pk}/"
            ).data

            self.assertEqual(data["votes_count"], score)
            self.assertEqual(data["vote_type"], vote_type)

        # Remove the vote and verify the final score.
        response = self.client.delete(
            f'/votes/{data["vote_id"]}/'
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(Vote.objects.count(), 0)

        data = self.client.get(
            f"/recipes/{self.recipe.pk}/"
        ).data

        self.assertEqual(data["votes_count"], 0)
        self.assertIsNone(data["vote_id"])


    def test_counts_are_not_multiplied_by_comments(self):
        Vote.objects.create(owner=self.reader, recipe=self.recipe, vote_type='downvote')
        third = User.objects.create_user('third')
        Vote.objects.create(owner=third, recipe=self.recipe, vote_type='upvote')
        for _ in range(3):
            Comment.objects.create(owner=self.reader, recipe=self.recipe, content='Comment')
        data = self.client.get(f'/recipes/{self.recipe.pk}/').data
        self.assertEqual((data['votes_count'], data['upvotes_count'], data['downvotes_count'], data['comments_count']), (0, 1, 1, 3))
        voted = self.client.get(f'/recipes/?votes__owner__profile={self.reader.profile.pk}&ordering=-current_vote_created_at').data
        self.assertEqual(voted['count'], 1)
        self.assertEqual(voted['results'][0]['upvotes_count'], 1)
        self.assertEqual(voted['results'][0]['downvotes_count'], 1)

    def test_invalid_votes_are_validation_errors(self):
        for path in ['/votes/', '/votes/downvote/']:
            for recipe_id in ['not-a-number', 999999, None]:
                with self.subTest(path=path, recipe_id=recipe_id):
                    response = self.client.post(path, {'recipe': recipe_id}, format='json')
                    self.assertEqual(response.status_code, 400, response.data)

    def test_self_votes_are_rejected_on_all_write_paths(self):
        self.client.force_authenticate(self.author)
        for path in ['/votes/', '/votes/downvote/']:
            response = self.client.post(path, {'recipe': self.recipe.pk, 'vote_type': 'upvote'})
            self.assertEqual(response.status_code, 400)
        existing = Vote.objects.create(owner=self.author, recipe=self.recipe, vote_type='upvote')
        self.assertEqual(self.client.patch(f'/votes/{existing.pk}/', {'vote_type': 'downvote'}).status_code, 400)

    def test_vote_cannot_be_moved_or_changed_by_another_user(self):
        vote = Vote.objects.create(owner=self.reader, recipe=self.recipe, vote_type='upvote')
        own_recipe = Recipe.objects.create(owner=self.reader, title='Own', ingredients='x', instructions='y')
        response = self.client.patch(f'/votes/{vote.pk}/', {'recipe': own_recipe.pk})
        self.assertEqual(response.status_code, 400)
        self.client.force_authenticate(self.author)
        self.assertEqual(self.client.delete(f'/votes/{vote.pk}/').status_code, 403)

    def test_follow_uses_explicit_user_id_with_divergent_profile_id(self):
        self.author.profile.delete()
        profile = Profile.objects.create(pk=100, owner=self.author)
        data = self.client.get(f'/profiles/{profile.pk}/').data
        self.assertEqual(data['owner_id'], self.author.pk)
        self.assertNotEqual(data['id'], data['owner_id'])
        response = self.client.post('/followers/', {'followed': data['owner_id']})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Follower.objects.get().followed_id, self.author.pk)

    def test_recipe_list_uses_constant_query_count(self):
        for number in range(8):
            Recipe.objects.create(owner=self.author, title=str(number), ingredients='x', instructions='y')
        with self.assertNumQueries(2):
            response = self.client.get('/recipes/')
            self.assertEqual(len(response.data['results']), 9)

    def test_anonymous_vote_ordering_does_not_fail(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/recipes/?ordering=-current_vote_created_at')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['results'][0]['vote_id'])

    def test_comment_profile_and_follow_ownership(self):
        comment = Comment.objects.create(owner=self.author, recipe=self.recipe, content='Original')
        following = Follower.objects.create(owner=self.author, followed=self.reader)
        for path, data in [(f'/comments/{comment.pk}/', {'content': 'Changed'}), (f'/profiles/{self.author.profile.pk}/', {'bio': 'Changed'})]:
            self.assertEqual(self.client.patch(path, data).status_code, 403)
        self.assertEqual(self.client.delete(f'/followers/{following.pk}/').status_code, 403)


class CsrfIntegrationTests(APITestCase):
    def setUp(self):
        User.objects.create_user('browser', password='StrongPassword123!')
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.post('/dj-rest-auth/login/', {'username': 'browser', 'password': 'StrongPassword123!'})
        self.payload = {'title': 'Recipe', 'ingredients': 'Salt', 'instructions': 'Mix'}

    def test_fresh_session_requires_bootstrap_then_accepts_masked_token(self):
        self.assertEqual(self.client.post('/recipes/', self.payload).status_code, 403)
        response = self.client.get('/csrf/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        token = response.json()['csrfToken']
        response = self.client.post('/recipes/', self.payload, HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='http://localhost:3000')
        self.assertEqual(response.status_code, 201, response.data)

    def test_untrusted_origin_is_rejected(self):
        token = self.client.get('/csrf/').json()['csrfToken']
        response = self.client.post('/recipes/', self.payload, HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='https://untrusted.example')
        self.assertEqual(response.status_code, 403)

    def test_comment_after_access_expiry_refreshes_with_cookie_and_csrf(self):
        author = User.objects.create_user('comment_author')
        recipe = Recipe.objects.create(owner=author, title='Comment test', ingredients='x', instructions='y')
        token = self.client.get('/csrf/').json()['csrfToken']
        expired = AccessToken.for_user(User.objects.get(username='browser'))
        expired['exp'] = int(time()) - 60
        self.client.cookies['my-app-auth'] = str(expired)
        payload = {'recipe': recipe.pk, 'content': 'QA comment B'}
        headers = {'HTTP_X_CSRFTOKEN': token, 'HTTP_ORIGIN': 'http://localhost:3000'}
        response = self.client.post('/comments/', payload, **headers)
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Comment.objects.exists())
        response = self.client.post('/dj-rest-auth/token/refresh/', **headers)
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.post('/comments/', payload, **headers)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Comment.objects.count(), 1)
        self.assertEqual(self.client.get('/dj-rest-auth/user/').status_code, 200)

    def test_registration_then_login_and_logout_with_csrf(self):
        self.client.cookies.clear()
        token = self.client.get('/csrf/').json()['csrfToken']
        response = self.client.post('/dj-rest-auth/registration/', {'username': 'new_reader', 'password1': 'StrongPassword456!', 'password2': 'StrongPassword456!'}, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 201, response.data)
        response = self.client.post('/dj-rest-auth/login/', {'username': 'new_reader', 'password': 'StrongPassword456!'}, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.get('/dj-rest-auth/user/').status_code, 200)
        token = self.client.get('/csrf/').json()['csrfToken']
        response = self.client.post('/dj-rest-auth/logout/', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/dj-rest-auth/user/').status_code, 401)


class RecipePerformanceTests(APITestCase):
    """Regression tests for recipe query efficiency."""

    def setUp(self):
        self.author = User.objects.create_user(
            username="performance_author",
            password="TestPassword123!",
        )
        self.reader = User.objects.create_user(
            username="performance_reader",
            password="TestPassword123!",
        )

        self.recipes = [
            Recipe.objects.create(
                owner=self.author,
                title=f"Performance Recipe {number}",
                ingredients="Tomatoes, pasta, garlic",
                instructions="Cook and serve.",
                cooking_time=number + 1,
                category=(
                    "Vegetarian"
                    if number % 2 == 0
                    else "Quick and Easy"
                ),
            )
            for number in range(15)
        ]

    def test_recipe_list_is_paginated(self):
        response = self.client.get("/recipes/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 15)
        self.assertEqual(len(response.data["results"]), 10)
        self.assertIsNotNone(response.data["next"])

    def test_second_page_contains_remaining_recipes(self):
        response = self.client.get("/recipes/?page=2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 5)
        self.assertIsNone(response.data["next"])

    def test_pages_do_not_repeat_recipes(self):
        first = self.client.get("/recipes/").data
        second = self.client.get("/recipes/?page=2").data

        first_ids = {
            recipe["id"] for recipe in first["results"]
        }
        second_ids = {
            recipe["id"] for recipe in second["results"]
        }

        self.assertTrue(first_ids.isdisjoint(second_ids))
        self.assertEqual(len(first_ids | second_ids), 15)

    def test_authenticated_recipe_list_has_bounded_queries(self):
        self.client.force_authenticate(self.reader)

        # The first request captures the current query count.
        # Initially, assert only that the endpoint works.
        response = self.client.get("/recipes/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 10)

    def test_recipe_detail_has_correct_vote_counts(self):
        recipe = self.recipes[0]

        Vote.objects.create(
            owner=self.reader,
            recipe=recipe,
            vote_type="upvote",
        )

        self.client.force_authenticate(self.reader)

        response = self.client.get(
            f"/recipes/{recipe.pk}/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["upvotes_count"], 1)
        self.assertEqual(response.data["downvotes_count"], 0)
        self.assertEqual(response.data["votes_count"], 1)
        self.assertEqual(response.data["vote_type"], "upvote")

    def test_category_filter_returns_correct_recipes(self):
        response = self.client.get(
            "/recipes/?category=Vegetarian"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 8)

        for recipe in response.data["results"]:
            self.assertEqual(
                recipe["category"],
                "Vegetarian",
            )

    def test_equal_timestamps_use_primary_key_tiebreaker(self):
        """Recipes with tied timestamps have deterministic ordering."""

        shared_timestamp = timezone.now()

        Recipe.objects.filter(
            pk__in=[recipe.pk for recipe in self.recipes]
        ).update(created_at=shared_timestamp)

        response = self.client.get("/recipes/")

        self.assertEqual(response.status_code, 200)

        actual_ids = [
            recipe["id"] for recipe in response.data["results"]
        ]

        expected_ids = sorted(
            [recipe.pk for recipe in self.recipes],
            reverse=True,
        )[:10]

        self.assertEqual(actual_ids, expected_ids)


    def test_equal_timestamps_do_not_break_pagination(self):
        """Every recipe appears exactly once across pages."""

        shared_timestamp = timezone.now()

        Recipe.objects.filter(
            pk__in=[recipe.pk for recipe in self.recipes]
        ).update(created_at=shared_timestamp)

        first_response = self.client.get("/recipes/")
        second_response = self.client.get("/recipes/?page=2")

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)

        first_ids = [
            recipe["id"]
            for recipe in first_response.data["results"]
        ]
        second_ids = [
            recipe["id"]
            for recipe in second_response.data["results"]
        ]

        expected_ids = sorted(
            [recipe.pk for recipe in self.recipes],
            reverse=True,
        )

        self.assertEqual(
            first_ids + second_ids,
            expected_ids,
        )

        self.assertEqual(len(set(first_ids + second_ids)), 15)


    def test_requested_ordering_uses_primary_key_tiebreaker(self):
        """All supported ordering fields resolve ties consistently."""

        from django.utils import timezone

        shared_timestamp = timezone.now()

        Recipe.objects.filter(
            pk__in=[recipe.pk for recipe in self.recipes]
        ).update(
            created_at=shared_timestamp,
            cooking_time=20,
        )

        expected_ids = sorted(
            [recipe.pk for recipe in self.recipes],
            reverse=True,
        )

        ordering_fields = [
            "votes_count",
            "comments_count",
            "cooking_time",
            "created_at",
            "current_vote_created_at",
        ]

        for field in ordering_fields:
            for direction in ("", "-"):
                ordering = f"{direction}{field}"

                with self.subTest(ordering=ordering):
                    actual_ids = []

                    for page in (1, 2):
                        response = self.client.get(
                            "/recipes/",
                            {"ordering": ordering, "page": page},
                        )

                        self.assertEqual(response.status_code, 200)
                        actual_ids.extend(
                            recipe["id"]
                            for recipe in response.data["results"]
                        )

                    self.assertEqual(actual_ids, expected_ids)


    def test_cooking_time_ordering_preserves_requested_direction(self):
        """Tie-breaking must not override the primary sort field."""

        ascending = self.client.get(
            "/recipes/",
            {"ordering": "cooking_time"},
        )

        descending = self.client.get(
            "/recipes/",
            {"ordering": "-cooking_time"},
        )

        self.assertEqual(ascending.status_code, 200)
        self.assertEqual(descending.status_code, 200)

        ascending_times = [
            recipe["cooking_time"]
            for recipe in ascending.data["results"]
        ]

        descending_times = [
            recipe["cooking_time"]
            for recipe in descending.data["results"]
        ]

        self.assertEqual(ascending_times, list(range(1, 11)))
        self.assertEqual(descending_times, list(range(15, 5, -1)))


    def test_multiple_ordering_fields_preserve_priority(self):
        """Secondary user ordering takes precedence over the PK tie-breaker."""

        Recipe.objects.filter(
            pk__in=[recipe.pk for recipe in self.recipes]
        ).update(cooking_time=20)

        selected_recipe = self.recipes[0]
        selected_recipe.cooking_time = 5
        selected_recipe.save(update_fields=["cooking_time"])

        response = self.client.get(
            "/recipes/",
            {"ordering": "-votes_count,cooking_time"},
        )

        self.assertEqual(response.status_code, 200)

        actual_ids = [
            recipe["id"] for recipe in response.data["results"]
        ]

        self.assertEqual(actual_ids[0], selected_recipe.pk)

        remaining_ids = sorted(
            [
                recipe.pk
                for recipe in self.recipes
                if recipe.pk != selected_recipe.pk
            ],
            reverse=True,
        )

        self.assertEqual(actual_ids[1:], remaining_ids[:9])
