from ninja import Schema
from datetime import datetime
from typing import Dict, Any, List, Optional
from ninja import  Query
from uuid import UUID
from pydantic import BaseModel

#2.1 USB录音文件上传schemas
class RecordingProcessRequest(Schema):
    """录音处理请求体Schema"""
    fileId: str
    bedNo: Optional[str] = None
    hospitalNo: Optional[str] = None
    templateId: Optional[str] = None

class RecordingUploadResponse(Schema):
    """录音上传响应Schema"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

class UploadProgressData(Schema):
    """上传进度数据"""
    fileId: str
    progress: float
    receivedChunks: int
    totalChunks: int
    status: str

# 2.9患者信息查询请求参数Schema
class PatientQuerySchema(Schema):
    """患者查询请求参数"""
    hospitalNo: str = Query(..., description="住院号")
    departmentId: Optional[str] = None

# 患者信息响应Schema
class PatientOut(Schema):
    """患者信息响应"""
    recordId: str
    bedNo: str
    hospitalNo: str
    name: str
    asrText: str = ""
    recordContent: str = ""
    fileUrl: str = ""

class PatientQueryResponse(Schema):
    code: int
    msg: str
    data: list = []
    listCount: int = 0


# 统一API响应格式Schema
class ApiResponse(Schema):
    """API统一响应格式"""
    code: int
    msg: str
    data: Optional[List[PatientOut]] = None



#2.2接口schemas
class RoundRecordData(Schema):
    """结构化查房记录数据"""
    bedNo: Optional[str] = None
    patientName: Optional[str] = None
    content: str
    checkTime: str

class RecordingProcessResponse(Schema):
    """录音处理响应Schema"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordingProcessResponse(
            code=200, 
            msg="录音处理成功", 
            data=data
        )
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordingProcessResponse(code=code, msg=msg, data=None)

#2.2.1录音文件处理状态查询
class TaskStatusResponse(BaseModel):
    """任务状态响应模型"""
    success: bool
    message: str
    data: Optional[dict] = None
    
    @classmethod
    def create_response(cls, success: bool, message: str, data: dict = None):
        """创建响应对象的通用方法"""
        return cls(success=success, message=message, data=data)
    
    @classmethod
    def success(cls, data: dict = None, message: str = "成功"):
        """成功响应的便捷方法"""
        return cls.create_response(success=True, message=message, data=data)
    
    @classmethod
    def error(cls, code: int, message: str, data: dict = None):
        """错误响应的便捷方法"""
        # 注意：这里保留了code参数以保持向后兼容，但实际响应中只使用success字段
        return cls.create_response(success=False, message=message, data=data)


#2.3接口schemas
class TodayRecordQuerySchema(Schema):
    """当日查房记录查询参数"""
    departmentId: Optional[str] = None
    bedNo: Optional[str] = None
    patientName: Optional[str] = None
    hospitalNo: Optional[str] = None 

class RecordItemResponse(Schema):
    """查房记录项响应"""
    recordId: str
    bedNo: str
    patientName: str
    content: str
    checkTime: str
    fileId: str
    status: int

class TodayRecordResponse(Schema):
    """当日查房记录查询响应"""
    code: int
    msg: str
    data: List[RecordItemResponse] = []

    @staticmethod
    def success(data: List[RecordItemResponse], msg: str = "查询成功"):  
        return TodayRecordResponse(code=200, msg=msg, data=data) 
    
    @staticmethod
    def error(code: int, msg: str):
        return TodayRecordResponse(code=code, msg=msg, data=[])



#2.4接口schemas
class RecordDetailQuerySchema(Schema):
    """查房记录详情查询参数"""
    recordId: str    

class RecordDetailData(Schema):
    """查房记录详情数据"""
    recordId: str
    bedNo: str
    patientInfo: PatientOut
    asrText: str
    recordContent: str
    checkTime: str
    fileUrl: str

class RecordDetailResponse(Schema):
    """查房记录详情响应"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordDetailResponse(code=200, msg="查询成功", data=data)
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordDetailResponse(code=code, msg=msg, data=None)
    
class PatientInfoDetail(Schema):
    """患者详细信息"""
    name: str
    hospitalNo: str


#2.5接口schemas
class RecordBindPatientRequest(Schema):
    """查房记录关联患者请求体"""
    recordId: str
    bedNo: str
    hospitalNo:str
    name:str

class RecordBindPatientResponse(Schema):
    """查房记录关联患者响应"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordBindPatientResponse(code=200, msg="关联成功", data=data)
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordBindPatientResponse(code=code, msg=msg, data=None)

class BindStatusData(Schema):
    """关联状态数据"""
    recordId: str
    bindStatus: int
    previousRecordsUpdated: int = 0

#2.6接口schemas
class RecordRegenerateRequest(Schema):
    """查房记录重新生成请求体"""
    recordId: str
    prompt: Optional[str] = None
    templateId: Optional[str] = None

class RecordRegenerateResponse(Schema):
    """查房记录重新生成响应"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordRegenerateResponse(code=200, msg="重新生成成功", data=data)
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordRegenerateResponse(code=code, msg=msg, data=None)

class RegenerateResultData(Schema):
    """重新生成结果数据"""
    newRecordId: str
    newContent: str


#2.7 接口schemas
class RecordWriteHospitalRequest(Schema):
    """写入住院系统请求体"""
    recordId: str
    hospitalSysCode: str

class RecordWriteHospitalResponse(Schema):
    """写入住院系统响应"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordWriteHospitalResponse(code=200, msg="写入成功", data=data)
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordWriteHospitalResponse(code=code, msg=msg, data=None)

class WriteHospitalResultData(Schema):
    """写入住院系统结果数据"""
    writeStatus: int
    hospitalRecordNo: str


#2.8 接口schemas
class RecordDeleteRequest(Schema):
    """删除查房记录请求体"""
    recordId: str

class RecordDeleteResponse(Schema):
    """删除查房记录响应"""
    code: int
    msg: str
    data: Optional[Dict[str, Any]] = None

    @staticmethod
    def success(data: Dict[str, Any]):
        return RecordDeleteResponse(code=200, msg="删除成功", data=data)
    
    @staticmethod
    def error(code: int, msg: str):
        return RecordDeleteResponse(code=code, msg=msg, data=None)

class DeleteResultData(Schema):
    """删除结果数据"""
    recordId: str
    deleteStatus: int
