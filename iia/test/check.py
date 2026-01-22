# debug_foreign_keys.py
import os
import sys

# 步骤1和4：添加项目根目录到Python路径
# 假设你的脚本位于 `~/chatapi/iia/test/check.py`，项目根目录就是 `~/chatapi`
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, project_root)

# 步骤2：设置Django配置模块的环境变量
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "chatapi.settings")

# 步骤3：配置Django
import django
django.setup()

from iia.models import RecordingFile, RoundRecord, PatientInformation

def diagnose_foreign_key_issues(specific_file_id=None):
    """
    诊断外键约束问题的诊断脚本
    
    Args:
        specific_file_id: 可选的特定文件ID，用于针对性诊断
    """
    print("=" * 60)
    print("外键约束问题诊断报告")
    print("=" * 60)
    
    # 1. 基础统计信息
    print("\n1. 📊 数据库记录统计:")
    print(f"   录音文件记录数: {RecordingFile.objects.count()}")
    print(f"   查房记录记录数: {RoundRecord.objects.count()}")
    print(f"   患者信息记录数: {PatientInformation.objects.count()}")
    
    # 2. 检查特定问题文件（如果提供了file_id）
    if specific_file_id:
        print(f"\n2. 🔍 针对文件ID '{specific_file_id}' 的详细检查:")
        
        try:
            # 检查录音文件是否存在
            recording_file = RecordingFile.objects.get(file_id=specific_file_id)
            print(f"   ✅ 录音文件存在: {recording_file.original_name}")
            
            # 检查是否有相关的RoundRecord记录
            related_records = RoundRecord.objects.filter(
                recording_file__file_id=specific_file_id
            )
            print(f"   关联的查房记录数: {related_records.count()}")
            
            # 显示关联记录的详细信息
            for i, record in enumerate(related_records, 1):
                print(f"   {i}. 记录ID: {record.record_id}, 状态: {record.process_status}")
                
        except RecordingFile.DoesNotExist:
            print(f"   ❌ 错误: 文件ID '{specific_file_id}' 在RecordingFile中不存在!")
            return False
    
    # 3. 检查模型配置
    print("\n3. ⚙️ 模型配置检查:")
    
    # 检查外键字段配置
    recording_file_field = RoundRecord._meta.get_field('recording_file')
    print(f"   recording_file 外键配置:")
    print(f"   - 关联模型: {recording_file_field.related_model}")
    print(f"   - on_delete: {recording_file_field.remote_field.on_delete}")
    print(f"   - null允许: {recording_file_field.null}, blank允许: {recording_file_field.blank}")
    
    patient_field = RoundRecord._meta.get_field('patient')
    print(f"   patient 外键配置:")
    print(f"   - 关联模型: {patient_field.related_model}")
    print(f"   - on_delete: {patient_field.remote_field.on_delete}")
    
    # 4. 检查最近的文件记录
    print("\n4. 📋 最近5个录音文件记录:")
    recent_files = RecordingFile.objects.all().order_by('-created_at')[:5]
    for i, file in enumerate(recent_files, 1):
        print(f"   {i}. ID: {file.file_id}, 名称: {file.original_name}, 状态: {file.upload_status}")
    
    # 5. 数据完整性建议
    print("\n5. 💡 诊断建议:")
    if RecordingFile.objects.count() == 0:
        print("   ⚠️  数据库中没有录音文件记录，请检查文件上传流程")
    else:
        print("   ✅ 数据库中有录音文件记录")
    
    return True

def check_specific_issue():
    """检查您遇到的特定问题"""
    problem_file_id = "rec_6538fcb982974169b5ed"  # 替换为实际出错的file_id
    
    print("\n" + "=" * 60)
    print("特定问题诊断")
    print("=" * 60)
    
    try:
        # 检查问题文件是否存在
        recording_file = RecordingFile.objects.get(file_id=problem_file_id)
        print(f"✅ 录音文件 {problem_file_id} 存在: {recording_file.original_name}")
        
        # 检查是否已经有RoundRecord记录
        existing_records = RoundRecord.objects.filter(
            recording_file__file_id=problem_file_id
        )
        print(f"📝 现有关联记录数: {existing_records.count()}")
        
        # 尝试模拟创建记录（不实际保存）
        from django.db import transaction
        try:
            with transaction.atomic():
                test_record = RoundRecord(
                    recording_file=recording_file,
                    asr_text="测试文本",
                    process_status='completed'
                )
                # 不实际保存，只是验证
                test_record.full_clean()  # 验证模型字段
                print("✅ 模型验证通过，可以创建记录")
        except Exception as e:
            print(f"❌ 模型验证失败: {e}")
            
    except RecordingFile.DoesNotExist:
        print(f"❌ 关键问题: 文件 {problem_file_id} 不存在!")
        print("   请检查:")
        print("   1. 文件上传是否成功完成")
        print("   2. 数据库迁移是否完整")
        print("   3. 是否有数据同步问题")

if __name__ == "__main__":
    # 运行基础诊断
    diagnose_foreign_key_issues("rec_6538fcb982974169b5ed")
    
    # 运行特定问题检查
    check_specific_issue()
    
    print("\n" + "=" * 60)
    print("诊断完成！请根据上述输出分析问题原因")
    print("=" * 60)