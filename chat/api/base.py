import os
import uuid
import json
from datetime import datetime
from ninja import Query, File
from ninja.errors import HttpError
from django.conf import settings as django_settings
from django.db.models import Q
from chat.models import MedicalRecord
from chat.schemas import PaginatedResponse, Pagination, RecordOutSchema
from typing import Optional

from ninja_extra import NinjaExtraAPI
from ninja_jwt.controller import NinjaJWTDefaultController
from ninja_jwt.authentication import JWTAuth
from ninja.files import UploadedFile

from .apikey import apikey_router
from .ai_chat import router as ai_chat_router
from iia.api import iia as iia_router
from ..consumers import connected_websockets


ninja_api = NinjaExtraAPI(docs_url="/docs" if django_settings.DEBUG else None)
ninja_api.register_controllers(NinjaJWTDefaultController)

ninja_api.add_router("/apikey", apikey_router)
ninja_api.add_router("/chat", ai_chat_router)
ninja_api.add_router("/iia", iia_router)



@ninja_api.get("/user", auth=JWTAuth())
def user(request):
    return {"user": request.user.username}

@ninja_api.get("/record", auth=JWTAuth(), response=PaginatedResponse)
def media_record(
    request,
    date: Optional[str] = None,
    search: Optional[str] = None,
    pagination: Pagination = Query(...),  # 分页参数
):
    user = request.auth
    
    # 构建基础查询集
    queryset = MedicalRecord.objects.filter(doctor=user)
    if date:
        try:
            date_obj = datetime.strptime(date, "%Y-%m-%d").date()
            queryset = queryset.filter(created_at__date=date_obj)
        except ValueError:
            pass  # 或者可以返回错误响应
    
    # 如果有搜索参数，进行搜索
    if search:
        queryset = queryset.filter(
            Q(patient_id__icontains=search) |
            Q(name__icontains=search) | 
            Q(gender__icontains=search) |
            Q(idcard__icontains=search) |
            Q(phone__icontains=search)
            # 添加其他需要搜索的字段
        )
    total = queryset.count()
    offset = (pagination.page - 1) * pagination.page_size
    items = queryset.order_by("-created_at")[offset:offset + pagination.page_size]
    return {
        "data": items,
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
        "total_pages": (total + pagination.page_size - 1) // pagination.page_size
    }

@ninja_api.post("/record/{id}", auth=JWTAuth(), response=RecordOutSchema)
def update_media_record(
    request,
    id: int,
):
    user = request.auth

    payload = json.loads(request.body)
    print(payload)
    
    obj = MedicalRecord.objects.filter(id=id, doctor_id=user.id).first()
    obj.medical_record = payload
    obj.save()
    return obj

@ninja_api.get("/healthy")
def healthy(request):
    try:
        # 检查WebSocket连接
        websocket_status = check_websocket_connection()
        print("websocket_status",websocket_status)

        # 调用POST接口
        post_status = mock_post_interface()
        print("post_status",post_status)

        # 如果两个检查都通过
        if websocket_status and post_status:
            return {"result": True}
        else:
            errors = []
            if not websocket_status:
                errors.append("WebSocket连接失败")
            if not post_status:
                errors.append("POST接口调用失败")
            if errors:
                return {"result": False, "error": "; ".join(errors)}
            else:
                return {"result": False, "error": "未知错误"}
    except Exception as e:
        return {"result": False, "error": "异常"}
    
def check_websocket_connection():
    print("connected_websockets",connected_websockets)
    if connected_websockets:
        return True
    else:
        return False

def mock_post_interface():
    # api_url = "https://api"
    # # 准备要发送的数据
    # data = {
    #     "input": "测试输入。",
    #     "parameters": {
    #         "model_version": "1.0",
    #         "feature_flags": ["feature1", "feature2"]
    #     }
    # }
    
    # try:
    #     response = requests.post(api_url, json=data)
        
    #     if response.status_code == 200:
    #         result = response.json()
    #         print("调用成功，返回结果：", result)
    #         return True
    #     else:
    #         print("调用失败，状态码：", response.status_code)
    #         return False
    # except requests.RequestException as e:
    #     # 处理请求异常
    #     print("请求异常：", str(e))
    #     return False
    return True

def get_unique_filename(upload_dir, original_name):
    """生成唯一文件名，处理文件重名情况"""
    # 分离文件名和扩展名
    name, ext = os.path.splitext(original_name)
    # 构建完整路径
    full_path = os.path.join(upload_dir, original_name)
    
    # 如果文件已存在，添加时间戳后缀
    counter = 1
    while os.path.exists(full_path):
        # 生成带时间戳和计数器的新文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        new_name = f"{name}_{timestamp}_{counter}{ext}"
        full_path = os.path.join(upload_dir, new_name)
        counter += 1
        
    return full_path
@ninja_api.post("/upload-audio/")
def upload_audio(request, file: UploadedFile = File(...)):
    # 确保上传目录存在
    os.makedirs(django_settings.AUDIO_UPLOAD_DIR, exist_ok=True)
    
    # 验证文件大小
    if file.size > django_settings.MAX_AUDIO_FILE_SIZE:
        raise HttpError(
            status_code=400,
            message=f"文件过大，最大允许大小为{django_settings.MAX_AUDIO_FILE_SIZE/(1024*1024)}MB"
        )
    
    # 验证文件格式
    file_ext = os.path.splitext(file.name)[1].lower()
    if file_ext not in django_settings.ALLOWED_AUDIO_EXTENSIONS:
        raise HttpError(
            status_code=400,
            message=f"不支持的文件格式，允许的格式为: {', '.join(django_settings.ALLOWED_AUDIO_EXTENSIONS)}"
        )
    
    # 获取唯一文件名（保留原文件名，处理冲突）
    destination_path = get_unique_filename(django_settings.AUDIO_UPLOAD_DIR, file.name)
    
    # 保存文件
    try:
        with open(destination_path, 'wb+') as destination:
            # 读取上传文件的内容并写入目标文件
            for chunk in file.chunks():
                destination.write(chunk)
        
        # 构建文件URL
        relative_path = os.path.relpath(destination_path, django_settings.MEDIA_ROOT)
        file_url = f"{django_settings.MEDIA_URL}{relative_path.replace(os.sep, '/')}"
        
        return {
            "success": True,
            "original_name": file.name,
            "saved_name": os.path.basename(destination_path),
            # "file_path": destination_path,
            "file_url": file_url,
            "file_size": file.size
        }
        
    except Exception as e:
        raise HttpError(
            status_code=500,
            message=f"文件保存失败: {str(e)}"
        )