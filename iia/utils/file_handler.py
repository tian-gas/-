import os
import hashlib
import wave
import subprocess  # 新增subprocess模块使用ffmpeg进行合成音频的MD5值的计算
from django.conf import settings
from django.utils import timezone
from iia.models import RecordingFile, ChunkUpload

def calculate_md5(file_data):
    """计算数据的MD5哈希值 - 安全版本"""
    md5_hash = hashlib.md5()
    if not isinstance(file_data, bytes):
        raise TypeError("file_data 必须是 bytes 类型")
    md5_hash.update(file_data)
    return md5_hash.hexdigest()

def calculate_file_md5(filepath):
    """计算文件的MD5哈希值 - 流式读取避免内存问题"""
    hash_md5 = hashlib.md5()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()

def calculate_md5_with_ffmpeg(file_path):
    """
    使用FFmpeg计算音频文件的MD5哈希值[6](@ref)
    此方法与命令行执行 `ffmpeg -i file.wav -c copy -f md5 -` 效果一致
    
    Args:
        file_path (str): 要计算MD5的音频文件路径
        
    Returns:
        str: 文件的MD5哈希值（32位十六进制字符串）
        
    Raises:
        CalledProcessError: 如果FFmpeg命令执行失败
        FileNotFoundError: 如果系统找不到FFmpeg命令
    """
    # 构建FFmpeg命令[7,8](@ref)
    # -i : 指定输入文件
    # -c copy : 流复制，不重新编码，确保快速且无损
    # -f md5 : 指定输出格式为MD5
    # - : 将MD5结果输出到标准输出而不是文件
    command = ['ffmpeg', '-i', file_path, '-c', 'copy', '-f', 'md5', '-']
    
    try:
        # 执行命令并捕获输出
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        
        # FFmpeg将MD5结果输出到stdout，格式如 "MD5=0cb18815345eb54356adac55f7b82fb3"
        md5_output = result.stdout.strip()
        
        # 从输出中提取MD5值
        if "MD5=" in md5_output:
            md5_hash = md5_output.split("MD5=")[1].strip()
        else:
            # 如果格式不符，尝试直接取最后一行的最后一个单词
            md5_hash = md5_output.split()[-1]
        
        return md5_hash
        
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] FFmpeg命令执行失败，返回码: {e.returncode}")
        print(f"[ERROR] FFmpeg错误信息: {e.stderr}")
        # 降级方案：使用Python原生方法计算
        print("[WARNING] 使用Python原生方法计算MD5作为降级方案")
        return calculate_file_md5(file_path)
    except FileNotFoundError:
        print("[ERROR] 未找到 'ffmpeg' 命令。请确保FFmpeg已安装并添加到系统PATH中")
        # 降级方案：使用Python原生方法计算
        print("[WARNING] 使用Python原生方法计算MD5作为降级方案")
        return calculate_file_md5(file_path)

def ensure_upload_directory():
    """确保上传目录存在"""
    upload_dir = os.path.join(settings.MEDIA_ROOT, 'recordings')
    if not os.path.exists(upload_dir):
        os.makedirs(upload_dir, exist_ok=True)
    return upload_dir

def save_chunk_data(file_md5: str, chunk_index: int, chunk_data: bytes):
    """保存分片数据到数据库"""
    from ..models import ChunkUpload
    
    # 验证分片数据
    if not isinstance(chunk_data, bytes):
        raise TypeError("chunk_data 必须是 bytes 类型")
    
    chunk_md5 = calculate_md5(chunk_data)
    
    chunk_upload, created = ChunkUpload.objects.get_or_create(
        file_md5=file_md5,
        chunk_index=chunk_index,
        defaults={
            'chunk_data': chunk_data,
            'chunk_md5': chunk_md5
        }
    )
    
    if not created:
        chunk_upload.chunk_data = chunk_data
        chunk_upload.chunk_md5 = chunk_md5
        chunk_upload.save()
    
    return chunk_upload

