from datetime import timedelta
import os
import hashlib
import uuid
from django.conf import settings
from ninja import NinjaAPI,Schema,Query,File,UploadedFile
from django.db.models import Q
from typing import List, Optional,Dict,Any
from .models import PatientInformation ,RecordingFile, ChunkUpload,RoundRecord
from .services.recording_processor import RecordingProcessor,RecordRegenerator
from .services.hospital_system_service import HospitalSystemService
from ninja.security import HttpBearer
from .auth import TokenAuth
from .schemas import *
from django.db import transaction
from .utils.file_handler import *
from .utils.validators import *
from .tasks import process_audio_task
import logging

logger = logging.getLogger(__name__)




api = NinjaAPI(version='2.0.0')


# 2.1 USB 录音文件上传接口
@api.post(
    "/hospital/recording/upload",
    response=RecordingUploadResponse,
    auth=TokenAuth(),
    summary="录音文件分片上传",
    description="接收客户端分片上传的录音文件，支持断点续传和MD5校验"
)
def upload_recording_chunk(request, file_data: UploadedFile = File(...)):
    """
    录音文件分片上传接口
    - 支持大文件分片上传
    - 支持断点续传
    - MD5完整性校验
    """
    try:
        # 获取请求头信息
        chunk_index = int(request.headers.get('Chunk-Index', -1))
        chunk_total = int(request.headers.get('Chunk-Total', -1))
        file_name = request.headers.get('File-Name', '').strip()
        file_md5 = request.headers.get('File-MD5', '').strip()
        
        # 参数验证（保持不变）
        if chunk_index < 0 or chunk_total <= 0:
            return RecordingUploadResponse(code=400, msg="分片参数错误", data=None)
        
        if not file_name or not file_md5:
            return RecordingUploadResponse(code=400, msg="文件名或MD5不能为空", data=None)
        
        if len(file_md5) != 32:
            return RecordingUploadResponse(code=400, msg="MD5格式错误", data=None)
        
        # 安全的获取医生信息
        try:
            doctor_info = getattr(request, 'auth', None)
            if doctor_info and hasattr(doctor_info, 'get'):
                doctor_id = doctor_info.get('user_id', 'unknown')
                doctor_name = doctor_info.get('name', '未知医生') 
            else:
                doctor_id = 'unknown'
                doctor_name = '未知医生'
        except Exception as auth_error:
            print(f"获取医生信息错误: {auth_error}")
            doctor_id = 'unknown'
            doctor_name = '未知医生'
        
        # 读取文件数据
        chunk_data = file_data.read()
        if not chunk_data:
            return RecordingUploadResponse(code=400, msg="分片数据为空", data=None)
        
        # 处理分片上传
        with transaction.atomic():
            # 获取或创建文件记录
            recording_file, created = RecordingFile.objects.get_or_create(
                file_md5=file_md5,
                defaults={
                    'file_id': f"rec_{uuid.uuid4().hex[:20]}",
                    'original_name': file_name,
                    'total_chunks': chunk_total,
                    'doctor_id': doctor_id,
                    'doctor_name': doctor_name,
                    'upload_status': 'uploading',
                    'chunk_status': {}  # 明确初始化
                }
            )
            
            # 检查是否已完成
            if recording_file.upload_status == 'completed':
                return RecordingUploadResponse(
                    code=200,
                    msg="文件已上传完成",
                    data={
                        'fileId': recording_file.file_id,
                        'progress': 1.0,
                        'status': 'completed'
                    }
                )
            
            # 保存分片数据
            save_chunk_data(file_md5, chunk_index, chunk_data)
            
            # 安全处理chunk_status
            try:
                if recording_file.chunk_status is None:
                    chunk_status = {}
                elif isinstance(recording_file.chunk_status, dict):
                    chunk_status = recording_file.chunk_status
                else:
                    # 处理异常情况，重新初始化
                    chunk_status = {}
                    print(f"chunk_status类型异常，重新初始化")
                
                # 更新分片状态
                chunk_status[str(chunk_index)] = True
                recording_file.chunk_status = chunk_status
                recording_file.received_chunks = len(chunk_status)
                recording_file.save()
                
            except Exception as status_error:
                print(f"更新chunk_status失败: {status_error}")
                # 即使状态更新失败，也继续处理
                recording_file.received_chunks = recording_file.received_chunks + 1
                recording_file.save()
            
            # 计算上传进度
            progress = recording_file.get_upload_progress()
            
            # 检查是否所有分片都已上传完成
            if recording_file.is_upload_complete():
                try:
                    merge_chunks_to_file(recording_file)
                    status = 'completed'
                    msg = "文件上传完成"
                except Exception as merge_error:
                    status = 'uploading'
                    msg = f"分片上传成功，但合并失败: {merge_error}"
            else:
                status = 'uploading'
                msg = "分片上传成功"
        
        # 返回响应
        return RecordingUploadResponse(
            code=200,
            msg=msg,
            data={
                'fileId': recording_file.file_id,
                'progress': progress,
                'receivedChunks': recording_file.received_chunks,
                'totalChunks': recording_file.total_chunks,
                'status': status
            }
        )
        
    except Exception as e:
        import traceback
        error_detail = f"上传错误: {str(e)}\n{traceback.format_exc()}"
        print(error_detail)
        
        return RecordingUploadResponse(
            code=500,
            msg=f"上传失败: {str(e)}",
            data=None
        )
    
