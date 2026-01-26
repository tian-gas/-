from datetime import timedelta
import os
import hashlib
import uuid
from django.conf import settings
from ninja import NinjaAPI,Router,Query,File,UploadedFile
from django.db.models import Q
from typing import List, Optional,Dict,Any
from .models import PatientInformation ,RecordingFile, ChunkUpload,RoundRecord
from .services.recordregenerator import RecordRegenerator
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




iia = Router()


# 2.1 USB 录音文件上传接口
@iia.post(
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
@iia.post(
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
            hospital_no=process_data.hospitalNo,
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
@iia.get(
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
@iia.get(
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
                is_deleted=False  # 只查询未删除的记录
                )

        # # 4. 应用筛选条件
        # if query_params.departmentId:
            
        #     base_query &= Q(PatientInformation_department_id=query_params.departmentId)
            
        # if query_params.bedNo:
        #     base_query &= Q(bed_no__icontains=query_params.bedNo)
            
        # if query_params.patientName:
        #     base_query &= Q(patient_name__icontains=query_params.patientName)

        # 4. 传住院号返回未关联的查房记录
        if query_params.hospitalNo:
            hospital_no = query_params.hospitalNo.strip()

            # 使用 filter() 和 exists() 来检查是否存在该住院号的记录
            # 这避免了在有多条记录时抛出异常
            if not RoundRecord.objects.filter(hospital_no=hospital_no).exists():
            # 如果不存在任何包含此住院号的记录，返回空结果
                return TodayRecordResponse.success([], "患者不存在，无相关查房记录")
            #患者存在，查询未关联的记录
            base_query &= Q(status=0)
        
        # 5. 执行查询并按查房时间倒序排列
        records = RoundRecord.objects.filter(base_query).order_by('-check_time')
        
        # 6. 构建响应数据
        result_data = []
        for record in records:
            # 获取关联的录音文件ID
            file_id = record.recording_file.file_id if record.recording_file else ""
            
            record_item = RecordItemResponse(
                recordId=record.record_id,
                bedNo=record.bed_no or "",
                patientName=record.patient_name or "",
                content=record.record_content[:100] + "..." if len(record.record_content) > 100 else record.record_content,
                checkTime=record.check_time.strftime("%Y-%m-%d %H:%M:%S"),
                fileId=file_id,
                status=record.status,
                currentHospitalNo=record.hospital_no or ""
            )
            result_data.append(record_item)
        
        # 8. 根据是否有住院号参数生成不同的提示信息
        if query_params.hospitalNo:
            msg = f"找到 {len(result_data)} 条未关联到住院号 {query_params.hospitalNo} 的查房记录"
        else:
            msg = f"查询成功，共找到 {len(result_data)} 条查房记录"
        
        # 9. 返回成功响应
        return TodayRecordResponse.success(result_data, msg)
        
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"查询当日查房记录失败: {str(e)}")
        
        return TodayRecordResponse.error(500, f"查询失败: {str(e)}")

#2.4查房记录详情查询接口
@iia.get(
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
            record = RoundRecord.objects.get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id,  # 确保医生只能查看自己的记录
                    # is_deleted=False  # 如需过滤未删除记录，可取消注释
                    )
        except RoundRecord.DoesNotExist:
            return RecordDetailResponse.error(404, "查房记录不存在或无权访问")
        
        # 4. 构建患者信息
        # patient_info = {}
        # if record.hospital_no:
        #     # 如果有关联的患者对象，使用患者对象数据
        #     patient_info = PatientInfoDetail(
        #         name=record.hospital_no.name,
        #         hospitalNo=record.hospital_no.hospital_no
        #     )
        # else:
        #     # 如果没有关联患者对象，使用记录中的患者信息
        #     patient_info = PatientInfoDetail(
        #         name=record.patient_name or "未知患者",
        #         hospitalNo=record.hospital_no.hospital_no if record.hospital_no else "未知"
        #     )
        
        # 5. 构建文件播放URL（带鉴权）
        file_url = ""
        if record.recording_file and record.recording_file.file_name:
            file_url = f"/media/recordings/{record.recording_file.file_name}"
        
        # 6. 构建响应数据
        detail_data = {
            "recordId": record.record_id,
            "bedNo": record.bed_no or "",
            "patientName":record.patient_name or "",
            "hospitalNo": record.hospital_no or "",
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
@iia.post(
    "/hospital/record/bind/patient",
    response=RecordBindPatientResponse,
    auth=TokenAuth(),
    summary="关联查房记录与患者",
    description="将查房记录与指定患者进行关联，一个患者只能关联一个查房记录。"
)
def bind_record_to_patient(request, bind_data: RecordBindPatientRequest):
    """
    查房记录关联患者接口
    确保一个患者只能关联一个查房记录，新关联会解除旧关联
    """
    try:
        # 参数验证
        record_id = bind_data.recordId.strip()
        hospital_no = bind_data.hospitalNo.strip()
        patient_name = bind_data.name.strip()
        bed_no = bind_data.bedNo.strip()
        
        validation_errors = []
        if not record_id:
            validation_errors.append("记录ID不能为空")
        if not hospital_no:
            validation_errors.append("住院号不能为空")
        if not patient_name:
            validation_errors.append("姓名不能为空")
        if not bed_no:
            validation_errors.append("床号不能为空")
        
        if validation_errors:
            return RecordBindPatientResponse.error(400, "; ".join(validation_errors))
        
        # 获取医生信息
        doctor_info = request.auth
        if not doctor_info:
            return RecordBindPatientResponse.error(401, "身份认证失败")
        
        doctor_id = doctor_info.get('user_id', 'unknown')
        
        # 使用事务操作确保数据一致性
        with transaction.atomic():
            # 查询查房记录
            try:
                record = RoundRecord.objects.select_related('recording_file').get(
                    record_id=record_id,
                    recording_file__doctor_id=doctor_id
                )
            except RoundRecord.DoesNotExist:
                return RecordBindPatientResponse.error(404, "查房记录不存在或无权操作")
            
            # 检查记录是否已关联该患者（避免重复关联）
            if record.hospital_no  == hospital_no and record.status ==1:
                return RecordBindPatientResponse.error(400, "记录已关联该患者")
            
            # # 查询患者,患者信息表不使用
            # try:
            #     patient = PatientInformation.objects.get(hospital_no=hospital_no)
            # except PatientInformation.DoesNotExist:
            #     return RecordBindPatientResponse.error(404, "患者不存在")
            
            # 关键新增：查找该患者当前已关联的查房记录
            existing_records = RoundRecord.objects.filter(
                hospital_no=bind_data.hospitalNo,
                status=1,  # 已关联状态
                is_deleted=False
            ).exclude(record_id=record_id)  # 排除当前要关联的记录
            
            # 如果存在已关联的记录，将其状态改为未关联
            if existing_records.exists():
                for existing_record in existing_records:
                    existing_record.status = 0  # 改为未关联状态
                    # existing_record.hospital_no = None  # 清空患者关联
                    existing_record.updated_time = timezone.now()
                    existing_record.save()
                
                logger.info(f"患者 {hospital_no} 的 {existing_records.count()} 条旧关联记录已解除关联")
            
            # 检查床号是否已被其他患者占用（可选业务逻辑）
            # existing_patient_in_bed = RoundRecord.objects.filter(
            #     bed_no=bed_no
            # ).exclude(hospital_no=hospital_no).first()
            
            # if existing_patient_in_bed:
            #     logger.warning(f"床号 {bed_no} 已被患者 {existing_patient_in_bed.name} 占用")
                # 根据业务需求决定是否允许覆盖
                # 这里可以选择返回错误或继续执行
            
            # 执行新关联
            record.hospital_no = hospital_no
            record.bed_no = bed_no
            record.patient_name = patient_name
            record.status = 1  # 已关联状态
            record.updated_time = timezone.now()
            record.save()
            
            # 更新录音文件关联
            if record.recording_file:
                record.recording_file.hospital_no = hospital_no
                record.recording_file.save()
            
            # 记录操作日志
            logger.info(f"医生 {doctor_id} 将记录 {record_id} 关联到患者 {hospital_no}")
            
            # 返回成功响应
            response_data = {
                "recordId": record.record_id,
                "bindStatus": 1,
                "previousRecordsUpdated": existing_records.count() if existing_records.exists() else 0
            }
            
            return RecordBindPatientResponse.success(response_data)
            
    except Exception as e:
        logger.error(f"关联操作异常: {str(e)}", exc_info=True)
        return RecordBindPatientResponse.error(500, "系统内部错误，请稍后重试")
    



#2.6 查房记录重新生成接口
@iia.post(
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
            result = RecordRegenerator.regenerate_record(
                    original_record=original_record,
                    custom_prompt=regenerate_data.prompt,
                    template_id=regenerate_data.templateId
                )

            # 判断任务是否成功提交到队列
            if result["status"] == "queued":
            # 返回任务ID，告诉前端后续请查询此任务状态
                return RecordRegenerateResponse.success(result)
            else:
            # 处理提交任务失败的情况
                return RecordRegenerateResponse.error(500, result.get("error", "提交任务失败"))
        
    except Exception as e:
        logger.error(f"重新生成接口异常: {str(e)}")
        return RecordRegenerateResponse.error(500, f"处理失败: {str(e)}")
    

#2.7 查房记录删除接口
@iia.post(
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



#2.8 患者信息查询接口
@iia.get(
    "/hospital/patient/query", 
    response=PatientQueryResponse,
    auth=TokenAuth(),
    summary="患者信息查询",
    description="根据住院号查询患者信息及相关的查房记录"
)
def query_patient_by_hospital_no(request, query_params: PatientQuerySchema = Query(...)):
    """
    患者信息查询接口（优化版）
    
    功能：
    - 根据住院号精确查询患者信息
    - 无查房记录时返回患者基本信息和医生当日总查房数
    - 有查房记录时返回完整的查房记录信息
    """
    try:
        # 1. 参数验证
        hospital_no = query_params.hospitalNo.strip()
        
        if not hospital_no:
            return PatientQueryResponse(code=400, msg="住院号不能为空", data=[], listCount=0)
        
        # 2. 获取当前医生信息
        doctor_info = request.auth
        if not doctor_info:
            return PatientQueryResponse(code=401, msg="身份认证失败", data=[], listCount=0)
        
        doctor_id = doctor_info.get('user_id')
        
        # 3. 计算当日医生总查房记录数
        today = datetime.now().date()
        today_start = datetime.combine(today, datetime.min.time())
        today_end = datetime.combine(today, datetime.max.time())
        
        total_records_count = RoundRecord.objects.filter(
            recording_file__doctor_id=doctor_id,
            check_time__range=(today_start, today_end), # 数据库中的时间也被认为是同一时区的本地时间
            is_deleted=False
            ).count()
        
        #4.查询患者是否存在
        try:
            # 第一步：查询该住院号对应的所有有效记录（替换get为filter，支持多条记录）
            patient_records = RoundRecord.objects.filter(hospital_no=hospital_no, is_deleted=False)
            
            # 检查是否有匹配的记录
            if not patient_records.exists():
                return PatientQueryResponse(
                    code=404, 
                    msg="未找到该住院号对应的患者信息", 
                    data=[], 
                    listCount=0
                )
            
            # 如果业务上需要取第一条记录（比如最新的/默认的），可以这样做
            patient = patient_records.first()  # 替代get()，安全获取第一条记录
            
        except Exception as e:
            # 捕获所有可能的异常（包括数据库错误、字段错误等）
            logger.error(f"查询患者信息失败：{str(e)}")
            return PatientQueryResponse(
                code=500, 
                msg="查询患者信息异常", 
                data=[], 
                listCount=0
            )

        # 5. 查询该患者的查房记录
        try:
            records = RoundRecord.objects.filter(
                hospital_no=hospital_no,  
                is_deleted=False
            ).order_by('-check_time')  # 按查房时间倒序排列
            
            # 日志输出匹配到的记录数
            logger.info(
                f"查询查房记录：患者住院号={hospital_no} | 匹配到 {records.count()} 条记录"
            )
        except Exception as e:
            # 捕获其他可能的异常（如字段不存在、数据库错误等）
            logger.error(f"查询查房记录失败：{str(e)}")
            records = RoundRecord.objects.none()

        # 6. 数据序列化
        result_data = []
        if records.exists():
            # 有查房记录的情况：返回完整记录信息
            for record in records:
                file_url = ""
                if record.recording_file and record.recording_file.file_name:
                    file_url = f"/media/recordings/{record.recording_file.file_name}"
                
                check_time_str = record.check_time.strftime("%Y-%m-%d %H:%M:%S") if record.check_time else None
                
                record_data = {
                    "recordId": record.record_id or "",
                    "bedNo": record.bed_no or "",
                    "hospitalNo": hospital_no,
                    "patientName": record.patient_name or "",
                    "asrText": record.asr_text or "",
                    "recordContent": record.record_content or "",
                    "fileUrl": file_url,
                    "checkTime": check_time_str
                }
                result_data.append(record_data)
            
            msg = f"查询成功，共找到 {len(result_data)} 条查房记录"
        else:
            # 无查房记录的情况：只返回患者基本信息
            patient_basic_info = {
                "recordId": "",  # 无记录时返回空字符串
                "bedNo": patient.bed_no or "",  # 返回床号
                "hospitalNo": hospital_no,  # 返回住院号
                "patientName": patient.patient_name or "", 
                "asrText": "",
                "recordContent": "",
                "fileUrl": "",
                "checkTime": None  # 无记录时不返回检查时间
            }
            result_data.append(patient_basic_info)
            msg = "患者存在，但暂无查房记录"
        
        # 7. 记录操作日志
        logger.info(f"医生 {doctor_id} 查询住院号 {hospital_no}, 当日总查房数: {total_records_count}")
        
        # 8. 返回结果
        return PatientQueryResponse(
            code=200,
            msg=msg,
            data=result_data,
            listCount=total_records_count  # 返回医生当日总查房数
        )
            
    except Exception as e:
        logger.error(f"患者信息查询接口异常: {str(e)}", exc_info=True)
        return PatientQueryResponse(
            code=500, 
            msg=f"服务器内部错误: {str(e)}", 
            data=[], 
            listCount=0
        )