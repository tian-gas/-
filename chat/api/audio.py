import os
import uuid
from django.conf import settings
from ninja import NinjaAPI, File
from ninja.files import UploadedFile
from django.http import HttpResponse

# 创建Ninja API实例
audio_api = NinjaAPI(title="音频上传API")

@audio_api.post("/upload-audio/")
def upload_audio(request, file: UploadedFile = File(...)):
    """
    上传音频文件并保存到指定位置
    """
    # 验证文件大小
    if file.size > settings.MAX_AUDIO_FILE_SIZE:
        return {
            "success": False,
            "error": f"文件过大，最大允许大小为{settings.MAX_AUDIO_FILE_SIZE/(1024*1024)}MB"
        }
    
    # 验证文件格式
    file_ext = os.path.splitext(file.name)[1].lower()
    if file_ext not in settings.ALLOWED_AUDIO_EXTENSIONS:
        return {
            "success": False,
            "error": f"不支持的文件格式:{file_ext}，允许的格式为: {', '.join(settings.ALLOWED_AUDIO_EXTENSIONS)}"
        }
    
    # 生成唯一文件名，避免冲突
    unique_filename = f"{uuid.uuid4()}{file_ext}"
    file_path = os.path.join(settings.AUDIO_UPLOAD_DIR, unique_filename)
    
    # 保存文件
    try:
        with open(file_path, 'wb+') as destination:
            for chunk in file.chunks():
                destination.write(chunk)
        
        # 构建文件访问URL
        file_url = f"{settings.MEDIA_URL}audio/{unique_filename}"
        
        return {
            "success": True,
            "original_name": file.name,
            "saved_name": unique_filename,
            "file_path": file_path,
            "file_url": file_url,
            "file_size": file.size
        }
        
    except Exception as e:
        return {
            "success": False,
            "error": f"文件保存失败: {str(e)}"
        }
    