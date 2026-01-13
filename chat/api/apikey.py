from ninja import Router

apikey_router = Router(tags=["apikey"])


from chat.models import APIKey

def check_api_key(request):
    api_key = request.META.get('HTTP_API_KEY')
    api_key_obj = APIKey.objects.filter(key=api_key, is_deleted=False).first()
    if api_key_obj:
        return True
    return False
