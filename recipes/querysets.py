
from django.db.models import (
    Count,
    DateTimeField,
    F,
    IntegerField,
    OuterRef,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from comments.models import Comment
from votes.models import Vote

from .models import Recipe


def recipe_queryset(user=None):
    """Return recipes with vote and comment aggregates."""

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
        vote = (
            Vote.objects
            .filter(
                owner=user,
                recipe_id=OuterRef("pk"),
            )
            .order_by()
        )

        queryset = queryset.annotate(
            current_vote_id=Subquery(
                vote.values("id")[:1]
            ),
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

    return queryset.order_by("-created_at", "-pk")
