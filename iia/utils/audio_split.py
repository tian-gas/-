import wave
import os

def split_wav_into_parts(input_path, num_parts=5):
    """
    将WAV文件无损分割成指定数量的分片。
    修正版：确保在多声道情况下也能正确分割二进制数据。
    
    Args:
        input_path (str): 原始WAV文件路径。
        num_parts (int): 想要分割成的片数，默认为5。
    """
    with wave.open(input_path, 'rb') as original_file:
        # 获取音频参数
        params = original_file.getparams()  # (nchannels, sampwidth, framerate, nframes, ...)
        nchannels, sampwidth, framerate, total_frames = params[:4]
        
        # 计算每部分应包含的帧数
        frames_per_part = total_frames // num_parts
        # *** 关键修正：计算一帧的字节大小 ***
        # 一帧的字节数 = 声道数 (nchannels) × 每个样本的字节数 (sampwidth)
        frame_bytes = nchannels * sampwidth
        print(f"音频参数: 声道数={nchannels}, 采样宽度={sampwidth}字节, 总帧数={total_frames}")
        print(f"目标分割成 {num_parts} 片, 每片约 {frames_per_part} 帧。")
        print(f"每帧包含 {frame_bytes} 字节。")

        # 分割并保存每个部分
        for i in range(num_parts):
            start_frame = i * frames_per_part
            # 如果是最后一片，则读取所有剩余帧
            end_frame = total_frames if i == num_parts - 1 else (i + 1) * frames_per_part
            
            # 计算需要读取的字节数 = 帧数 × 每帧字节数
            bytes_to_read = (end_frame - start_frame) * frame_bytes
            
            # 设置读取位置
            original_file.setpos(start_frame)
            # 读取当前片的帧数据
            chunk_data = original_file.readframes(end_frame - start_frame) # 读帧
            # 注意：readframes(n) 返回的是 n 帧数据的二进制字节流，其长度应为 n * frame_bytes

            # 构建输出文件名
            base_name = os.path.splitext(input_path)[0]
            output_path = f"{base_name}_part{i+1:02d}.wav"
            
            # 写入新的WAV文件
            with wave.open(output_path, 'wb') as part_file:
                part_file.setparams(params)  # 使用和原始文件完全相同的参数
                part_file.writeframes(chunk_data)
            
            print(f"已创建分片: {output_path} (帧范围: {start_frame} - {end_frame-1})")

# 使用示例
if __name__ == "__main__":
    your_audio_file = "/home/zj/chatapi/media/test_audio/20260115_141433.wav"  # 请替换为您的文件路径
    split_wav_into_parts(your_audio_file, num_parts=2)