#2.2 录音文件处理
@api.post(
    "/hospital/recording/process",
    response=RecordingProcessResponse,
    auth=TokenAuth(),
    summary="录音文件处理",
    description="对已上传的录音文件进行ASR转写和大模型查房记录生成（异步队列方式）"
)
def process_recording(request, process_data: RecordingProcessRequest):
    """
    录音文件处理接口 - 异步队列版本
    - 将任务提交到ASR队列
    - ASR完成后自动进入LLM队列
    - 立即返回任务ID，支持状态查询
    """
    try:
        # 1. 参数验证
        file_id = process_data.fileId.strip()
        if not file_id:
            return RecordingProcessResponse.error(400, "文件ID不能为空")
        
        # 2. 查找录音文件记录
        try:
            recording_file = RecordingFile.objects.get(
                file_id=file_id, 
                upload_status='completed'
            )
        except RecordingFile.DoesNotExist:
            return RecordingProcessResponse.error(404, "未找到已完成的录音文件")
        
        # 3. 检查是否已处理过（避免重复处理）
        existing_record = RoundRecord.objects.filter(
            recording_file=recording_file,
            process_status='completed'
        ).first()
        
        if existing_record:
            # 直接返回已存在的结果
            local_check_time = existing_record.check_time.astimezone(timezone.get_current_timezone())
            formatted_check_time = local_check_time.strftime("%Y-%m-%d %H:%M:%S")
            
            return RecordingProcessResponse.success({
                "recordId": existing_record.record_id,
                "asrText": existing_record.asr_text,
                "record": {
                    "bedNo": existing_record.bed_no,
                    "patientName": existing_record.patient_name,
                    "content": existing_record.record_content,
                    "checkTime": formatted_check_time
                },
                "taskStatus": "completed"  # 标记为已完成
            })
        
        # 4. 创建初始处理记录
        round_record = RoundRecord.objects.create(
            recording_file=recording_file,
            process_status='queued'  # 改为queued状态
        )
        
        # 5. 提交任务到ASR队列（异步执行）
        async_result = process_audio_task.delay(
            file_id=file_id,
            bed_no=process_data.bedNo,
            patient_id=process_data.patientId,
            template_id=getattr(process_data, 'templateId', 'default')
        )
        
        # 6. 立即返回任务信息，不等待处理完成
        return RecordingProcessResponse.success({
            "taskId": async_result.id,
            "recordId": round_record.record_id,
            "status": "queued",
            "message": "任务已提交到处理队列，请使用taskId查询处理状态"
        })
        
    except Exception as e:
        import traceback
        logger.error(f"录音处理接口异常: {str(e)}\n{traceback.format_exc()}")
        return RecordingProcessResponse.error(500, f"处理失败: {str(e)}")


