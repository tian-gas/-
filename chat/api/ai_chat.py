import json
import time
from django.utils import timezone
from datetime import datetime, timedelta
from ninja import Router, Schema
from django.shortcuts import get_object_or_404
from typing import List, Optional, Dict
from ninja_jwt.authentication import JWTAuth
from chat.models import Conversation, Message, RetrievalLog, MedicalRecord
from chat.utils.chat import AI_assisant_agent, AI_assisant_agent_stream, run_kb_retrieval, gen_suggested_questions, gen_title, gen_medical_advice
from chat.schemas import ConversationOut, ConversationMessageOut, ConversationDetailOut, StartConversationIn, MessageIn, MessageOut
from uuid import UUID
from django.http import StreamingHttpResponse
import asyncio
from asgiref.sync import sync_to_async

auth = JWTAuth()
router = Router(auth=[auth])

@router.post("/conversations", tags=["chat"])
def start_conversation(request, payload: StartConversationIn):
    """
    创建一个会话
    """
    conv = Conversation.objects.create(
        user=request.user,
        patient_id=payload.patient_id,
        title=payload.title or ""
    )
    return {"conversation_id": str(conv.id)}

async def event_stream(conv, content, kb_snippets, use_kb, deep_think):
    llm_answer_parts = []
    async for chunk in AI_assisant_agent_stream(conv, content, kb_snippets, deep_think):
        text = str(chunk.choices[0].delta.content)
        llm_answer_parts.append(text)
        # 使用正确的 SSE 格式
        await asyncio.sleep(0)
        # 处理content中的单引号和双引号
        return_dict = {
            "conversation_id": str(conv.id), "content": chunk.choices[0].delta.content,
        }
        yield f"data: {json.dumps(return_dict)}\n\n"
    yield "data: [DONE]\n\n"
    # 保存完整助手消息
    await sync_to_async(Message.objects.create)(
        conversation=conv,
        role="assistant",
        content="".join(llm_answer_parts),
        meta={"use_kb": use_kb, "deep_think": deep_think}
    )

def event_stream_kg(conv, result):
    # 每3个字符返回一次
    n=10
    for chunk in [result[i:i+n] for i in range(0, len(result), n)]:
        return_dict = {
            "conversation_id": str(conv.id), "content": chunk,
        }
        yield f"data: {json.dumps(return_dict)}\n\n"

