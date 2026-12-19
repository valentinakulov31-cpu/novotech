from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Product
from shop.services.catalog_ranking import first_visit, increment_views
from shop.services.catalog_visibility import public_group_tree_nodes


class CatalogViewEvent(APIView):
    kind = None
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=None, responses={204: None})
    def post(self, request, pk):
        if self.kind == "products":
            visible = Product.objects.visible().filter(pk=pk).exists()
        else:
            visible = any(node.pk == pk for node in public_group_tree_nodes())
        if not visible:
            return Response(status=404)
        if first_visit(request, self.kind, pk):
            increment_views(self.kind, pk)
        return Response(status=204)
