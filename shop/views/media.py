"""
Media views
"""
from pathlib import Path
from uuid import uuid4

from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, extend_schema_view
from django.shortcuts import get_object_or_404

from shop.models import ProductMedia, Product
from shop.serializers import ProductMediaSerializer
from shop.permissions import CatalogWritePermission
from shop.services.media_assets import create_product_media_from_upload
from shop.view_transport_helpers import require_uploaded_file
from shop.services.public_assets import available


@extend_schema(tags=['media'])
@extend_schema_view(
    get=extend_schema(
        summary='List media for a product',
        responses={200: ProductMediaSerializer(many=True)}
    )
)
class ProductMediaListView(ListAPIView):
    """List all media files for a product"""
    serializer_class = ProductMediaSerializer
    permission_classes = [CatalogWritePermission]
    write_permission = "shop.change_product"

    def get_queryset(self):
        product_id = self.kwargs['product_id']
        get_object_or_404(Product.objects.visible().only('pk'), pk=product_id)
        return available(ProductMedia.objects.filter(product_id=product_id).order_by('-is_primary', 'sort_order', 'id'))

    @extend_schema(
        request={'multipart/form-data': {'type': 'object', 'properties': {'file': {'type': 'string', 'format': 'binary'}}}},
        responses={200: ProductMediaSerializer}
    )
    def post(self, request, product_id):
        product = get_object_or_404(Product, id=product_id)
        upload = require_uploaded_file(request)
        if upload.size > 20 * 1024**2:
            raise serializers.ValidationError({"file": "Максимальный размер изображения: 20 МБ."})
        image = serializers.ImageField().run_validation(upload)
        suffix = Path(image.name).suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            raise serializers.ValidationError({"file": "Нужен PNG, JPG, WebP или GIF."})
        upload.name = uuid4().hex + suffix
        media = create_product_media_from_upload(product, upload)

        return Response(ProductMediaSerializer(media).data)