#2.2.1 录音文件处理状态
@api.get(
    "/hospital/recording/task-status/{task_id}",
    response=TaskStatusResponse,
    auth=TokenAuth(),
    summary="查询任务状态",
    description="查询异步处理任务的状态和结果"
)
def get_task_status(request, task_id: str):
    """
    查询任务状态接口
    """
    try:
        from celery.result import AsyncResult
        
        task_result = AsyncResult(task_id)
        
        response_data = {
            "taskId": task_id,
            "status": task_result.status,
            "ready": task_result.ready()
        }
        
        if task_result.ready():
            if task_result.successful():
                result = task_result.result
                response_data.update({
                    "result": result,
                    "message": "任务处理完成"
                })
                
                # 如果是LLM任务完成，返回完整的记录信息
                if result.get('status') == 'LLM_SUCCESS':
                    record_id = result.get('record_id')
                    round_record = RoundRecord.objects.get(record_id=record_id)
                    
                    local_check_time = round_record.check_time.astimezone(timezone.get_current_timezone())
                    formatted_check_time = local_check_time.strftime("%Y-%m-%d %H:%M:%S")
                    
                    response_data.update({
                        "recordId": record_id,
                        "asrText": round_record.asr_text,
                        "record": {
                            "bedNo": round_record.bed_no,
                            "patientName": round_record.patient_name,
                            "content": round_record.record_content,
                            "checkTime": formatted_check_time
                        }
                    })
                    
            else:
                response_data.update({
                    "error": str(task_result.result),
                    "message": "任务处理失败"
                })
        else:
            response_data.update({
                "message": "任务正在处理中，请稍后查询"
            })
        
        return TaskStatusResponse(
                    success=True,
                    message="查询成功",
                    data=response_data
                )
        
    except Exception as e:
        logger.error(f"查询任务状态异常: {str(e)}")
        # 修复：使用正确的error方法
        return TaskStatusResponse(
                    success=False,
                    message=f"查询失败: {str(e)}",
                    data=None
                )

#2.3当日查房记录查询接口
@api.get(
    "/hospital/record/query/today",
    response=TodayRecordResponse,
    auth=TokenAuth(),
    summary="查询当日查房记录",
    description="查询当前医生当日的所有查房记录，支持按科室、床号、患者姓名筛选"
)
def query_today_records(request, query_params: TodayRecordQuerySchema = Query(...)):
    """
    当日查房记录查询接口
    
    功能：
    - 查询当前医生当日的所有查房记录
    - 支持按科室ID、床号、患者姓名进行筛选
    - 返回结构化的查房记录列表
    """
    try:
        # 1. 获取当前医生信息
        doctor_info = request.auth
        if not doctor_info:
            return TodayRecordResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id', 'unknown')
        doctor_name = doctor_info.get('name', '未知医生')
        
        # 2. 获取当天日期范围（从当天00:00:00到23:59:59）
        today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)
        
        # 3. 构建基础查询：当前医生当天的记录
        base_query = Q(recording_file__doctor_id=doctor_id) & Q(
            check_time__gte=today_start, 
            check_time__lt=today_end,
            #is_deleted=False  # 只查询未删除的记录
        )
        
        # 4. 应用筛选条件
        if query_params.departmentId:
            
            base_query &= Q(PatientInformation_department_id=query_params.departmentId)
            
        if query_params.bedNo:
            base_query &= Q(bed_no__icontains=query_params.bedNo)
            
        if query_params.patientName:
            base_query &= Q(patient_name__icontains=query_params.patientName)
        
        # 5. 执行查询并按查房时间倒序排列
        records = RoundRecord.objects.filter(base_query).order_by('-check_time')
        
        # 6. 构建响应数据
        result_data = []
        for record in records:
            # 获取关联的录音文件ID
            file_id = record.recording_file.file_id if record.recording_file else ""
            
            # 确定记录状态（简化逻辑，实际应根据业务规则）
            status = 0  # 默认未关联患者
            if record.patient_name and record.patient_name != "未知患者":
                status = 1  # 已关联患者
            
            record_item = RecordItemResponse(
                recordId=record.record_id,
                bedNo=record.bed_no or "未知",
                patientName=record.patient_name or "未知患者",
                content=record.record_content[:100] + "..." if len(record.record_content) > 100 else record.record_content,
                checkTime=record.check_time.strftime("%Y-%m-%d %H:%M:%S"),
                fileId=file_id,
                status=status
            )
            result_data.append(record_item)
        
        # 7. 返回成功响应
        return TodayRecordResponse.success(result_data)
        
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"查询当日查房记录失败: {str(e)}")
        
        return TodayRecordResponse.error(500, f"查询失败: {str(e)}")


