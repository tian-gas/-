from django.db import models
from django.utils import timezone
from django.db.models import QuerySet
import uuid
# Create your models here.


# Create your models here.
#患者信息数据模型
class PatientInformation(models.Model):
    """患者基本信息模型"""
    
    GENDER_CHOICES = [
        ('M', '男'),
        ('F', '女'),
        ('O', '其他'),
    ]
    
    # 主键使用更规范的命名
    patient_id= models.CharField(
        max_length=100, 
        verbose_name="患者ID",
        unique=True,  # 患者ID应该唯一
        primary_key=True  # 明确指定为主键
    )
    
    name = models.CharField(
        max_length=100, 
        verbose_name="姓名",
        db_index=True  # 姓名经常用于查询，添加索引
    )
    
    bed_no = models.CharField( 
        max_length=100, 
        verbose_name="床号",
        blank=True, 
        null=True,
        db_index=True
    )
    
    hospital_no = models.CharField(  
        max_length=100, 
        verbose_name="住院号",
        unique=True,  # 住院号唯一
        db_index=True
    )
    
    gender = models.CharField(
        max_length=1,  # 性别只需要1个字符
        choices=GENDER_CHOICES,
        verbose_name="性别",
        default='O'  # 设置默认值
    )
    
    age = models.PositiveSmallIntegerField(
        verbose_name="年龄",
        default=0,
        blank=True
    )

    department_id = models.CharField(
        max_length=100,
        verbose_name="科室ID",
        unique=True,
        db_index=True,
        null= True
    )

    created_time = models.DateTimeField(
        auto_now_add=True,
        verbose_name="创建时间"
    )
    
    updated_time = models.DateTimeField(
        auto_now=True,
        verbose_name="更新时间"
    )
    
    class Meta:
        verbose_name = "患者信息"
        verbose_name_plural = "患者信息列表"
        ordering = ['bed_no', 'patient_id']  # 默认排序
    
    def __str__(self):
        return f"{self.name} ({self.patient_id})"

class SoftDeleteQuerySet(QuerySet):
    """软删除查询集"""
    def delete(self):
        """软删除 - 批量更新is_deleted字段"""
        return self.update(is_deleted=True, deleted_at=timezone.now())
    
    def active(self):
        """只返回未删除的记录"""
        return self.filter(is_deleted=False)
    
    def deleted(self):
        """只返回已删除的记录"""
        return self.filter(is_deleted=True)

class SoftDeleteManager(models.Manager):
    """软删除管理器"""
    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(is_deleted=False)
    
    def all_with_deleted(self):
        """返回所有记录（包括已删除的）"""
        return SoftDeleteQuerySet(self.model, using=self._db)
    
    def only_deleted(self):
        """只返回已删除的记录"""
        return self.all_with_deleted().deleted()


class RoundRecord(models.Model):
    """查房记录模型"""
    def generate_record_id():
        """生成查房记录的唯一ID"""
        return f"recd_{uuid.uuid4().hex[:20]}"
    
    record_id = models.CharField(
        max_length=100, 
        verbose_name="记录ID",
        primary_key=True,
        default=generate_record_id
    )

    asr_text = models.TextField(
        verbose_name="语音转写文本",
          blank=True
    )
    # 软删除字段
    is_deleted = models.BooleanField(default=False, verbose_name="是否删除")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="删除时间")
    deleted_by = models.CharField(max_length=50, blank=True, verbose_name="删除操作人")

    # 关联录音文件（添加related_name以便反向查询）
    recording_file = models.ForeignKey(
        'RecordingFile',
        on_delete=models.CASCADE,
        verbose_name="关联录音文件",
        related_name="round_records",
        null=True,  # 允许为空，因为可能有没有录音文件的记录
        blank=True
    )
    
    # 关联患者信息（如果系统中有独立的患者表）
    patient = models.ForeignKey(
        'PatientInformation',
        on_delete=models.SET_NULL,
        verbose_name="关联患者",
        null=True,
        blank=True,
        related_name="medical_records"
    )
    #ASR文本和模型转写处理状态
    PROCESS_STATUS = [
        ('processing', '处理中'),
        ('completed', '已完成'),
        ('failed', '失败'),
    ]
    process_status = models.CharField(
        max_length=20, 
        choices=PROCESS_STATUS, 
        default='processing',
        verbose_name="处理状态"
    )
    
    # 信息字段
    bed_no = models.CharField(max_length=20, verbose_name="床号", blank=True)
    patient_name = models.CharField(max_length=100, verbose_name="患者姓名", blank=True)
    record_content = models.TextField(verbose_name="查房记录内容",blank=True)
    check_time = models.DateTimeField(verbose_name="查房时间", auto_now_add=True)
    
    # 关联状态字段
    STATUS_CHOICES = [
        (0, '未关联患者'),
        (1, '已关联'),
        (2, '已写入住院系统'),
    ]
    status = models.IntegerField(choices=STATUS_CHOICES, default=0, verbose_name="记录状态")
    
    # 时间戳
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
     # 住院系统写入状态
    HOSPITAL_WRITE_STATUS = [
        (0, '未写入'),
        (1, '写入成功'),
        (2, '写入待确认'),
        (3, '写入失败')
    ]
    hospital_write_status = models.IntegerField(
        choices=HOSPITAL_WRITE_STATUS,
        default=0,
        verbose_name="住院系统写入状态"
    )
    
    hospital_record_no = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="住院系统记录编号"
    )
    
    hospital_write_time = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="写入住院系统时间"
    )
    
    hospital_write_attempts = models.IntegerField(
        default=0,
        verbose_name="写入尝试次数"
    )

    # 管理器
    objects = SoftDeleteManager()  # 默认只返回未删除的记录
    all_objects = models.Manager()  # 返回所有记录（包括已删除的）

    class Meta:
        verbose_name = "查房记录"
        verbose_name_plural = "查房记录"
        ordering = ['-check_time']
        indexes = [
            models.Index(fields=['check_time']),
            models.Index(fields=['bed_no']),
            models.Index(fields=['patient_name']),
            models.Index(fields=['hospital_record_no']),
            models.Index(fields=['hospital_write_status']),
            models.Index(fields=['is_deleted']),
        ]

    def save(self, *args, **kwargs):
        # 场景1：首次标记为删除（is_deleted从False→True），且deleted_at为空
        if self.is_deleted and not self.deleted_at:
            self.deleted_at = timezone.now()  # 赋值为当前带时区的时间
        # 场景2：取消删除（is_deleted从True→False），清空deleted_at和deleted_by
        elif not self.is_deleted and self.deleted_at:
            self.deleted_at = None
            self.deleted_by = ""  # 可选：清空操作人
        
        # 执行父类的save方法，完成保存
        super().save(*args, **kwargs)

    def delete(self, using=None, soft=True, deleted_by=""):
        """
        软删除方法
        
        Args:
            using: 数据库连接
            soft: 是否软删除（True=软删除，False=物理删除）
            deleted_by: 删除操作人
        """
        if soft:
            self.is_deleted = True
            self.deleted_at = timezone.now()
            self.deleted_by = deleted_by
            self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
        else:
            # 物理删除
            super().delete(using=using)
    
    def restore(self):
        """恢复已删除的记录"""
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = ""
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
            
    def __str__(self):
        status = "（已删除）" if self.is_deleted else ""
        return f"{self.record_id} - {self.patient_name}"
    




