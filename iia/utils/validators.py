#数据验证函数
import os


def validate_upload_headers(headers):
    """验证上传请求的头信息"""
    required_headers = ['Chunk-Index', 'Chunk-Total', 'File-Name', 'File-MD5']
    
    for header in required_headers:
        if header not in headers:
            return False, f"缺少必要的请求头: {header}"
    
    try:
        chunk_index = int(headers['Chunk-Index'])
        chunk_total = int(headers['Chunk-Total'])
        
        if chunk_index < 0 or chunk_total <= 0:
            return False, "分片参数错误"
            
    except ValueError:
        return False, "分片参数格式错误"
    
    file_name = headers['File-Name'].strip()
    file_md5 = headers['File-MD5'].strip()
    
    if not file_name or not file_md5:
        return False, "文件名或MD5不能为空"
    
    if len(file_md5) != 32:
        return False, "MD5格式错误"
    
    return True, "验证通过"

def validate_file_extension(filename):
    """验证文件扩展名"""
    allowed_extensions = ['.wav', '.mp3', '.m4a', '.amr']
    file_ext = os.path.splitext(filename)[1].lower()
    
    if file_ext not in allowed_extensions:
        return False, f"不支持的文件格式: {file_ext}"
    
    return True, "文件格式有效"