#2.4查房记录详情查询接口
@api.get(
    "/hospital/record/query/detail",
    response=RecordDetailResponse,
    auth=TokenAuth(),
    summary="查询查房记录详情",
    description="查询指定查房记录的完整详情，包括完整ASR文本、患者信息等"
)
def query_record_detail(request, query_params: RecordDetailQuerySchema = Query(...)):
    """
    查房记录详情查询接口
    
    功能：
    - 根据记录ID查询完整的查房记录详情
    - 包含患者详细信息、完整ASR文本、查房记录内容等
    - 返回完整的结构化数据
    """
    try:
        # 1. 参数验证
        record_id = query_params.recordId.strip()
        if not record_id:
            return RecordDetailResponse.error(400, "记录ID不能为空")
        
        # 2. 获取当前医生信息（用于权限验证）
        doctor_info = request.auth
        if not doctor_info:
            return RecordDetailResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id', 'unknown')
        
        # 3. 查询查房记录（确保属于当前医生）
        try:
            record = RoundRecord.objects.select_related(
                'recording_file', 'patient'
            ).get(
                record_id=record_id,
                recording_file__doctor_id=doctor_id, # 确保医生只能查看自己的记录
                #is_deleted=False  # 确保记录未被删除
            )
        except RoundRecord.DoesNotExist:
            return RecordDetailResponse.error(404, "查房记录不存在或无权访问")
        
        # 4. 构建患者信息
        patient_info = {}
        if record.patient:
            # 如果有关联的患者对象，使用患者对象数据
            gender_map = {'M': '男', 'F': '女', 'O': '其他'}
            patient_info = PatientInfoDetail(
                patientId=record.patient.patient_id,
                name=record.patient.name,
                gender=gender_map.get(record.patient.gender, record.patient.gender),
                age=record.patient.age,
                hospitalNo=record.patient.hospital_no
            )
        else:
            # 如果没有关联患者对象，使用记录中的患者信息
            patient_info = PatientInfoDetail(
                patientId=record.patient_id or "未知",
                name=record.patient_name or "未知患者",
                gender="未知",
                age=0,
                hospitalNo=record.patient.hospital_no if record.patient else "未知"
            )
        
        # 5. 构建文件播放URL（带鉴权）
        file_url = ""
        if record.recording_file and record.recording_file.file_id:
            # 这里需要根据您的文件服务实现来构建URL
            # 示例：使用文件ID和医生token构建带鉴权的播放URL
            file_url = f"/api/file/play?fileId={record.recording_file.file_id}&token={request.headers.get('Token')}"
        
        # 6. 构建响应数据
        detail_data = {
            "recordId": record.record_id,
            "bedNo": record.bed_no or "未知",
            "patientInfo": patient_info.dict(),
            "asrText": record.asr_text or "",
            "recordContent": record.record_content or "",
            "checkTime": record.check_time.strftime("%Y-%m-%d %H:%M:%S"),
            "fileUrl": file_url
        }
        
        return RecordDetailResponse.success(detail_data)
        
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"查询查房记录详情失败: {str(e)}")
        
        return RecordDetailResponse.error(500, f"查询失败: {str(e)}")