#录音文件
class RecordingFile(models.Model):
    """录音文件存储模型"""
    file_id = models.CharField(max_length=50, unique=True, verbose_name="文件ID")
    original_name = models.CharField(max_length=255, verbose_name="原始文件名")
    file_name = models.CharField(max_length=255, verbose_name="存储文件名")
    file_path = models.CharField(max_length=500, verbose_name="文件存储路径")
    file_size = models.BigIntegerField(default=0, verbose_name="文件大小")
    file_md5 = models.CharField(max_length=32, verbose_name="文件MD5")
    
    # 分片相关字段
    total_chunks = models.IntegerField(default=0, verbose_name="总分片数")
    received_chunks = models.IntegerField(default=0, verbose_name="已接收分片数")
    chunk_status = models.JSONField(default=dict, verbose_name="分片状态")
    
    # 上传状态
    UPLOAD_STATUS = [
        ('uploading', '上传中'),
        ('completed', '已完成'),
        ('merged', '已合并'),
        ('failed', '失败'),
    ]
    upload_status = models.CharField(
        max_length=20, 
        choices=UPLOAD_STATUS, 
        default='uploading',
        verbose_name="上传状态"
    )
    
    # 关联信息
    patient_id = models.CharField(max_length=50, blank=True, null=True, verbose_name="患者ID")
    doctor_id = models.CharField(max_length=50, verbose_name="医生ID")
    doctor_name = models.CharField(max_length=100, verbose_name="医生姓名")
    
    # 时间戳
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="完成时间")
    
    class Meta:
        verbose_name = "录音文件"
        verbose_name_plural = "录音文件"
        db_table = "recording_files"
        indexes = [
            models.Index(fields=['file_md5']),
            models.Index(fields=['upload_status']),
            models.Index(fields=['created_at']),
        ]
    
    def __str__(self):
        return f"{self.original_name} ({self.file_id})"
    
    def get_upload_progress(self):
        """获取上传进度"""
        if self.total_chunks == 0:
            return 0.0
        return round(self.received_chunks / self.total_chunks, 2)
    
    def is_upload_complete(self):
        """检查是否上传完成"""
        return self.received_chunks >= self.total_chunks > 0

class ChunkUpload(models.Model):
    """分片上传临时记录"""
    file_md5 = models.CharField(max_length=32, verbose_name="文件MD5")
    chunk_index = models.IntegerField(verbose_name="分片索引")
    chunk_data = models.BinaryField(verbose_name="分片数据")
    chunk_md5 = models.CharField(max_length=32, verbose_name="分片MD5")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "分片上传记录"
        verbose_name_plural = "分片上传记录"
        unique_together = ['file_md5', 'chunk_index']
    
    def __str__(self):
        return f"{self.file_md5}_chunk_{self.chunk_index}"