def merge_chunks_to_file(recording_file: RecordingFile):
    """合并所有分片为完整文件 - 修复WAV文件头问题"""
    final_filepath = None
    upload_dir = None
    final_filename = None
    
    try:
        # 参数验证
        if not recording_file.original_name:
            raise ValueError("文件记录中的原始文件名（original_name）不能为空")
        if not recording_file.file_id:
            raise ValueError("文件记录中的ID（file_id）不能为空")
        if not recording_file.file_md5:
            raise ValueError("文件记录中的MD5（file_md5）不能为空")

        # 获取所有分片并按索引排序
        chunks = ChunkUpload.objects.filter(
            file_md5=recording_file.file_md5
        ).order_by('chunk_index', 'id')
        
        if chunks.count() != recording_file.total_chunks:
            raise ValueError(f"分片数量不匹配。期望: {recording_file.total_chunks}, 实际: {chunks.count()}")

        # 生成最终文件路径
        upload_dir = ensure_upload_directory()
        file_extension = os.path.splitext(recording_file.original_name or "")[1]
        if not file_extension:
            file_extension = '.wav'
        
        final_filename = f"{recording_file.file_id}{file_extension}"
        final_filepath = os.path.join(upload_dir, final_filename)

        print(f"[DEBUG] 开始合并文件: {final_filename}")
        print(f"[DEBUG] 期望MD5: {recording_file.file_md5}")
        print(f"[DEBUG] 分片数量: {chunks.count()}")

        # 关键修复：正确处理WAV文件合并
        # 1. 获取第一个分片的WAV参数作为基准
        first_chunk = chunks.first()
        if not first_chunk:
            raise ValueError("未找到任何分片数据")
            
        # 将第一个分片数据写入临时文件以获取参数
        temp_first_path = os.path.join(upload_dir, "temp_first.wav")
        with open(temp_first_path, 'wb') as f:
            chunk_data = first_chunk.chunk_data
            if isinstance(chunk_data, memoryview):
                f.write(chunk_data.tobytes())
            elif isinstance(chunk_data, bytes):
                f.write(chunk_data)
            else:
                f.write(bytes(chunk_data))
        
        # 读取第一个分片的WAV参数
        with wave.open(temp_first_path, 'rb') as first_wav:
            wav_params = first_wav.getparams()
            print(f"[DEBUG] 基准WAV参数: 声道数={wav_params.nchannels}, 采样宽度={wav_params.sampwidth}, 采样率={wav_params.framerate}")
        
        # 清理临时文件
        os.remove(temp_first_path)

        # 2. 创建最终的WAV文件并设置参数
        with wave.open(final_filepath, 'wb') as output_wav:
            output_wav.setparams(wav_params)
            
            # 3. 逐个处理所有分片，只合并音频数据帧
            total_frames = 0
            for index, chunk in enumerate(chunks):
                # 验证分片数据完整性
                chunk_md5_calculated = calculate_md5(chunk.chunk_data)
                if chunk_md5_calculated != chunk.chunk_md5:
                    raise ValueError(f"分片 {index} MD5校验失败: 期望 {chunk.chunk_md5}, 实际 {chunk_md5_calculated}")
                
                # 将分片数据写入临时文件
                temp_chunk_path = os.path.join(upload_dir, f"merge_temp_{index}.wav")
                with open(temp_chunk_path, 'wb') as temp_file:
                    chunk_data = chunk.chunk_data
                    if isinstance(chunk_data, memoryview):
                        temp_file.write(chunk_data.tobytes())
                    elif isinstance(chunk_data, bytes):
                        temp_file.write(chunk_data)
                    else:
                        temp_file.write(bytes(chunk_data))
                
                # 读取分片的音频数据帧并写入合并文件
                with wave.open(temp_chunk_path, 'rb') as chunk_wav:
                    # 验证参数一致性（除帧数外）
                    chunk_params = chunk_wav.getparams()
                    if (chunk_params.nchannels != wav_params.nchannels or 
                        chunk_params.sampwidth != wav_params.sampwidth or 
                        chunk_params.framerate != wav_params.framerate):
                        print(f"[WARNING] 分片 {index} 参数与基准不一致: {chunk_params}")
                    
                    # 读取所有音频帧
                    frames = chunk_wav.readframes(chunk_wav.getnframes())
                    output_wav.writeframes(frames)
                    total_frames += chunk_wav.getnframes()
                
                # 清理临时文件
                os.remove(temp_chunk_path)
                print(f"[DEBUG] 已合并分片 {index}, 帧数: {chunk_wav.getnframes()}")
            
            print(f"[DEBUG] 总合并帧数: {total_frames}")
            print(f"[DEBUG] 预计音频时长: {total_frames / wav_params.framerate:.2f} 秒")

        # 4. 验证合并结果
        actual_file_size = os.path.getsize(final_filepath)
        print(f"[DEBUG] 合并后文件大小: {actual_file_size} 字节")

        # 使用wave模块验证合并文件
        with wave.open(final_filepath, 'rb') as final_wav:
            final_params = final_wav.getparams()
            actual_frames = final_wav.getnframes()
            actual_duration = actual_frames / final_params.framerate
            print(f"[DEBUG] 实际音频参数: 帧数={actual_frames}, 时长={actual_duration:.2f}秒")

        # 关键修改：使用FFmpeg计算MD5，确保与命令行结果一致[6](@ref)
        print(f"[DEBUG] 开始使用FFmpeg计算合并文件的MD5...")
        merged_md5 = calculate_md5_with_ffmpeg(final_filepath)
        print(f"[DEBUG] (FFmpeg) 实际计算MD5: {merged_md5}")

        # MD5校验
        if merged_md5 != recording_file.file_md5:
            # 保存失败的文件用于调试
            failed_merge_path = final_filepath + ".failed"
            os.rename(final_filepath, failed_merge_path)
            
            error_msg = f"""文件MD5校验失败。
期望: {recording_file.file_md5}
实际: {merged_md5}
文件已保存至: {failed_merge_path}
可能原因:
1. 客户端与服务端计算MD5的数据基准不一致
2. 分片数据在传输或存储过程中损坏
3. WAV文件头处理方式不一致
4. 客户端未使用FFmpeg计算原始文件MD5"""
            raise ValueError(error_msg)
        
        # 更新文件记录
        recording_file.file_name = final_filename
        recording_file.file_path = final_filepath
        recording_file.file_size = actual_file_size
        recording_file.upload_status = 'completed'
        recording_file.completed_at = timezone.now()
        recording_file.save()
        
        # 清理分片数据
        chunks_deleted_count = chunks.delete()[0]
        print(f"[DEBUG] 已删除分片数据: {chunks_deleted_count} 条记录")
        
        print(f"[DEBUG] 文件合并成功: {final_filepath}")
        return True
        
    except Exception as e:
        print(f"[ERROR] 合并过程中发生错误: {str(e)}")
        
        # 清理可能创建的临时文件
        if final_filepath and os.path.exists(final_filepath):
            try:
                os.remove(final_filepath)
                print(f"[DEBUG] 已清理临时文件: {final_filepath}")
            except Exception as clean_error:
                print(f"[WARNING] 清理临时文件失败: {str(clean_error)}")
        
        # 清理临时分片文件
        if upload_dir and os.path.exists(upload_dir):
            for temp_file in os.listdir(upload_dir):
                if temp_file.startswith(('temp_', 'merge_temp_')):
                    try:
                        os.remove(os.path.join(upload_dir, temp_file))
                    except Exception as clean_error:
                        print(f"[WARNING] 清理临时文件 {temp_file} 失败: {str(clean_error)}")
        
        recording_file.upload_status = 'failed'
        recording_file.error_message = str(e)
        recording_file.save()
        
        raise ValueError(f"分片合并失败: {str(e)}")