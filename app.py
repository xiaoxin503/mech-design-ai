import json
import math
import os
import streamlit as st
from openai import OpenAI

st.set_page_config(page_title="机械设计 AI 助手", page_icon="⚙️", layout="centered")

api_key = os.environ.get("DEEPSEEK_API_KEY")
if not api_key:
    try:
        api_key = st.secrets["DEEPSEEK_API_KEY"]
    except Exception:
        api_key = None
if not api_key:
    st.error("没有找到 API Key：本地请设置环境变量 DEEPSEEK_API_KEY；云端请在 Secrets 里添加。")
    st.stop()

client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")


# ---------- 工具1：齿轮几何参数 ----------
def chi_lun(m, z):
    return {
        "分度圆直径d_mm": round(m * z, 3),
        "齿顶圆直径da_mm": round(m * (z + 2), 3),
        "齿根圆直径df_mm": round(m * (z - 2.5), 3),
        "齿距p_mm": round(math.pi * m, 3),
    }


# ---------- 工具2：扭矩 ----------
def niu_ju(P, n):
    T = 9550000 * P / n
    return {"扭矩T_Nmm": round(T, 1), "扭矩T_Nm": round(T / 1000, 2)}


# ---------- 工具3：轴的最小直径估算 ----------
A0_TABLE = {"45钢": 110, "40Cr": 100, "Q235": 118}


def zhou_jing(P, n, cailiao):
    A0 = A0_TABLE[cailiao]
    d = A0 * (P / n) ** (1 / 3)
    return {"材料": cailiao, "A0": A0, "估算最小轴径d_mm": round(d, 2)}


# ---------- 工具4：平键选择与校核 ----------
# (轴径上限mm, 键宽b, 键高h)  依据 GB/T 1096
PINGJIAN_TABLE = [
    (8, 2, 2), (10, 3, 3), (12, 4, 4), (17, 5, 5),
    (22, 6, 6), (30, 8, 7), (38, 10, 8), (44, 12, 8),
    (50, 14, 9), (58, 16, 10), (65, 18, 11), (75, 20, 12),
    (85, 22, 14), (95, 25, 14), (110, 28, 16), (130, 32, 18),
    (150, 36, 20), (170, 40, 22), (200, 45, 25),
]
KEY_LENGTHS = [6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40,
               45, 50, 56, 63, 70, 80, 90, 100, 110, 125, 140, 160, 180, 200]


def ping_jian(d, T):
    """d: 轴径 mm；T: 扭矩 N·mm。返回推荐平键规格与强度校核。"""
    b, h = PINGJIAN_TABLE[-1][1], PINGJIAN_TABLE[-1][2]
    for dmax, bb, hh in PINGJIAN_TABLE:
        if d <= dmax:
            b, h = bb, hh
            break

    sigma_p_allow = 100   # 静载钢制轮毂，许用挤压应力 MPa
    tau_allow = 60        # 许用剪切应力 MPa

    l_need = 4 * T / (d * h * sigma_p_allow)          # 需要的工作长度
    L = KEY_LENGTHS[-1]
    for cand in KEY_LENGTHS:
        if cand >= l_need + b:                         # A型平键工作长度 = L - b
            L = cand
            break

    l_work = L - b
    sigma_p = 4 * T / (d * h * l_work)
    tau = 2 * T / (d * b * l_work)

    return {
        "轴径d_mm": d,
        "键截面b×h_mm": f"{b}×{h}",
        "推荐键长L_mm": L,
        "工作长度l_mm": l_work,
        "挤压应力MPa": round(sigma_p, 2),
        "剪切应力MPa": round(tau, 2),
        "许用挤压应力MPa": sigma_p_allow,
        "许用剪应力MPa": tau_allow,
        "结论": "挤压与剪切均满足（静载）"
               if sigma_p <= sigma_p_allow and tau <= tau_allow
               else "不满足，需加长键或增大轴径",
        "注意": "键长不应超过轮毂长度；A型平键工作长度按 L-b 计。",
    }


# ---------- 工具5：轴承寿命 ----------
def zhoucheng_shouming(C, P, n, leixing="球轴承"):
    """C、P 单位 kN，n 单位 r/min。返回 L10（百万转）与 L10h（小时）。"""
    p = 3 if leixing == "球轴承" else 10 / 3
    L10 = (C / P) ** p
    L10h = L10 * 1_000_000 / (60 * n)
    return {
        "轴承类型": leixing,
        "寿命指数p": round(p, 3),
        "L10_百万转": round(L10, 2),
        "L10h_小时": round(L10h, 1),
    }