#2.5 查房记录关联患者接口
@api.post(
    "/hospital/record/bind/patient",
    response=RecordBindPatientResponse,
    auth=TokenAuth(),
    summary="关联查房记录与患者",
    description="将查房记录与指定患者进行关联，并更新床号信息"
)
def bind_record_to_patient(request, bind_data: RecordBindPatientRequest):
    """
    查房记录关联患者接口
    """
    try:
        # 参数验证
        record_id = bind_data.recordId.strip()
        patient_id = bind_data.patientId.strip()
        bed_no = bind_data.bedNo.strip()
        
        validation_errors = []
        if not record_id:
            validation_errors.append("记录ID不能为空")
        if not patient_id:
            validation_errors.append("患者ID不能为空")
        if not bed_no:
            validation_errors.append("床号不能为空")
        
        if validation_errors:
            return RecordBindPatientResponse.error(400, "; ".join(validation_errors))
        
        # 获取医生信息
        doctor_info = request.auth
        if not doctor_info:
            return RecordBindPatientResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id', 'unknown')
        
        # 使用事务操作
        with transaction.atomic():
            # 查询查房记录
            try:
                record = RoundRecord.objects.select_related('recording_file').get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id
                )
            except RoundRecord.DoesNotExist:
                return RecordBindPatientResponse.error(404, "查房记录不存在或无权操作")
            
            # 检查记录是否已关联（避免重复关联）
            if record.patient and record.patient.patient_id == patient_id:
                return RecordBindPatientResponse.error(400, "记录已关联该患者")
            
            # 查询患者
            try:
                patient = PatientInformation.objects.get(patient_id=patient_id)
            except PatientInformation.DoesNotExist:
                return RecordBindPatientResponse.error(404, "患者不存在")
            
            # 检查床号是否已被其他患者占用（可选业务逻辑）
            existing_patient_in_bed = PatientInformation.objects.filter(
                bed_no=bed_no
            ).exclude(patient_id=patient_id).first()
            
            if existing_patient_in_bed:
                # 可以选择返回警告或强制更新
                logger.warning(f"床号 {bed_no} 已被患者 {existing_patient_in_bed.name} 占用")
                # 根据业务需求决定是否允许覆盖
            
            # 执行关联
            record.patient = patient
            record.bed_no = bed_no
            record.patient_name = patient.name
            record.status = 1  # 已关联状态
            record.updated_time = timezone.now()
            record.save()
            
            # 更新录音文件关联
            if record.recording_file:
                record.recording_file.patient_id = patient_id
                record.recording_file.save()
            
            # 记录操作日志（可选）
            logger.info(f"医生 {doctor_id} 将记录 {record_id} 关联到患者 {patient_id}")
            
            # 返回成功响应
            response_data = {
                "recordId": record.record_id,
                "bindStatus": 1
            }
            
            return RecordBindPatientResponse.success(response_data)
            
    except Exception as e:
        logger.error(f"关联操作异常: {str(e)}", exc_info=True)
        return RecordBindPatientResponse.error(500, "系统内部错误，请稍后重试")
    

