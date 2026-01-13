import os
import re
import openai
import json
from asgiref.sync import sync_to_async
from django.conf import settings
from typing import List, Dict

def get_config(config_path: str = f'{os.path.dirname(os.path.abspath(__file__))}/../config.json') -> dict:
    with open(file=config_path, mode="r") as f:
        config = json.load(f)
    return config  

# 配置 OpenAI
config = get_config()

openai.base_url = f"http://{config['MODEL_API_HOST']}/v1/"
openai.api_key = "no-apikey"
llm_model = config["model"]

   

def AI_assisant_agent(conversation, user_query: str, kb_snippets: List[Dict], deep_think: bool):
    """
    调用 OpenAI ChatCompletion，返回助手的回答
    """

    # 1. system prompt
    system_prompt = """你是“医院智能助手”，用于辅助临床和医务人员快速理解病历、提供可能的鉴别诊断、检查建议与就诊建议。
重要限制：
- 不能替代执业医生的诊断，仅供参考。
- 只使用提供的病历字段和知识片段，不要臆测。
"""

    # 2. 最近几条对话
    history_msgs = []
    recent_msgs = conversation.messages.order_by("-created_at")[:5][::-1]
    for msg in recent_msgs:
        history_msgs.append({"role": msg.role, "content": msg.content})

    # 3. 拼接知识库内容
    kb_context = ""
    if kb_snippets:
        kb_context = "【检索到的知识片段】:\n"
        for snip in kb_snippets:
            kb_context += f"- {snip['excerpt']}\n"

    # 4. 拼接用户prompt
    user_prompt = f"""
【相关知识】:

{kb_context}

【用户请求】:
{user_query}

【选项】:
- deep_think: {deep_think}
"""

    # 5. 调用 OpenAI ChatCompletion
    response = openai.chat.completions.create(
        model=llm_model,
        messages=[
            {"role": "system", "content": system_prompt},
            *history_msgs,
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        stream=False,
        extra_body={"chat_template_kwargs": {"enable_thinking": deep_think}}
    )
    
    return response

async def AI_assisant_agent_stream(conversation, user_query: str, kb_snippets: List[Dict], deep_think: bool):
    """
    调用 OpenAI ChatCompletion，返回助手的回答
    """

    # 1. system prompt
    system_prompt = """你是“医院智能助手”，用于辅助临床和医务人员快速理解病历、提供可能的鉴别诊断、检查建议与就诊建议。
重要限制：
- 不能替代执业医生的诊断，仅供参考。
- 只使用提供的病历字段和知识片段，不要臆测。
"""

    # 2. 最近几条对话
    history_msgs = []
    recent_msgs = await sync_to_async(
        lambda: list(conversation.messages.order_by("-created_at")[:5][::-1])
    )()
    for msg in recent_msgs:
        history_msgs.append({"role": msg.role, "content": msg.content})

    # 3. 拼接知识库内容
    kb_context = ""
    if kb_snippets:
        kb_context = "【检索到的知识片段】:\n"
        for snip in kb_snippets:
            kb_context += f"- {snip['excerpt']}\n"

    # 4. 拼接用户prompt
    user_prompt = f"""
【相关知识】:

{kb_context}

【用户请求】:
{user_query}

"""

    # 5. 调用 OpenAI ChatCompletion
    stream = openai.chat.completions.create(
        model=llm_model,
        messages=[
            {"role": "system", "content": system_prompt},
            *history_msgs,
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        stream=True,
        extra_body={"chat_template_kwargs": {"enable_thinking": deep_think}}
    )
    
    for event in stream:
        # 确保内容存在才返回
        if event.choices[0].delta.content is not None:
            chunk = event.choices[0].delta.content
            yield event

def run_kb_retrieval(query: str, conversation) -> List[Dict]:
    """
    从知识库检索段落
    """
    # TODO: 替换检索逻辑
    return [
        {"id": "doc1", "excerpt": "发热咳嗽常见于呼吸道感染，包括感冒和肺炎。"},
        {"id": "doc2", "excerpt": "糖尿病患者感染后更容易并发肺部感染，需要警惕。"}
    ]

def gen_suggested_questions(conversation, question_num: int = 3) -> List[str]:
    """
    生成建议的问句
    """
    system_prompt = """你是一名预测师，能够根据对话内容预测用户的下一个问题，  
现在，请基于对话，生成{question_num}个用户接下来可能的问题，要求：  
1. 必须与原对话紧密相关，能进一步深入主题。  
2. 根据最后一条模型的回答进行预测。用语应专业、简洁，避免模糊或无关的问题。  
3. 追问问题要有助于获取更全面或更具体的信息。  
4. 不要生成与诊断或处方直接相关的决策性内容，仅提供探讨性追问。
5. 以纯列表格式返回，格式为: ["问题1", "问题2", "问题3"]
6. 只返回列表信息，不要包含其他内容。
"""

    history_msgs = []
    messages = conversation.messages.order_by("id")
    for msg in messages:
        content = re.sub(r'<think>.*?</think>', '', msg.content, flags=re.DOTALL)
        role = '用户' if msg.role == 'user' else '模型'
        history_msgs.append(f"【{role}】\n{content.strip()}\n")

    history = '\n'.join(history_msgs)
    user_prompt = f"""
【历史对话】
{history}

请跟根据历史对话生成{question_num}个相关的追问问题
"""
    print(system_prompt)
    print(user_prompt)

    # 5. 调用 OpenAI ChatCompletion
    response = openai.chat.completions.create(
        model=llm_model,
        messages=[
            {"role": "system", "content": system_prompt},
            # *history_msgs,
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        stream=False,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}}
    )
    
    return response.choices[0].message.content

def gen_title(conversation) -> str:
    """
    生成会话标题
    """
    system_prompt = """你是专业的医疗会话标题生成助手。
要求：
1. 根据对话内容生成简洁明了的标题
2. 标题应概括对话的核心主题
3. 限制在15个字以内
4. 只返回标题内容，不要包含其他信息
"""
    if conversation.title:
        return conversation.title
    # 获取对话历史
    history_msgs = []
    messages = conversation.messages.order_by("created_at")[:2]
    if len(messages) < 2:
        return ""
    for msg in messages:
        history_msgs.append({"role": msg.role, "content": msg.content})

    user_prompt = "请根据以上对话历史生成一个简洁的会话标题（15字以内）"

    try:
        # 调用 OpenAI ChatCompletion
        response = openai.chat.completions.create(
            model=llm_model,
            messages=[
                {"role": "system", "content": system_prompt},
                *history_msgs,
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.3,
            stream=False,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}}
        )
        title = response.choices[0].message.content.strip()
        # 确保标题不超过15个字
        if len(title) > 15:
            title = title[:15]
        return title
    except Exception as e:
        # 出错时返回默认标题
        return f"历史会话-{conversation.created_at.strftime('%Y-%m-%d %H:%M:%S')}"
    
def gen_medical_advice(data: Dict[str, str]):
    
    return "", ""
    