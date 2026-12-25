from rest_framework.routers import DefaultRouter

from apps.interests.views import InterestViewSet

router = DefaultRouter()
router.register("interests", InterestViewSet, basename="interest")

urlpatterns = router.urls
