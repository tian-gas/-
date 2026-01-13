from ninja import Schema
from datetime import datetime
from typing import Dict, Any, List, Optional
from uuid import UUID

class DoctorSchema(Schema):
    id: int
    username: str
    first_name: str

class RecordOutSchema(Schema):
    id: int
    doctor: DoctorSchema
    patient_id: str
    name: str
    gender: str | None
    age: str | None
    idcard: str | None
    phone: str | None
    address: str | None
    career: str | None
    workplace: str | None
    chat_record: Any | None
    medical_record: Any | None
    created_at: datetime
    updated_at: datetime

class Pagination(Schema):
    page: int = 1
    page_size: int = 20

class PaginatedResponse(Schema):
    data: List[RecordOutSchema]
    total: int
    page: int
    page_size: int
    total_pages: int

class ConversationOut(Schema):
    id: UUID
    title: str
    created_at: str
    @staticmethod
    def resolve_created_at(obj):
        return obj.created_at.strftime('%Y-%m-%d %H:%M:%S')


class ConversationMessageOut(Schema):
    id: int
    role: str
    content: str
    created_at: str
    @staticmethod
    def resolve_created_at(obj):
        return obj.created_at.strftime('%Y-%m-%d %H:%M:%S')


class ConversationDetailOut(Schema):
    id: UUID
    title: str
    created_at: str
    messages: List[ConversationMessageOut]
    @staticmethod
    def resolve_created_at(obj):
        return obj.created_at.strftime('%Y-%m-%d %H:%M:%S')


class StartConversationIn(Schema):
    patient_id: Optional[str] = None
    title: Optional[str] = None

class MessageIn(Schema):
    conversation_id: Optional[str] = None
    patient_id: Optional[str] = None
    content: str
    use_kb: bool = False
    use_advice: bool = False
    deep_think: bool = False
    stream: bool = False

class MessageOut(Schema):
    message_id: str
    role: str
    content: str
    meta: dict