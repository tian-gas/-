from ninja.security import APIKeyHeader
# from django.conf import settings
#医生身份令牌验证
class TokenAuth(APIKeyHeader):
    param_name = "Token"  # 指定从请求头的 "Token" 字段获取密钥

    def authenticate(self, request, key):
        print(f"[DEBUG] 接收到的Token是: {key}")
        valid_tokens = {"doctor_token_123":{'user_id':1,'name':"李医生"},
                        "doctor_token_456":{'user_id':2,'name':"张医生"}
                }
        if key in valid_tokens:
            user_info = valid_tokens[key]
            print("认证成功！")
            return user_info # 认证成功
        print("认证失败！")
        return None  # 认证失败