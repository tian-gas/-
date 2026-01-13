import urllib.parse
from typing import Optional
from channels.db import database_sync_to_async
from django.contrib.auth.models import User
from chat.models import APIKey
from ninja_jwt.authentication import JWTAuth
from ninja_jwt.exceptions import TokenError, InvalidToken
from rest_framework_simplejwt.tokens import AccessToken

class JWTAuthMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        # 提取查询字符串并解析
        query_string = scope.get("query_string", b"") or b""
        query_string = query_string.decode("utf-8", errors="ignore")
        query_params = urllib.parse.parse_qs(query_string)
        
        # 尝试从查询参数中获取JWT令牌
        token = query_params.get("token", [None])[0] if isinstance(query_params, dict) else None
        # 如果没有从查询参数中获取到令牌，尝试从headers中获取
        if not token:
            headers = {key.decode(): value.decode() for key, value in scope.get("headers", [])}
            auth_header = headers.get("authorization", "").split()
            if len(auth_header) == 2 and auth_header[0].lower() == "bearer":
                token = auth_header[1]
        
        if token:
            try:
                # 调用中间件类中的 get_validated_token 方法验证令牌
                validated_token = self.get_validated_token(token)
                # 获取用户
                user = await self.get_user(validated_token)
                if user:
                    scope["user"] = user
                else:
                    scope["user"] = None
            except (TokenError, InvalidToken) as e:
                # 记录错误日志
                print(f"JWT validation failed: {e}")
                scope["user"] = None
            except Exception as e:
                # 记录未知错误
                print(f"Unexpected error during JWT validation: {e}")
                scope["user"] = None
        else:
            scope["user"] = None
        
        return await self.inner(scope, receive, send)
    
    def get_validated_token(self, token):
        """
        验证 JWT 并返回经过验证的令牌对象
        """
        try:
            # 使用 rest_framework_simplejwt 提供的 AccessToken 类验证 token
            validated_token = AccessToken(token)
            # 验证令牌
            validated_token.verify()
            return validated_token
        except (InvalidToken, TokenError) as e:
            # 捕获无效 token 的异常
            print(f"Invalid token: {e}")
            raise e
        except Exception as e:
            # 捕获其他异常
            print(f"Unexpected error: {e}")
            raise e
    
    @database_sync_to_async
    def get_user(self, validated_token):
        """
        从经过验证的令牌中获取用户
        """
        from django.contrib.auth import get_user_model
        User = get_user_model()
        user_id = validated_token.get('user_id')
        try:
            return User.objects.get(id=user_id)
        except User.DoesNotExist:
            return None
    
# class ApiKeyAuthMiddleware:
#     def __init__(self, inner):
#         self.inner = inner

#     async def __call__(self, scope, receive, send):
#         query_string = scope.get("query_string", b"").decode()
#         query_params = urllib.parse.parse_qs(query_string)
#         api_key = query_params.get("api_key", [None])[0]
#         if api_key:
#             user = await self.get_user_by_api_key(api_key=api_key)
#             if user:
#                 scope["user"] = user
#             else:
#                 scope["user"] = None
#         else:
#             scope["user"] = None
#         return await self.inner(scope, receive, send)

#     @database_sync_to_async
#     def get_user_by_api_key(self, api_key: str) -> Optional[User]:
#         api_key_obj = APIKey.objects.filter(key=api_key, is_deleted=False).first()
#         if api_key_obj:
#             return api_key_obj.user
#         return None