#2.6 查房记录重新生成接口
@api.post(
    "/hospital/record/regenerate",
    response=RecordRegenerateResponse,
    auth=TokenAuth(),
    summary="重新生成查房记录",
    description="触发大模型重新生成指定查房记录，支持自定义提示词和模板"
)
def regenerate_round_record(request, regenerate_data: RecordRegenerateRequest):
    """
    查房记录重新生成接口
    
    功能：
    - 根据原始记录重新生成查房记录内容
    - 支持自定义提示词指导生成过程
    - 创建新的记录版本，保留原始记录
    - 适用于内容优化、格式调整等场景
    """
    import logging

    logger = logging.getLogger(__name__)
    try:
        # 1. 参数验证
        record_id = regenerate_data.recordId.strip()
        if not record_id:
            return RecordRegenerateResponse.error(400, "记录ID不能为空")
        
        custom_prompt = regenerate_data.prompt
        template_id = regenerate_data.templateId
        
        # 2. 获取当前医生信息
        doctor_info = request.auth
        if not doctor_info:
            return RecordRegenerateResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id', 'unknown')
        
        # 3. 使用事务确保数据一致性
        with transaction.atomic():
            # 4. 查询原始查房记录（确保属于当前医生）
            try:
                original_record = RoundRecord.objects.select_related('recording_file').get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id  # 权限控制
                )
            except RoundRecord.DoesNotExist:
                return RecordRegenerateResponse.error(404, "查房记录不存在或无权操作")
            
            # 5. 检查原始记录是否有ASR文本（重新生成的基础）
            if not original_record.asr_text:
                return RecordRegenerateResponse.error(400, "原始记录缺少ASR文本，无法重新生成")
            
            # 6. 调用重新生成服务
            regenerate_result = RecordRegenerator.regenerate_record(
                original_record=original_record,
                custom_prompt=custom_prompt,
                template_id=template_id
            )
            
            if regenerate_result["status"] != "success":
                return RecordRegenerateResponse.error(500, f"重新生成失败: {regenerate_result.get('error', '未知错误')}")
            
            # 7. 创建新的查房记录
            from django.utils import timezone
            
            
            # 生成新的记录ID
            new_record_id = f"recd_{uuid.uuid4().hex[:12]}"
            
            # 创建新记录
            new_record = RoundRecord.objects.create(
                record_id=new_record_id,
                recording_file=original_record.recording_file,
                patient=original_record.patient,
                bed_no=original_record.bed_no,
                patient_name=original_record.patient_name,
                asr_text=original_record.asr_text,  # 保留原始ASR文本
                record_content=regenerate_result["regeneratedContent"],
                check_time=original_record.check_time,  # 保留原始查房时间
                status=original_record.status,
                created_at=timezone.now()
            )
            
            # 9. 构建响应数据
            response_data = {
                "newRecordId": new_record.record_id,
                "newContent": new_record.record_content
            }
            
            # 10. 记录操作日志
            logger.info(f"医生 {doctor_id} 重新生成记录: {record_id} -> {new_record_id}")
            
            return RecordRegenerateResponse.success(response_data)
            
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"查房记录重新生成接口异常: {str(e)}")
        
        return RecordRegenerateResponse.error(500, f"重新生成失败: {str(e)}")
    

