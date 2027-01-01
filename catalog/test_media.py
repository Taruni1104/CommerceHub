from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient
from catalog.models import Product, Category, ProductImage

class PublicMediaTests(TransactionTestCase):
    def test_validated_image_is_canonical_and_served_in_production(self):
        directory=TemporaryDirectory();self.addCleanup(directory.cleanup)
        with override_settings(MEDIA_ROOT=directory.name,DEBUG=False):
            admin=get_user_model().objects.create_user(username="mediaadmin",email="admin@example.test",password="StrongPass!123",role="admin")
            product=Product.objects.create(name="Image",sku="MEDIA-1",category=Category.objects.create(name="Images",slug="images"),price=1)
            buffer=BytesIO();Image.new("RGB",(12,12),"red").save(buffer,format="PNG")
            client=APIClient();client.force_authenticate(admin)
            upload=SimpleUploadedFile("user-name.png",buffer.getvalue(),content_type="image/png")
            response=client.post("/api/product-images/",{"product":product.id,"image":upload,"alt_text":"Test"},format="multipart")
            self.assertEqual(response.status_code,201,response.data)
            image=ProductImage.objects.get(product=product)
            self.assertRegex(image.image.name,r"^products/[a-f0-9]{32}\.png$")
            response=APIClient().get(image.image.url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response["Content-Type"],"image/png")
            self.assertEqual(response["X-Content-Type-Options"],"nosniff")
            response.close()
            product.active=False;product.save()
            self.assertEqual(APIClient().get(image.image.url).status_code,404)
            self.assertEqual(APIClient().get("/media/products/unregistered.png").status_code,404)
