from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.serializers import InquiryCreateSerializer, InquirySerializer
from shop.services.mail_queue import enqueue_notifications
from shop.view_transport_helpers import create_instance_from_request


@extend_schema(
    tags=['inquiries'],
    request=InquiryCreateSerializer,
    responses={201: InquirySerializer},
)
class InquiryCreateView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        with transaction.atomic():
            inquiry = create_instance_from_request(InquiryCreateSerializer, request)
            enqueue_notifications(inquiry=inquiry)
        return Response(InquirySerializer(inquiry).data, status=status.HTTP_201_CREATED)