#2.7 查房记录写入住院系统接口
@api.post(
    "/hospital/record/write/hospitalSys",
    response=RecordWriteHospitalResponse,
    auth=TokenAuth(),
    summary="写入住院系统",
    description="将查房记录写入医院住院系统，支持同步和异步写入模式"
)
def write_record_to_hospital_system(request, write_data: RecordWriteHospitalRequest):
    """
    查房记录写入住院系统接口
    
    功能：
    - 将指定的查房记录写入医院住院系统
    - 支持同步写入和异步确认
    - 记录写入状态和住院系统返回的记录编号
    - 确保数据一致性和完整性
    """
    try:
        # 1. 参数验证
        record_id = write_data.recordId.strip()
        hospital_sys_code = write_data.hospitalSysCode.strip()
        
        if not record_id:
            return RecordWriteHospitalResponse.error(400, "记录ID不能为空")
        if not hospital_sys_code:
            return RecordWriteHospitalResponse.error(400, "住院系统编码不能为空")
        
        # 2. 获取当前医生信息
        doctor_info = request.auth
        if not doctor_info:
            return RecordWriteHospitalResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id')
        doctor_name = doctor_info.get('name', '未知医生')
        
        # 3. 使用事务确保数据一致性
        with transaction.atomic():
            # 4. 查询查房记录（确保属于当前医生且状态正确）
            try:
                record = RoundRecord.objects.select_related(
                    'recording_file', 'patient'
                ).get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id,  # 权限控制
                    status__in=[0, 1]  # 未关联或已关联状态的记录可以写入
                )
            except RoundRecord.DoesNotExist:
                return RecordWriteHospitalResponse.error(404, "查房记录不存在或无权操作")
            
            # 5. 检查记录是否已写入住院系统（避免重复写入）
            if hasattr(record, 'hospital_write_status') and record.hospital_write_status == 1:
                return RecordWriteHospitalResponse.error(400, "该记录已写入住院系统，请勿重复操作")
            
            # 6. 准备写入数据
            record_data = {
                'record_id': record.record_id,
                'patient_id': record.patient.patient_id if record.patient else None,
                'patient_name': record.patient_name,
                'bed_no': record.bed_no,
                'check_time': record.check_time.isoformat() if record.check_time else None,
                'record_content': record.record_content,
                'doctor_id': doctor_id,
                'doctor_name': doctor_name,
                'asr_text': record.asr_text
            }
            
            # 7. 调用住院系统服务进行写入
            try:
                write_result = HospitalSystemService.write_round_record_to_hospital(
                    record_data=record_data,
                    hospital_sys_code=hospital_sys_code
                )
            except Exception as e:
                logger.error(f"住院系统写入服务调用失败: {str(e)}")
                return RecordWriteHospitalResponse.error(500, f"住院系统写入失败: {str(e)}")
            
            # 8. 更新记录状态
            record.hospital_write_status = write_result['write_status']
            record.hospital_record_no = write_result.get('hospital_record_no', '')
            record.hospital_write_time = timezone.now()
            if write_result['write_status'] == 1:
                record.status = 2  # 更新为"已写入住院系统"状态
            record.save()
            
            # 9. 构建响应数据
            response_data = {
                "writeStatus": write_result['write_status'],
                "hospitalRecordNo": write_result.get('hospital_record_no', '')
            }
            
            # 10. 记录操作日志
            logger.info(f"医生 {doctor_name}({doctor_id}) 将记录 {record_id} 写入住院系统，状态: {write_result['write_status']}")
            
            # 11. 根据写入状态返回相应消息
            if write_result['write_status'] == 1:
                return RecordWriteHospitalResponse.success(response_data)
            else:
                return RecordWriteHospitalResponse(
                    code=200,
                    msg="记录已提交住院系统，处理中",
                    data=response_data
                )
            
    except Exception as e:
        logger.error(f"写入住院系统接口异常: {str(e)}", exc_info=True)
        return RecordWriteHospitalResponse.error(500, f"系统错误: {str(e)}")