FUNCS = {
    "chi_lun": chi_lun,
    "niu_ju": niu_ju,
    "zhou_jing": zhou_jing,
    "ping_jian": ping_jian,
    "zhoucheng_shouming": zhoucheng_shouming,
}

tools = [
    {
        "type": "function",
        "function": {
            "name": "chi_lun",
            "description": "计算标准直齿圆柱齿轮的几何参数：分度圆、齿顶圆、齿根圆直径与齿距。",
            "parameters": {
                "type": "object",
                "properties": {
                    "m": {"type": "number", "description": "模数，单位 mm"},
                    "z": {"type": "integer", "description": "齿数"},
                },
                "required": ["m", "z"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "niu_ju",
            "description": "计算扭矩 T = 9550000 × P / n，P 单位 kW，n 单位 r/min。",
            "parameters": {
                "type": "object",
                "properties": {
                    "P": {"type": "number", "description": "功率，kW"},
                    "n": {"type": "number", "description": "转速，r/min"},
                },
                "required": ["P", "n"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "zhou_jing",
            "description": "按扭转强度估算轴的最小直径 d = A0 × (P/n)^(1/3)，仅供参考初估。",
            "parameters": {
                "type": "object",
                "properties": {
                    "P": {"type": "number", "description": "功率，kW"},
                    "n": {"type": "number", "description": "转速，r/min"},
                    "cailiao": {"type": "string", "description": "轴材料", "enum": ["45钢", "40Cr", "Q235"]},
                },
                "required": ["P", "n", "cailiao"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ping_jian",
            "description": "按轴径选择普通平键（GB/T 1096 A型）并校核挤压与剪切强度。d 单位 mm，T 单位 N·mm（用户若给 N·m 需乘以1000）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "d": {"type": "number", "description": "轴径，单位 mm"},
                    "T": {"type": "number", "description": "扭矩，单位 N·mm"},
                },
                "required": ["d", "T"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "zhoucheng_shouming",
            "description": "计算滚动轴承基本额定寿命 L10=(C/P)^p（百万转）及小时寿命 L10h=10^6/(60n)×(C/P)^p。球轴承 p=3，滚子轴承 p=10/3。C、P 单位 kN，n 单位 r/min。",
            "parameters": {
                "type": "object",
                "properties": {
                    "C": {"type": "number", "description": "基本额定动载荷，kN"},
                    "P": {"type": "number", "description": "当量动载荷，kN"},
                    "n": {"type": "number", "description": "转速，r/min"},
                    "leixing": {"type": "string", "description": "轴承类型", "enum": ["球轴承", "滚子轴承"]},
                },
                "required": ["C", "P", "n"],
            },
        },
    },
]

SYSTEM = (
    "你是一位资深机械设计工程师。凡是涉及齿轮几何参数、扭矩、轴径、平键、轴承寿命的计算，"
    "必须调用对应工具，不允许自己口算。信息不全时先向用户确认参数。"
    "回答简洁，用中文，并提醒估算结果的适用范围。"
)


def ask_ai(messages):
    calls = []
    while True:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=messages,
            tools=tools,
            timeout=30,
        )
        msg = response.choices[0].message
        if msg.tool_calls:
            messages.append(msg.model_dump())
            for call in msg.tool_calls:
                args = json.loads(call.function.arguments)
                name = call.function.name
                calls.append((name, args))
                result = FUNCS[name](**args)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
            continue
        messages.append({"role": "assistant", "content": msg.content})
        return msg.content, calls


st.title("⚙️ 机械设计 AI 助手")
st.caption("齿轮 · 扭矩 · 轴径 · 平键 · 轴承寿命 ｜ DeepSeek 理解问题，计算由本地工具完成")

if "messages" not in st.session_state:
    st.session_state.messages = [{"role": "system", "content": SYSTEM}]

for m in st.session_state.messages:
    if m["role"] in ("user", "assistant") and m.get("content"):
        with st.chat_message(m["role"]):
            st.write(m["content"])

prompt = st.chat_input("输入问题，例如：轴径 20mm，扭矩 40N·m，选什么平键？")
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.write(prompt)
    with st.chat_message("assistant"):
        with st.spinner("AI 思考中…"):
            answer, calls = ask_ai(st.session_state.messages)
        for name, args in calls:
            st.caption(f"🔧 调用工具 {name}（{args}）")
        st.write(answer)