@router.post("/message", tags=["chat"])
def chat_message(request, payload: MessageIn):
    """
    对话接口，支持非流式和流式输出
    """

    # 1️⃣ 获取或新建会话
    if payload.conversation_id:
        conv = get_object_or_404(Conversation, id=payload.conversation_id, user=request.user)
    else:
        conv = Conversation.objects.create(user=request.user)

    # 2️⃣ 保存用户消息
    user_msg = Message.objects.create(
        conversation=conv,
        role="user",
        content=payload.content,
        meta={"patient_id": payload.patient_id, "use_kb": payload.use_kb, "deep_think": payload.deep_think, "use_advice": payload.use_advice}
    )

    if payload.patient_id and payload.use_advice:
        patient_obj = get_object_or_404(MedicalRecord, doctor=request.user, patient_id=payload.patient_id)
        advice_json, advice_markdown = gen_medical_advice(patient_obj.medical_record)
        assistant_msg = Message.objects.create(
            conversation=conv,
            role="assistant",
            content=advice_markdown,
            meta={"patient_id": payload.patient_id, "use_kb": payload.use_kb, "deep_think": payload.deep_think, "use_advice": True}
        )
        if payload.stream:
            return StreamingHttpResponse(event_stream_kg(conv, advice_markdown), content_type="text/event-stream")
        else:
            return  MessageOut(
                message_id=str(assistant_msg.id),
                role="assistant",
                content=assistant_msg.content,
                meta=assistant_msg.meta
            )

    # 3️⃣ 可选知识库检索
    kb_snippets = []
    if payload.use_kb:
        kb_snippets = run_kb_retrieval(payload.content, conv)
        RetrievalLog.objects.create(
            conversation=conv,
            query=payload.content,
            retrieved_doc_ids=[d['id'] for d in kb_snippets],
            retrieved_snippets=[d['excerpt'] for d in kb_snippets]
        )

    # 4️⃣ 流式返回
    if payload.stream:
        response = StreamingHttpResponse(event_stream(conv, payload.content, kb_snippets, payload.use_kb, payload.deep_think), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"   # 关键：关闭 Nginx 的缓冲
        response["Transfer-Encoding"] = "chunked"
        return response

    # 5️⃣ 非流式返回
    answer = AI_assisant_agent(conv, payload.content, kb_snippets, payload.deep_think)

    if hasattr(answer, "choices"):
        llm_answer = answer.choices[0].message.content
    else:
        llm_answer = answer

    # 6️⃣ 保存助手消息
    assistant_msg = Message.objects.create(
        conversation=conv,
        role="assistant",
        content=llm_answer,
        meta={"patient_id": payload.patient_id, "use_kb": payload.use_kb, "deep_think": payload.deep_think, "use_advice": payload.use_advice}
    )

    # 7️⃣ 返回非流式结果
    return MessageOut(
        message_id=str(assistant_msg.id),
        role="assistant",
        content=assistant_msg.content,
        meta=assistant_msg.meta
    )

@router.post("/regenerate_message", tags=["chat"])
def regenerate_message(request, payload: MessageIn):
    """
    重新生成助手的回答
    """
    # 1️⃣ 获取会话
    conv = get_object_or_404(Conversation, id=payload.conversation_id, user=request.user)
    
    # 2️⃣ 获取最后一条用户消息（需要重新回答的消息）
    last_user_msg = Message.objects.filter(
        conversation=conv, 
        role="user"
    ).order_by("-created_at").first()
    
    if not last_user_msg:
        raise ValueError("No user message found in conversation")
    
    # 3️⃣ 删除最后一条助手消息（如果存在）
    Message.objects.filter(
        conversation=conv,
        role="assistant",
        created_at__gt=last_user_msg.created_at
    ).delete()
    
    # 4️⃣ 更新用户消息的元数据
    last_user_msg.meta.update({
        "use_kb": payload.use_kb,
        "deep_think": payload.deep_think
    })
    last_user_msg.save()
    
    # 5️⃣ 处理医疗建议情况
    if last_user_msg.meta["patient_id"] and last_user_msg.meta["use_advice"]:
        patient_obj = get_object_or_404(MedicalRecord, patient_id=last_user_msg.meta["patient_id"])
        advice_json, advice_markdown = gen_medical_advice(patient_obj.medical_record)
        
        assistant_msg = Message.objects.create(
            conversation=conv,
            role="assistant",
            content=advice_markdown,
            meta=last_user_msg.meta
        )
        
        if payload.stream:
            return StreamingHttpResponse(event_stream_kg(conv, advice_markdown), content_type="text/event-stream")
        else:
            return MessageOut(
                message_id=str(assistant_msg.id),
                role="assistant",
                content=assistant_msg.content,
                meta=assistant_msg.meta
            )
    
    # 6️⃣ 可选知识库检索
    kb_snippets = []
    if last_user_msg.meta["use_kb"]:
        kb_snippets = run_kb_retrieval(last_user_msg.content, conv)
        RetrievalLog.objects.create(
            conversation=conv,
            query=last_user_msg.content,
            retrieved_doc_ids=[d['id'] for d in kb_snippets],
            retrieved_snippets=[d['excerpt'] for d in kb_snippets]
        )
    
    # 7️⃣ 流式返回
    if payload.stream:
        response = StreamingHttpResponse(event_stream(conv, last_user_msg.content, kb_snippets, payload.use_kb, payload.deep_think), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"   # 关键：关闭 Nginx 的缓冲
        response["Transfer-Encoding"] = "chunked"
        return response

    
    # 8️⃣ 非流式返回
    answer = AI_assisant_agent(conv, last_user_msg.content, kb_snippets, payload.deep_think)
    
    if hasattr(answer, "choices"):
        llm_answer = answer.choices[0].message.content
    else:
        llm_answer = answer
    
    # 9️⃣ 保存助手消息
    assistant_msg = Message.objects.create(
        conversation=conv,
        role="assistant",
        content=llm_answer,
        meta=last_user_msg.meta
    )
    
    # 🔟 返回非流式结果
    return MessageOut(
        message_id=str(assistant_msg.id),
        role="assistant",
        content=assistant_msg.content,
        meta=assistant_msg.meta
    )

@router.get("/get_conversations", response=List[ConversationOut])
def get_conversations(request):
    """
    获取当前用户的对话列表
    """
    user = request.user
    qs = Conversation.objects.filter(user=user).order_by("-created_at")
    for conv in qs:
        if not conv.title:
            conv.title = gen_title(conv)
            conv.save()
    return qs

@router.get("/get_conversations_grouping", response=Dict[str, List[ConversationOut]])
def get_conversations_grouping(request):
    """
    获取当前用户的对话列表，按时间分组返回
    分组规则：今天、昨天、一周内、一个月内、更早
    """
    user = request.user
    conversations = Conversation.objects.filter(user=user).order_by("-created_at")
    
    # 初始化分组
    groups = {
        "today": [],
        "yesterday": [],
        "within_week": [],
        "within_month": [],
        "earlier": []
    }
    
    # 获取当前时间和日期界限（统一使用UTC时间进行比较）
    now = timezone.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    week_ago = today - timedelta(days=7)
    month_ago = today - timedelta(days=30)
    
    # 为没有标题的会话生成标题
    for conv in conversations:
        if not conv.title:
            conv.title = gen_title(conv)
            conv.save()
    
    # 按时间分组（统一转换为UTC时间进行比较）
    for conv in conversations:
        # 将会话创建时间转换为UTC时间进行比较
        if timezone.is_aware(conv.created_at):
            conv_utc_time = conv.created_at
        else:
            conv_utc_time = timezone.make_aware(conv.created_at)
            
        conv_date = conv_utc_time.replace(hour=0, minute=0, second=0, microsecond=0)
        
        if conv_date >= today:
            groups["today"].append(conv)
        elif conv_date >= yesterday:
            groups["yesterday"].append(conv)
        elif conv_date >= week_ago:
            groups["within_week"].append(conv)
        elif conv_date >= month_ago:
            groups["within_month"].append(conv)
        else:
            groups["earlier"].append(conv)
    
    return groups


@router.get("/get_messages", response=ConversationDetailOut)
def get_messages(request, conversation_id: UUID):
    """
    获取某个会话的详情（包含消息）
    """
    user = request.user
    conv = get_object_or_404(Conversation, id=conversation_id, user=user)
    # messages = Message.objects.filter(conversation=conv).order_by("created_at")
    if not conv.title:
        conv.title = gen_title(conv)
        conv.save()
    return conv

@router.get("/suggested-questions", response=List[str])
def suggested_questions(request, conversation_id: UUID, question_num: int = 3):
    """
    生成建议问题
    """
    if question_num < 1 or question_num > 5:
        raise ValueError("question_num must be between 1 and 5")

    user = request.user
    conv = get_object_or_404(Conversation, id=conversation_id, user=user)
    questions = gen_suggested_questions(conv, question_num)
    result = json.loads(questions)
    return result
    
@router.get("/get_title", response=str)
def get_title(request, conversation_id: UUID):
    """
    生成标题
    """
    user = request.user
    conv = get_object_or_404(Conversation, id=conversation_id, user=user)
    try:
        title = gen_title(conv)
    except:
        title = ""
    return title
