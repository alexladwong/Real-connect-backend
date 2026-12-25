from rest_framework import viewsets
from rest_framework.permissions import AllowAny

from apps.interests.models import Interest
from apps.interests.serializers import InterestSerializer


class InterestViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Interest.objects.filter(is_active=True)
    serializer_class = InterestSerializer
    permission_classes = [AllowAny]
    pagination_class = None
    filterset_fields = ["category"]
    search_fields = ["name"]
