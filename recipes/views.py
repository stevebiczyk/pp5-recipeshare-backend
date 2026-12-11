from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, permissions

from pp5_backend_sb.permissions import IsOwnerOrReadOnly

from .ordering import StableOrderingFilter
from .querysets import recipe_queryset
from .serializers import RecipeSerializer


class RecipeList(generics.ListCreateAPIView):
    """
    List recipes or create a post if logged in
    The perform_create method associates the post with the logged in user.
    """
    serializer_class = RecipeSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]
    filter_backends = [
        StableOrderingFilter,
        filters.SearchFilter,
        DjangoFilterBackend,
    ]
    filterset_fields = [
        'owner__followed__owner__profile',
        'votes__owner__profile',
        'owner__profile',
        'category',
        'difficulty_level',
    ]
    search_fields = [
        'owner__username',
        'title',
        'difficulty_level',
        'category',
        'ingredients',
    ]
    ordering_fields = [
        'votes_count',
        'comments_count',
        'current_vote_created_at',
        'cooking_time',
        'created_at',
    ]

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def get_queryset(self):
        return recipe_queryset(self.request.user)


class RecipeDetail(generics.RetrieveUpdateDestroyAPIView):
    """
    Retrieve a recipe and edit or delete it if you own it.
    """
    serializer_class = RecipeSerializer
    permission_classes = [IsOwnerOrReadOnly]
    def get_queryset(self):
        return recipe_queryset(self.request.user)