#2.8 查房记录删除接口
@api.post(
    "/hospital/record/delete",
    response=RecordDeleteResponse,
    auth=TokenAuth(),
    summary="删除查房记录",
    description="软删除指定的查房记录，记录不会被物理删除而是标记为已删除状态"
)
def delete_round_record(request, delete_data: RecordDeleteRequest):
    """
    查房记录删除接口（软删除）
    
    功能：
    - 软删除指定的查房记录
    - 记录删除操作人和删除时间
    - 支持权限验证和数据完整性检查
    - 记录不会被物理删除，可以恢复
    """
    import logging

    logger = logging.getLogger(__name__)

    try:
        # 1. 参数验证
        record_id = delete_data.recordId.strip()
        if not record_id:
            return RecordDeleteResponse.error(400, "记录ID不能为空")
        
        # 2. 获取当前医生信息
        doctor_info = request.auth
        if not doctor_info:
            return RecordDeleteResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id')
        doctor_name = doctor_info.get('name', '未知医生')
        
        # 3. 使用事务确保数据一致性
        with transaction.atomic():
            # 4. 查询查房记录（使用all_objects查询所有记录，包括已删除的）
            try:
                record = RoundRecord.all_objects.get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id  # 权限控制：只能删除自己的记录
                )
            except RoundRecord.DoesNotExist:
                return RecordDeleteResponse.error(404, "查房记录不存在或无权操作")
            
            # 5. 检查记录是否已被删除
            if record.is_deleted:
                return RecordDeleteResponse.error(400, "该记录已被删除，请勿重复操作")
            
            # 6. 检查记录状态（可选业务规则）
            # 例如：已写入住院系统的记录可能需要特殊处理
            if record.status == 2:  # 已写入住院系统
                # 可以根据业务需求决定是否允许删除
                # 这里记录日志但不阻止删除
                logger.warning(f"删除已写入住院系统的记录: {record_id}")
            
            # 7. 执行软删除操作
            record.delete(soft=True, deleted_by=doctor_id)
            
            # 8. 可选：关联删除录音文件（根据业务需求）
            # 如果业务要求删除记录时同时删除录音文件，可以在这里实现
            # if record.recording_file:
            #     record.recording_file.delete()  # 注意：这会是物理删除
            
            # 9. 构建响应数据
            response_data = {
                "recordId": record.record_id,
                "deleteStatus": 1  # 1表示删除成功
            }
            
            # 10. 记录操作日志
            logger.info(f"医生 {doctor_name}({doctor_id}) 删除了查房记录: {record_id}")
            
            return RecordDeleteResponse.success(response_data)
            
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"删除查房记录接口异常: {str(e)}", exc_info=True)
        
        return RecordDeleteResponse.error(500, f"删除失败: {str(e)}")



#2.9 患者信息查询接口
@api.get(
    "/hospital/patient/query", 
    response=ApiResponse,
    auth=TokenAuth(),
    summary="患者信息查询",
    description="按条件查询患者信息，用于手动添加查房记录时关联患者"
)
def query_patients(request, query_params: PatientQuerySchema = Query(...)):
    """
    患者信息查询接口
    
    """
    try:
        # 1. 参数提取与验证
        keyword = query_params.keyWord.strip()
        department_id = query_params.departmentId
        
        # 2. 基础参数验证
        if not keyword:
            return ApiResponse(
                code=400, 
                msg="查询关键词不能为空", 
                data=[]
            )
        
        if len(keyword) > 50:
            return ApiResponse(
                code=400, 
                msg="查询关键词长度不能超过50个字符", 
                data=[]
            )
        
        # 3. 构建查询条件
        # 使用Q对象实现多字段模糊查询
        # 使用select_related提前加载关联的PatientInformation对象，优化查询性能
        queryset = RoundRecord.objects.select_related('patient').filter(
            Q(bed_no__icontains=keyword) |
            Q(patient__name__icontains=keyword) |
            Q(patient__hospital_no__icontains=keyword) 
        )
        
        # 4. 应用科室筛选（如果提供了科室ID）
        if department_id:
            queryset = queryset.filter(department_id=department_id)
        
        # 5. 按床号排序
        records = queryset.order_by('bed_no')
        
        # 6. 数据序列化 (修正后的核心部分)
        result_data = []
        for record in records:  # 关键修改：循环变量名改为 record，避免歧义
    
        # 通过 record.patient 访问关联的 PatientInformation 对象
        # 首先检查关联的患者对象是否存在，避免 None 引用错误
            if record.patient:
                gender = record.patient.gender  # 正确路径
                patient_name = record.patient.name
                hospital_no = record.patient.hospital_no
                patient_age = record.patient.age

            patient_data = PatientOut(
                patientId=record.patient.patient_id if record.patient else "",  # 安全访问
                name=patient_name,
                bedNo=record.bed_no or "",  
                hospitalNo=hospital_no,
                gender=gender,
                age=patient_age
                )
            result_data.append(patient_data)
        
        # 7. 返回成功响应
        return ApiResponse(
            code=200,
            msg="查询成功",
            data=result_data
        )
        
    except Exception as e:
        # 8. 异常处理
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"患者查询接口错误: {str(e)}")
        
        return ApiResponse(
            code=500,
            msg=f"服务器内部错误: {str(e)}",
            data=[]
        )